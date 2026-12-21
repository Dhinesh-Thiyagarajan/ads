import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode, urlsplit

import httpx

from . import core
from .media import media_file, public_url

LINKEDIN = "https://api.linkedin.com"
LINKEDIN_AUTH = "https://www.linkedin.com/oauth/v2"
META_VERSION = os.getenv("META_GRAPH_VERSION","v26.0")
GRAPH = f"https://graph.facebook.com/{META_VERSION}"
LINKEDIN_VERSION = os.getenv("LINKEDIN_VERSION","202609")
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_POSTS = "https://mybusiness.googleapis.com/v4"
# Most images per post each platform accepts through its API.
MAX_IMAGES = {"instagram": 10, "facebook": 10, "linkedin": 20, "google_business": 1}
# Meta's analytics permissions: post reach, saves and shares, account audience and when followers are online.
INSIGHT_SCOPES = {"instagram": "instagram_manage_insights", "facebook": "read_insights"}


def messaging_enabled():
    """Direct messages need extra Meta permissions (instagram_manage_messages, pages_messaging) from app review."""
    return os.getenv("META_MESSAGING", "false").lower() == "true"


class SocialError(RuntimeError):
    def __init__(self, message, *, retryable=False, uncertain=False, expired=False):
        super().__init__(message)
        self.retryable = retryable
        self.uncertain = uncertain
        self.expired = expired


@dataclass
class AccountChoice:
    external_id: str
    label: str
    token: str
    refresh_token: str | None
    expires_at: str | None
    scopes: list[str]
    # The Facebook user who granted access, for Meta's deauthorize and data-deletion callbacks.
    owner_id: str = ""


def credentials(platform):
    names = {"linkedin":("LINKEDIN_CLIENT_ID","LINKEDIN_CLIENT_SECRET"),
             "google_business":("GOOGLE_CLIENT_ID","GOOGLE_CLIENT_SECRET")}.get(platform,("META_APP_ID","META_APP_SECRET"))
    return tuple(os.getenv(name,"") for name in names)


def scopes(platform):
    if platform == "linkedin":
        return os.getenv("LINKEDIN_SCOPES","openid profile w_member_social").split()
    if platform == "google_business":
        return ["https://www.googleapis.com/auth/business.manage"]
    common = ["pages_show_list","pages_read_engagement"]
    # Comment automation reads comments and answers them as the Page or professional account.
    if platform == "instagram":
        return common + ["instagram_basic","instagram_content_publish","instagram_manage_comments"] + (
            ["instagram_manage_messages"] if messaging_enabled() else []) + [INSIGHT_SCOPES[platform]]
    return common + ["pages_manage_posts","pages_read_user_content","pages_manage_engagement"] + (
        ["pages_messaging"] if messaging_enabled() else []) + [INSIGHT_SCOPES[platform]]


def required_scopes(platform):
    """Scopes a connection can't work without. Analytics scopes are asked for but optional: without them
    posts still publish and the app falls back to likes and comments."""
    return [scope for scope in scopes(platform) if scope not in INSIGHT_SCOPES.values()]


def has_insights(account):
    """Whether the connection was granted Meta's analytics permission (older connections weren't asked)."""
    scope = INSIGHT_SCOPES.get(account["platform"])
    return scope is None or scope in (account.get("scopes") or [])


def oauth_callback(platform):
    return f"{core.ORIGIN}/api/oauth/{platform}/callback"


def authorization_url(platform, state):
    client_id, secret = credentials(platform)
    if not client_id or not secret:
        raise SocialError(f"{platform.title()} OAuth credentials are missing from the server configuration.")
    if platform == "google_business":
        return GOOGLE_AUTH + "?" + urlencode({
            "client_id":client_id,"redirect_uri":oauth_callback(platform),"state":state,"response_type":"code",
            "scope":" ".join(scopes(platform)),"access_type":"offline","prompt":"consent","include_granted_scopes":"true"})
    target = f"{LINKEDIN_AUTH}/authorization" if platform=="linkedin" else f"https://www.facebook.com/{META_VERSION}/dialog/oauth"
    return target + "?" + urlencode({
        "client_id":client_id,"redirect_uri":oauth_callback(platform),"state":state,
        "response_type":"code","scope":(" " if platform=="linkedin" else ",").join(scopes(platform))
    })


def call(method, url, *, token=None, actual_publish=False, linkedin=False, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = "Bearer " + token
    if linkedin:
        headers.update({"LinkedIn-Version":LINKEDIN_VERSION,"X-Restli-Protocol-Version":"2.0.0"})
    try:
        with httpx.Client(timeout=20,trust_env=False) as client:
            response = client.request(method, url, headers=headers, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise SocialError("Could not connect to the platform.", retryable=True) from exc
    except httpx.RequestError as exc:
        raise SocialError("The platform response was interrupted.", retryable=not actual_publish,
                          uncertain=actual_publish) from exc
    if 200 <= response.status_code < 300:
        return response
    code = None
    try:
        error = response.json().get("error",{})
        code = error.get("code") if isinstance(error,dict) else None
    except (ValueError, AttributeError):
        pass
    status = response.status_code
    expired = status == 401 or code in (102,190)
    throttled = status == 429 or code in (4,17,32,613)
    retryable = not expired and (throttled or (not actual_publish and status >= 500))
    uncertain = actual_publish and not throttled and status >= 500
    reason = (" Reauthorize the account." if expired else
              " Check the account role, granted permissions and app approval." if status == 403 or code in (10,200) else
              " The platform did not confirm whether the post was published." if uncertain else "")
    raise SocialError(f"Platform request returned HTTP {status}" + (f" (code {code})." if code else ".") + reason,
                      retryable=retryable, uncertain=uncertain, expired=expired)


def json_body(response, actual_publish=False):
    try:
        body = response.json()
        if isinstance(body, dict):
            return body
    except ValueError:
        pass
    raise SocialError("The platform returned an unreadable response.", uncertain=actual_publish)


def expiry(token):
    expires = token.get("expires_in")
    return (core.utcnow()+timedelta(seconds=int(expires))).isoformat() if expires else None


def exchange(platform, code):
    client_id, secret = credentials(platform)
    if not client_id or not secret:
        raise SocialError("OAuth credentials are missing.")
    data = {"client_id":client_id,"client_secret":secret,"code":code,"redirect_uri":oauth_callback(platform),
            "grant_type":"authorization_code"}
    if platform=="google_business":
        return google_locations(json_body(call("POST",GOOGLE_TOKEN,data=data)))
    if platform=="linkedin":
        tokens = json_body(call("POST",f"{LINKEDIN_AUTH}/accessToken",data=data))
        access = tokens["access_token"]
        granted = tokens.get("scope"," ".join(scopes(platform))).replace(","," ").split()
        profile = json_body(call("GET",f"{LINKEDIN}/v2/userinfo",token=access))
        choices = []
        if "w_member_social" in granted:
            choices.append(AccountChoice("urn:li:person:" + profile["sub"],profile.get("name","LinkedIn profile"),
                                         access,tokens.get("refresh_token"),expiry(tokens),granted))
        if "w_organization_social" in granted:
            try:
                acl = json_body(call("GET",f"{LINKEDIN}/rest/organizationAcls",token=access,linkedin=True,
                                     params={"q":"roleAssignee","role":"ADMINISTRATOR","state":"APPROVED","count":100}))
                for row in acl.get("elements",[]):
                    org = row.get("organization") or row.get("organizationTarget")
                    if org and re.fullmatch(r"urn:li:organization:\d+",org):
                        choices.append(AccountChoice(org,"LinkedIn organization " + org.rsplit(":",1)[-1],
                                                    access,tokens.get("refresh_token"),expiry(tokens),granted))
            except SocialError:
                if not choices:
                    raise
        return choices

    tokens = json_body(call("GET",f"{GRAPH}/oauth/access_token",params=data))
    longer = json_body(call("GET",f"{GRAPH}/oauth/access_token",params={
        "grant_type":"fb_exchange_token","client_id":client_id,"client_secret":secret,
        "fb_exchange_token":tokens["access_token"]
    }))
    access = longer["access_token"]
    grants = json_body(call("GET",f"{GRAPH}/me/permissions",token=access))
    granted = [item["permission"] for item in grants.get("data",[]) if item["status"]=="granted"]
    if set(required_scopes(platform)) - set(granted):
        raise SocialError("Required Meta permissions were declined or have not been granted to this app.")
    try:
        owner = str(json_body(call("GET",f"{GRAPH}/me",token=access,params={"fields":"id"})).get("id",""))
    except SocialError:
        owner = ""
    page_fields = "id,name,access_token,tasks"
    if platform == "instagram":
        page_fields += ",instagram_business_account{id,username}"
    params = {"fields":page_fields,"limit":100}
    choices = []
    for _ in range(10):
        result = json_body(call("GET",f"{GRAPH}/me/accounts",token=access,params=params))
        for page in result.get("data",[]):
            if not page.get("access_token"):
                continue
            if platform=="facebook":
                target, label = page["id"],page["name"]
            else:
                instagram = page.get("instagram_business_account")
                if not instagram:
                    continue
                target,label = instagram["id"],instagram.get("username",page["name"])
            choices.append(AccountChoice(str(target),label,page["access_token"],None,None,granted,owner))
        paging = result.get("paging",{})
        cursor = paging.get("cursors",{}).get("after")
        if not paging.get("next") or not cursor:
            break
        params["after"] = cursor
    return choices


def google_locations(tokens):
    """Every Business Profile location the signed-in Google account manages."""
    access = tokens["access_token"]
    if not tokens.get("refresh_token"):
        raise SocialError("Google did not grant offline access. Remove the app from your Google account and connect again.")
    choices = []
    accounts = json_body(call("GET","https://mybusinessaccountmanagement.googleapis.com/v1/accounts",token=access))
    for account in accounts.get("accounts",[])[:20]:
        params = {"readMask":"name,title","pageSize":100}
        for _ in range(5):
            result = json_body(call("GET",f"https://mybusinessbusinessinformation.googleapis.com/v1/{account['name']}/locations",
                                    token=access,params=params))
            for location in result.get("locations",[]):
                # Posts are created under accounts/{account}/locations/{location}.
                target = f"{account['name']}/{location['name']}"
                choices.append(AccountChoice(target,location.get("title") or target,access,tokens["refresh_token"],
                                             expiry(tokens),scopes("google_business")))
            if not result.get("nextPageToken"):
                break
            params["pageToken"] = result["nextPageToken"]
    return choices


def refreshed(account):
    refresh = account["refresh_token"]
    expires = account["expires_at"]
    access = core.cipher().decrypt(account["token"].encode()).decode()
    if not expires or expires > core.utcnow() + timedelta(minutes=2):
        return access, None
    if account["platform"] not in {"linkedin","google_business"} or not refresh:
        if expires <= core.utcnow():
            raise SocialError("The account token has expired. Reconnect it in Social accounts.",expired=True)
        return access,None
    client_id, secret = credentials(account["platform"])
    if not client_id or not secret:
        raise SocialError("Platform credentials are missing. Reconnect after configuring credentials.")
    data = {"grant_type":"refresh_token","client_id":client_id,"client_secret":secret,
            "refresh_token":core.cipher().decrypt(refresh.encode()).decode()}
    url = GOOGLE_TOKEN if account["platform"] == "google_business" else f"{LINKEDIN_AUTH}/accessToken"
    result = json_body(call("POST",url,data=data))
    return result["access_token"],(result["access_token"],result.get("refresh_token",data["refresh_token"]),expiry(result))


def post_text(post):
    return "\n\n".join(filter(None,(post["caption"]," ".join(post["hashtags"]))))


def remote_id(response, *, actual_publish=True):
    item = json_body(response, actual_publish).get("id")
    if not item:
        raise SocialError("The platform did not provide a publication ID.", uncertain=actual_publish)
    return str(item)


def instagram_ready(container, token):
    for _ in range(12):
        result = json_body(call("GET",f"{GRAPH}/{container}",token=token,params={"fields":"status_code"}))
        if result.get("status_code") == "FINISHED":
            return
        if result.get("status_code") in {"ERROR","EXPIRED"}:
            raise SocialError("Instagram could not ingest the image. Check the HTTPS media origin and image format.")
        time.sleep(2)
    raise SocialError("Instagram is still processing the media container.", retryable=True)


def publish(post, account, token):
    target = quote(account["external_id"],safe="")
    text = post_text(post)
    ids = post["media_ids"]
    platform = post["platform"]
    if platform == "instagram":
        if not core.MEDIA_ORIGIN:
            raise SocialError("Instagram requires a reachable HTTPS public media origin.")
        urls = [public_url(post["business_id"],media_id) for media_id in ids]
        if not urls:
            raise SocialError("Instagram needs at least one JPEG image.")
        if len(urls)==1:
            parent = {"image_url":urls[0],"caption":text}
        else:
            children = []
            for url in urls:
                child = remote_id(call("POST",f"{GRAPH}/{target}/media", token=token,
                                  data={"image_url":url,"is_carousel_item":"true"}), actual_publish=False)
                instagram_ready(child,token)
                children.append(child)
            parent = {"media_type":"CAROUSEL","children":",".join(children),"caption":text}
        container = remote_id(call("POST",f"{GRAPH}/{target}/media",token=token,data=parent),actual_publish=False)
        instagram_ready(container,token)
        result = remote_id(call("POST",f"{GRAPH}/{target}/media_publish",token=token,
                                data={"creation_id":container},actual_publish=True))
        return result, {"id":result,"container_id":container}

    if platform == "google_business":
        return publish_google(post, account, token)

    with core.db() as conn:
        paths = [media_file(conn,post["business_id"],media_id) for media_id in ids]
    path = paths[0] if paths else None

    if platform == "facebook":
        if len(paths) > 1:
            # Several photos: upload each unpublished, then one feed post that attaches them all.
            attached = []
            for item in paths:
                with item.open("rb") as image:
                    photo = remote_id(call("POST",f"{GRAPH}/{target}/photos",token=token,
                                           data={"published":"false"},files={"source":("creative.jpg",image,"image/jpeg")}),
                                      actual_publish=False)
                attached.append({"media_fbid":photo})
            data = {"message":text} | {f"attached_media[{index}]":json.dumps(item) for index,item in enumerate(attached)}
            external_id = remote_id(call("POST",f"{GRAPH}/{target}/feed",token=token,data=data,actual_publish=True))
            return external_id, {"id":external_id,"photos":[item["media_fbid"] for item in attached]}
        if path:
            with path.open("rb") as image:
                response = call("POST",f"{GRAPH}/{target}/photos", token=token, actual_publish=True,
                                data={"message":text},files={"source":("creative.jpg",image,"image/jpeg")})
            result = json_body(response,True)
            external_id = result.get("post_id") or result.get("id")
            if not external_id:
                raise SocialError("Facebook did not provide a publication ID.",uncertain=True)
            return str(external_id), {key:result[key] for key in ("post_id","id") if key in result}
        external_id = remote_id(call("POST",f"{GRAPH}/{target}/feed",token=token,
                                     data={"message":text},actual_publish=True))
        return external_id, {"id":external_id}

    body = {"author":account["external_id"],"commentary":text,"visibility":"PUBLIC",
            "distribution":{"feedDistribution":"MAIN_FEED","targetEntities":[],"thirdPartyDistributionChannels":[]},
            "lifecycleState":"PUBLISHED","isReshareDisabledByAuthor":False}
    images = [linkedin_image(item,account,token) for item in paths]
    alt = post["topic"][:120]
    if len(images) > 1:
        body["content"] = {"multiImage":{"images":[{"id":image,"altText":alt} for image in images]}}
    elif images:
        body["content"] = {"media":{"id":images[0],"altText":alt}}
    response = call("POST",f"{LINKEDIN}/rest/posts",linkedin=True,token=token,json=body,actual_publish=True)
    external_id = response.headers.get("x-restli-id")
    if not external_id:
        raise SocialError("LinkedIn did not provide a publication ID.",uncertain=True)
    return external_id, {"id":external_id}


def linkedin_image(path, account, token):
    asset = json_body(call("POST",f"{LINKEDIN}/rest/images",linkedin=True,token=token,
                           params={"action":"initializeUpload"},json={"initializeUploadRequest":{"owner":account["external_id"]}}))["value"]
    upload = urlsplit(asset["uploadUrl"])
    domain = upload.hostname or ""
    if upload.scheme != "https" or not (domain=="linkedin.com" or domain.endswith(".linkedin.com")) or upload.username:
        raise SocialError("LinkedIn returned an unexpected upload endpoint.")
    call("PUT",asset["uploadUrl"],token=token,content=path.read_bytes(),headers={"Content-Type":"image/jpeg"})
    return asset["image"]


def publish_google(post, account, token):
    """A Business Profile update (localPosts). Google fetches the photo from the public media origin."""
    location = account["external_id"]
    if not re.fullmatch(r"accounts/\d+/locations/\d+",location):
        raise SocialError("Reconnect the Google Business Profile location.")
    body = {"languageCode":"en","summary":post["caption"][:1500],"topicType":"STANDARD"}
    website = (post.get("creative") or {}).get("link") or ""
    if website.startswith("https://"):
        body["callToAction"] = {"actionType":"LEARN_MORE","url":website}
    if post["media_ids"]:
        if not core.MEDIA_ORIGIN:
            raise SocialError("Google Business Profile photos need a reachable HTTPS public media origin.")
        body["media"] = [{"mediaFormat":"PHOTO","sourceUrl":public_url(post["business_id"],post["media_ids"][0])}]
    result = json_body(call("POST",f"{GOOGLE_POSTS}/{location}/localPosts",token=token,json=body,actual_publish=True),True)
    if not result.get("name"):
        raise SocialError("Google did not provide a post ID.",uncertain=True)
    return result["name"], {"name":result["name"],"state":result.get("state"),"url":result.get("searchUrl")}


def conversations(platform, token, limit=20):
    """Recent direct-message threads with their latest messages, for an Instagram account or Facebook Page.
    The stored token is a Page token, so 'me' is the Page."""
    body = json_body(call("GET",f"{GRAPH}/me/conversations",token=token,params={
        "platform":"instagram" if platform=="instagram" else "messenger","limit":limit,
        "fields":"id,updated_time,messages.limit(5){id,message,from,created_time}"}))
    found = []
    for thread in body.get("data",[]):
        for item in thread.get("messages",{}).get("data",[]):
            sender = item.get("from") or {}
            if not item.get("message"):
                continue
            found.append({"id":str(item["id"]),"thread":str(thread["id"]),"message":item["message"],
                          "author":sender.get("name") or sender.get("username") or "",
                          "author_id":str(sender.get("id","")),"created":item.get("created_time")})
    return found


def send_message(platform, recipient_id, text, token):
    """Reply to a direct message. Meta allows this within 24 hours of the customer's last message."""
    result = json_body(call("POST",f"{GRAPH}/me/messages",token=token,actual_publish=True,json={
        "recipient":{"id":recipient_id},"messaging_type":"RESPONSE","message":{"text":text}}),True)
    if not result.get("message_id"):
        raise SocialError("The platform did not confirm the message.",uncertain=True)
    return str(result["message_id"])


# Instagram media metrics by product type, as Meta's reference lists them (v26/v27). Meta renames and retires
# metrics often, so a request that fails falls back to reach alone and then to the basic counts.
IG_MEDIA_METRICS = {
    "FEED": ["reach", "views", "saved", "shares", "total_interactions", "profile_visits", "follows"],
    "REELS": ["reach", "views", "saved", "shares", "total_interactions", "ig_reels_avg_watch_time", "reels_skip_rate"],
    "STORY": ["reach", "views", "shares", "replies", "profile_visits", "follows"],
}
# Our names for Meta's metrics, so every platform's numbers read the same.
METRIC_LABELS = {"saved": "saves", "total_interactions": "interactions", "ig_reels_avg_watch_time": "avg_watch_seconds",
                 "reels_skip_rate": "skip_rate", "post_total_media_view_unique": "reach", "post_media_view": "views",
                 "page_total_media_view_unique": "reach", "page_media_view": "views"}


def metric_value(item):
    """The number in one insights entry, whichever of Meta's two shapes it uses."""
    total = item.get("total_value")
    if isinstance(total, dict) and "value" in total:
        return total["value"]
    values = item.get("values") or []
    return values[-1].get("value") if values else None


def read_metrics(url, token, metrics, **params):
    """Insights for several metrics in one call. If Meta rejects the list (a retired or unsupported metric),
    ask for each metric on its own so one bad name doesn't lose the rest."""
    def fetch(names):
        body = json_body(call("GET", url, token=token, params={"metric": ",".join(names)} | params))
        found = {}
        for item in body.get("data", []):
            value = metric_value(item)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                name = item.get("name")
                if name == "ig_reels_avg_watch_time":
                    value = round(value / 1000, 1)  # milliseconds
                found[METRIC_LABELS.get(name, name)] = value
        return found
    try:
        return fetch(metrics)
    except SocialError as exc:
        if exc.expired or len(metrics) == 1:
            raise
    found = {}
    for name in metrics:
        try:
            found |= fetch([name])
        except SocialError as exc:
            if exc.expired:
                raise
    return found


def insights(platform, external_id, account, token):
    if platform == "google_business":
        raise SocialError("Business Profile post statistics are not available through the API.")
    target = quote(external_id,safe="")
    if platform == "instagram":
        counts = json_body(call("GET",f"{GRAPH}/{target}",token=token,params={"fields":"like_count,comments_count,media_product_type"}))
        values = {label:counts[key] for label,key in (("likes","like_count"),("comments","comments_count")) if key in counts}
        product = counts.get("media_product_type") if counts.get("media_product_type") in IG_MEDIA_METRICS else "FEED"
        if not has_insights(account):
            return values
        try:
            values |= read_metrics(f"{GRAPH}/{target}/insights", token, IG_MEDIA_METRICS[product])
        except SocialError as exc:
            if exc.expired:
                raise
        return values
    if platform == "facebook":
        body = json_body(call("GET",f"{GRAPH}/{target}",token=token,params={
            "fields":"reactions.limit(0).summary(true),comments.limit(0).summary(true),shares"}))
        values = {label:body[key]["summary"]["total_count"] for label,key in
                  (("reactions","reactions"),("comments","comments")) if "total_count" in body.get(key,{}).get("summary",{})}
        if isinstance(body.get("shares"), dict) and "count" in body["shares"]:
            values["shares"] = body["shares"]["count"]
        if has_insights(account):
            try:
                values |= read_metrics(f"{GRAPH}/{target}/insights", token,
                                       ["post_total_media_view_unique", "post_media_view"], period="lifetime")
            except SocialError as exc:
                if exc.expired:
                    raise
        return values
    if not account["external_id"].startswith("urn:li:organization:"):
        raise SocialError("LinkedIn member analytics require a separate approved analytics product.")
    stats = json_body(call("GET",f"{LINKEDIN}/rest/organizationalEntityShareStatistics",token=token,linkedin=True,
                      params={"q":"organizationalEntity","organizationalEntity":account["external_id"],
                              "ugcPosts[0]" if external_id.startswith("urn:li:ugcPost:") else "shares[0]":external_id}))
    values = (stats.get("elements") or [{}])[0].get("totalShareStatistics",{})
    return {label:values[key] for label,key in (("impressions","impressionCount"),("likes","likeCount"),
                     ("comments","commentCount"),("clicks","clickCount"),("shares","shareCount")) if key in values}


# Meta reports followers online by hour in Pacific time.
META_HOURS_ZONE = "America/Los_Angeles"


def breakdown(body):
    """{"25-34": 410, ...} from a total_value insights entry with one breakdown."""
    result = {}
    for item in body.get("data", []):
        for group in (item.get("total_value") or {}).get("breakdowns", []):
            for row in group.get("results", []):
                key = ",".join(str(value) for value in row.get("dimension_values", []))
                if key and isinstance(row.get("value"), (int, float)):
                    result[key] = row["value"]
    return result


def online_hours(body):
    """Followers online by UTC hour, from the latest day Meta reports."""
    from zoneinfo import ZoneInfo
    for item in body.get("data", []):
        for entry in reversed(item.get("values") or []):
            hours = entry.get("value")
            if not isinstance(hours, dict) or not hours:
                continue
            try:
                day = datetime.fromisoformat(str(entry.get("end_time", "")).replace("Z", "+00:00")).date()
            except ValueError:
                day = core.utcnow().date()
            zone = ZoneInfo(META_HOURS_ZONE)
            result = {}
            for hour, count in hours.items():
                if str(hour).isdigit() and isinstance(count, (int, float)):
                    moment = datetime(day.year, day.month, day.day, int(hour) % 24, tzinfo=zone)
                    utc = str(moment.astimezone(ZoneInfo("UTC")).hour)
                    result[utc] = result.get(utc, 0) + count
            return result
    return {}


def account_stats(account, token):
    """Today's numbers for a Facebook Page or Instagram account: {"stats", "audience", "online"}.

    Takes whatever Meta returns: demographics and online hours need 100+ followers, and every metric needs
    the analytics permission. Missing parts are left empty instead of failing the whole snapshot."""
    platform = account["platform"]
    target = quote(account["external_id"], safe="")
    if platform not in {"instagram", "facebook"}:
        raise SocialError("Account analytics are available for Facebook Pages and Instagram.")
    result = {"stats": {}, "audience": {}, "online": {}}
    fields = "followers_count,media_count" if platform == "instagram" else "followers_count,fan_count"
    basic = json_body(call("GET", f"{GRAPH}/{target}", token=token, params={"fields": fields}))
    if isinstance(basic.get("followers_count"), int):
        result["stats"]["followers"] = basic["followers_count"]
    if not has_insights(account):
        return result

    def optional(work):
        try:
            return work()
        except SocialError as exc:
            if exc.expired:
                raise
            return None

    url = f"{GRAPH}/{target}/insights"
    if platform == "facebook":
        result["stats"] |= optional(lambda: read_metrics(
            url, token, ["page_total_media_view_unique", "page_media_view"], period="day")) or {}
        return result
    result["stats"] |= optional(lambda: read_metrics(
        url, token, ["reach", "views", "profile_views", "accounts_engaged", "total_interactions", "website_clicks"],
        period="day", metric_type="total_value")) or {}
    for dimension in ("age", "gender", "city", "country"):
        found = optional(lambda: breakdown(json_body(call("GET", url, token=token, params={
            "metric": "follower_demographics", "period": "lifetime", "metric_type": "total_value",
            "timeframe": "this_month", "breakdown": dimension}))))
        if found:
            result["audience"][dimension] = found
    result["online"] = optional(lambda: online_hours(json_body(call("GET", url, token=token, params={
        "metric": "online_followers", "period": "lifetime"})))) or {}
    return result


def comments(platform, external_id, token, limit=50):
    """Top-level comments on a published post, newest first, as plain dicts."""
    target = quote(external_id,safe="")
    if platform == "facebook":
        body = json_body(call("GET",f"{GRAPH}/{target}/comments",token=token,params={
            "fields":"id,from{id,name},message,created_time","filter":"toplevel","order":"reverse_chronological","limit":limit}))
        return [{"id":str(item["id"]),"author":item.get("from",{}).get("name",""),"author_id":str(item.get("from",{}).get("id","")),
                 "message":item.get("message",""),"created":item.get("created_time")} for item in body.get("data",[]) if item.get("message")]
    if platform == "instagram":
        body = json_body(call("GET",f"{GRAPH}/{target}/comments",token=token,params={
            "fields":"id,text,username,timestamp,from{id,username}","limit":limit}))
        return [{"id":str(item["id"]),"author":item.get("username") or item.get("from",{}).get("username",""),
                 "author_id":str(item.get("from",{}).get("id","")),"message":item.get("text",""),"created":item.get("timestamp")}
                for item in body.get("data",[]) if item.get("text")]
    raise SocialError("Comment automation supports Facebook and Instagram.")


def reply(platform, comment_id, message, token):
    target = quote(comment_id,safe="")
    edge = "replies" if platform == "instagram" else "comments"
    return remote_id(call("POST",f"{GRAPH}/{target}/{edge}",token=token,data={"message":message},actual_publish=True))


# ---------- importing past posts ----------

HISTORY_LIMIT = 100
# Imported images are only fetched from the platforms' own image servers.
IMAGE_HOSTS = (".fbcdn.net", ".cdninstagram.com", ".licdn.com")


def history(platform, account, token, since, limit=HISTORY_LIMIT):
    """Posts an account published since `since` (aware datetime), newest first, with the counts the listing gives.

    Each item: id, caption, published (ISO time), image (URL or ''), link, kind (image, carousel, text, video), values.
    Videos and Reels are returned with kind 'video' so the caller can skip them."""
    cutoff = since.timestamp()
    found = []
    if platform in ("facebook", "instagram"):
        target = quote(account["external_id"], safe="")
        if platform == "facebook":
            url, params = f"{GRAPH}/{target}/published_posts", {
                "fields": "id,message,created_time,full_picture,permalink_url,attachments{media_type},shares,"
                          "reactions.limit(0).summary(true),comments.limit(0).summary(true)",
                "since": int(cutoff), "limit": 50}
        else:
            url, params = f"{GRAPH}/{target}/media", {
                "fields": "id,caption,media_type,media_product_type,media_url,thumbnail_url,permalink,timestamp,"
                          "like_count,comments_count", "limit": 50}
        for _ in range(10):
            body = json_body(call("GET", url, token=token, params=params))
            entries = [entry for entry in map(lambda item: meta_history_item(platform, item), body.get("data", [])) if entry]
            found += [entry for entry in entries if entry["time"] >= cutoff]
            older = any(entry["time"] < cutoff for entry in entries)
            after = body.get("paging", {}).get("cursors", {}).get("after")
            if older or not after or not body.get("paging", {}).get("next") or len(found) >= limit:
                break
            params = params | {"after": after}
    elif platform == "linkedin":
        if not account["external_id"].startswith("urn:li:organization:"):
            raise SocialError("LinkedIn only shares post history for organization pages, not personal profiles.")
        start = 0
        for _ in range(4):
            body = json_body(call("GET", f"{LINKEDIN}/rest/posts", token=token, linkedin=True, params={
                "q": "author", "author": account["external_id"], "count": 50, "start": start, "sortBy": "CREATED"}))
            elements = body.get("elements", [])
            for item in elements:
                when = (item.get("publishedAt") or item.get("createdAt") or 0) / 1000
                if item.get("lifecycleState", "PUBLISHED") != "PUBLISHED" or when < cutoff:
                    continue
                content = item.get("content") or {}
                media_id = (content.get("media") or {}).get("id", "")
                kind = ("video" if media_id.startswith("urn:li:video:") else "carousel" if content.get("multiImage")
                        else "image" if media_id else "text")
                found.append({"id": item["id"], "caption": item.get("commentary", ""), "time": when,
                              "image": "", "link": f"https://www.linkedin.com/feed/update/{item['id']}/", "kind": kind,
                              "values": {}})
            if len(elements) < 50 or len(found) >= limit or (elements and min(
                    (e.get("publishedAt") or e.get("createdAt") or 0) / 1000 for e in elements) < cutoff):
                break
            start += 50
    else:
        raise SocialError("Post history can be imported from Facebook, Instagram and LinkedIn.")
    found.sort(key=lambda item: item["time"], reverse=True)
    return found[:limit]


def meta_history_item(platform, item):
    try:
        if platform == "facebook":
            when = parse_time(item["created_time"])
            media_types = [a.get("media_type", "") for a in (item.get("attachments") or {}).get("data", [])]
            kind = ("video" if "video" in media_types else "carousel" if "album" in media_types
                    else "image" if item.get("full_picture") else "text")
            values = {"reactions": item.get("reactions", {}).get("summary", {}).get("total_count", 0),
                      "comments": item.get("comments", {}).get("summary", {}).get("total_count", 0),
                      "shares": (item.get("shares") or {}).get("count", 0)}
            return {"id": str(item["id"]), "caption": item.get("message", ""), "time": when,
                    "image": item.get("full_picture", ""), "link": item.get("permalink_url", ""), "kind": kind, "values": values}
        when = parse_time(item["timestamp"])
        media_type = item.get("media_type", "")
        kind = ("video" if media_type == "VIDEO" or item.get("media_product_type") == "REELS"
                else "carousel" if media_type == "CAROUSEL_ALBUM" else "image")
        return {"id": str(item["id"]), "caption": item.get("caption", ""), "time": when,
                "image": item.get("media_url") or item.get("thumbnail_url", ""), "link": item.get("permalink", ""),
                "kind": kind, "values": {"likes": item.get("like_count", 0), "comments": item.get("comments_count", 0)}}
    except (KeyError, TypeError, ValueError):
        return None


def parse_time(value):
    # Meta writes offsets as +0000, which fromisoformat reads from Python 3.11.
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def fetch_image(url):
    """Download a post image from a platform image server, or return None."""
    parts = urlsplit(url or "")
    if parts.scheme != "https" or not (parts.hostname or "").endswith(IMAGE_HOSTS):
        return None
    try:
        with httpx.Client(timeout=20, trust_env=False, follow_redirects=False) as client, \
                client.stream("GET", url) as response:
            if response.status_code != 200:
                return None
            data = b""
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > 10 * 1024 * 1024:
                    return None
            return data
    except httpx.HTTPError:
        return None
