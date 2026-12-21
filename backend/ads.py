"""Paid promotion of approved posts through Meta Ads, Google Ads or a local sandbox.

Every provider object is created paused and switched on only after all parts exist, so a
failure part-way through never leaves a half-built campaign spending money.
"""

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx

from . import core
from .social import GRAPH, META_VERSION, SocialError, credentials as meta_credentials, expiry, oauth_callback

PROVIDERS = ("meta_ads", "google_ads")
PROVIDER_NAME = {"meta_ads": "Meta Ads", "google_ads": "Google Ads"}
GOOGLE_VERSION = os.getenv("GOOGLE_ADS_API_VERSION", "v26")
GOOGLE = f"https://googleads.googleapis.com/{GOOGLE_VERSION}"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
META_ADS_SCOPES = ["ads_management", "ads_read", "pages_show_list", "pages_read_engagement", "pages_manage_ads"]
# Meta reports these currencies without a minor unit.
WHOLE_CURRENCIES = {"CLP", "COP", "CRC", "HUF", "ISK", "IDR", "JPY", "KRW", "PYG", "TWD", "VND"}


class LaunchError(SocialError):
    def __init__(self, message, created=None, **flags):
        super().__init__(message, **flags)
        self.created = created or {}


@dataclass
class AdChoice:
    external_id: str
    label: str
    token: str
    refresh_token: str | None
    expires_at: str | None
    currency: str
    details: dict = field(default_factory=dict)


def sandbox_enabled():
    return os.getenv("SANDBOX_MODE", "false").lower() == "true"


def configured(provider):
    if provider == "meta_ads":
        return all(meta_credentials("facebook"))
    return all(os.getenv(key) for key in ("GOOGLE_ADS_CLIENT_ID", "GOOGLE_ADS_CLIENT_SECRET", "GOOGLE_ADS_DEVELOPER_TOKEN"))


def request(method, url, *, token=None, headers=None, actual_spend=False, **kwargs):
    """Like social.call, but surfaces the provider's error message, which ads setup problems depend on."""
    headers = dict(headers or {})
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with httpx.Client(timeout=30, trust_env=False) as client:
            response = client.request(method, url, headers=headers, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise SocialError("Could not connect to the ads platform.", retryable=True) from exc
    except httpx.RequestError as exc:
        raise SocialError("The ads platform response was interrupted.", uncertain=actual_spend) from exc
    try:
        body = response.json()
    except ValueError:
        body = {}
    if 200 <= response.status_code < 300:
        if not isinstance(body, dict):
            raise SocialError("The ads platform returned an unreadable response.", uncertain=actual_spend)
        return body
    error = body.get("error", {}) if isinstance(body, dict) else {}
    message = ""
    if isinstance(error, dict):
        message = error.get("error_user_msg") or error.get("message") or ""
        details = error.get("details") or []
        for item in details if isinstance(details, list) else []:
            for failure in (item.get("errors") or []) if isinstance(item, dict) else []:
                message = failure.get("message") or message
    status = response.status_code
    expired = status == 401 or (isinstance(error, dict) and error.get("code") in (102, 190))
    raise SocialError(f"{'Reauthorize the ads account. ' if expired else ''}Ads platform returned HTTP {status}"
                      + (f": {str(message)[:300]}" if message else "."),
                      retryable=status == 429 or (status >= 500 and not actual_spend),
                      uncertain=actual_spend and status >= 500, expired=expired)


# ---------- connection ----------

def authorization_url(provider, state):
    if not configured(provider):
        raise SocialError(f"{PROVIDER_NAME[provider]} credentials are missing from the server configuration.")
    if provider == "meta_ads":
        client_id, _ = meta_credentials("facebook")
        return f"https://www.facebook.com/{META_VERSION}/dialog/oauth?" + urlencode({
            "client_id": client_id, "redirect_uri": oauth_callback(provider), "state": state,
            "response_type": "code", "scope": ",".join(META_ADS_SCOPES)})
    return GOOGLE_AUTH + "?" + urlencode({
        "client_id": os.getenv("GOOGLE_ADS_CLIENT_ID"), "redirect_uri": oauth_callback(provider), "state": state,
        "response_type": "code", "scope": "https://www.googleapis.com/auth/adwords",
        "access_type": "offline", "prompt": "consent"})


def google_headers():
    headers = {"developer-token": os.getenv("GOOGLE_ADS_DEVELOPER_TOKEN", "")}
    login = os.getenv("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "").replace("-", "")
    if login:
        headers["login-customer-id"] = login
    return headers


def google_search(customer, token, query):
    body = request("POST", f"{GOOGLE}/customers/{customer}/googleAds:search", token=token,
                   headers=google_headers(), json={"query": query})
    return body.get("results", [])


def exchange(provider, code):
    if provider == "meta_ads":
        client_id, secret = meta_credentials("facebook")
        short = request("GET", f"{GRAPH}/oauth/access_token", params={
            "client_id": client_id, "client_secret": secret, "code": code, "redirect_uri": oauth_callback(provider)})
        tokens = request("GET", f"{GRAPH}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": client_id, "client_secret": secret,
            "fb_exchange_token": short["access_token"]})
        access = tokens["access_token"]
        grants = request("GET", f"{GRAPH}/me/permissions", token=access)
        granted = {item["permission"] for item in grants.get("data", []) if item.get("status") == "granted"}
        if {"ads_management", "pages_show_list"} - granted:
            raise SocialError("Meta did not grant ads_management and page access to this app.")
        pages = request("GET", f"{GRAPH}/me/accounts", token=access, params={"fields": "id,name", "limit": 100})
        page_list = [{"id": str(page["id"]), "name": page.get("name", "")} for page in pages.get("data", [])]
        result = request("GET", f"{GRAPH}/me/adaccounts", token=access,
                         params={"fields": "account_id,name,currency,account_status", "limit": 100})
        return [AdChoice("act_" + str(item["account_id"]), item.get("name") or "Ad account " + str(item["account_id"]),
                         access, None, expiry(tokens), item.get("currency", "INR"), {"pages": page_list})
                for item in result.get("data", []) if item.get("account_status") == 1]
    tokens = request("POST", GOOGLE_TOKEN, data={
        "code": code, "client_id": os.getenv("GOOGLE_ADS_CLIENT_ID"), "client_secret": os.getenv("GOOGLE_ADS_CLIENT_SECRET"),
        "redirect_uri": oauth_callback(provider), "grant_type": "authorization_code"})
    if not tokens.get("refresh_token"):
        raise SocialError("Google did not return offline access. Remove the app's access in your Google account and reconnect.")
    access = tokens["access_token"]
    listed = request("GET", f"{GOOGLE}/customers:listAccessibleCustomers", token=access, headers=google_headers())
    choices = []
    for name in listed.get("resourceNames", [])[:25]:
        customer = name.rsplit("/", 1)[-1]
        try:
            rows = google_search(customer, access, "SELECT customer.id, customer.descriptive_name, customer.currency_code, "
                                                   "customer.manager, customer.test_account FROM customer LIMIT 1")
        except SocialError:
            continue
        info = (rows or [{}])[0].get("customer", {})
        if not info or info.get("manager"):
            continue
        label = info.get("descriptiveName") or "Google Ads " + customer
        choices.append(AdChoice(customer, label + (" (test account)" if info.get("testAccount") else ""), access,
                                tokens["refresh_token"], None, info.get("currencyCode", "INR"),
                                {"test_account": bool(info.get("testAccount"))}))
    return choices


_google_tokens = {}


def access_token(account):
    if account["sandbox"]:
        return ""
    if account["provider"] == "meta_ads":
        if account["expires_at"] and account["expires_at"] <= core.utcnow():
            raise SocialError("The Meta Ads token expired. Reconnect the ad account.", expired=True)
        return core.cipher().decrypt(account["token"].encode()).decode()
    cached = _google_tokens.get(account["id"])
    if cached and cached[1] > time.time() + 60:
        return cached[0]
    refresh = core.cipher().decrypt(account["refresh_token"].encode()).decode()
    tokens = request("POST", GOOGLE_TOKEN, data={
        "grant_type": "refresh_token", "refresh_token": refresh,
        "client_id": os.getenv("GOOGLE_ADS_CLIENT_ID"), "client_secret": os.getenv("GOOGLE_ADS_CLIENT_SECRET")})
    _google_tokens[account["id"]] = (tokens["access_token"], time.time() + int(tokens.get("expires_in", 3600)))
    return tokens["access_token"]


# ---------- helpers ----------

def minor_units(amount, currency):
    value = Decimal(str(amount))
    if currency.upper() not in WHOLE_CURRENCIES:
        value *= 100
    return int(value.to_integral_value(rounding=ROUND_DOWN))


def micros(amount):
    return int((Decimal(str(amount)) * 1_000_000).to_integral_value(rounding=ROUND_DOWN))


def campaign_name(campaign):
    return f"TwoByte #{campaign['id']} · {campaign['name']}"[:250]


def facebook_story(post):
    """The id of the post as published on a Facebook Page, which an ad can boost as it is."""
    external = post.get("external_id") or ""
    if post.get("platform") == "facebook" and post.get("status") == "published" and "_" in external:
        return external
    return None


def validate(campaign, post):
    """Raise ValueError with a readable reason when a campaign cannot be launched as configured."""
    copy, audience = campaign["copy"], campaign["audience"]
    link = copy.get("link", "")
    if campaign["provider"] == "google_ads":
        headlines = [h for h in copy.get("headlines", []) if h.strip()]
        descriptions = [d for d in copy.get("descriptions", []) if d.strip()]
        if not link:
            raise ValueError("Google Search ads need a landing page link.")
        if not 3 <= len(headlines) <= 15 or any(len(h) > 30 for h in headlines):
            raise ValueError("Google needs 3 to 15 headlines of at most 30 characters.")
        if not 2 <= len(descriptions) <= 4 or any(len(d) > 90 for d in descriptions):
            raise ValueError("Google needs 2 to 4 descriptions of at most 90 characters.")
        if not audience.get("keywords"):
            raise ValueError("Add at least one search keyword.")
        return
    if campaign["objective"] == "engagement":
        if post["platform"] != "facebook" or post["status"] != "published" or "_" not in (post["external_id"] or ""):
            raise ValueError("Engagement boosts need a post that is already published on a Facebook Page.")
    elif campaign["objective"] == "reach":
        if not facebook_story(post):
            if not post["media_ids"]:
                raise ValueError("Reach ads need the post's image.")
            if not copy.get("primary_text"):
                raise ValueError("Add the ad text.")
    else:
        if not link:
            raise ValueError("Traffic ads need a landing page link.")
        if not post["media_ids"]:
            raise ValueError("Traffic ads need the post's image.")
        if not copy.get("primary_text") or not copy.get("headline"):
            raise ValueError("Add the ad text and headline.")


# ---------- launch, pause, report ----------

def launch(campaign, account, post, image_path, page_id=None):
    if account["sandbox"]:
        return {"campaign_id": f"sandbox-{campaign['id']}", "sandbox": True}
    token = access_token(account)
    if account["provider"] == "meta_ads":
        return meta_launch(campaign, account, post, image_path, page_id, token)
    return google_launch(campaign, account, token)


def meta_launch(campaign, account, post, image_path, page_id, token):
    act, copy, audience = account["external_id"], campaign["copy"], campaign["audience"]
    created = {}
    engagement = campaign["objective"] == "engagement"
    try:
        created["campaign_id"] = request("POST", f"{GRAPH}/{act}/campaigns", token=token, data={
            "name": campaign_name(campaign), "status": "PAUSED",
            "objective": "OUTCOME_ENGAGEMENT" if engagement else "OUTCOME_TRAFFIC",
            "special_ad_categories": "[]", "is_adset_budget_sharing_enabled": "false"})["id"]
        targeting = {"geo_locations": {"countries": audience.get("countries") or ["IN"]},
                     "age_min": audience.get("age_min", 18), "age_max": audience.get("age_max", 65),
                     "targeting_automation": {"advantage_audience": 0}}
        # A lifetime budget with an end time is enforced by Meta itself: the hard spending cap.
        created["adset_id"] = request("POST", f"{GRAPH}/{act}/adsets", token=token, data={
            "name": campaign_name(campaign), "campaign_id": created["campaign_id"], "status": "ACTIVE",
            "lifetime_budget": str(minor_units(campaign["total_budget"], campaign["currency"])),
            "start_time": max(campaign["start_at"], core.utcnow()).isoformat(), "end_time": campaign["end_at"].isoformat(),
            "billing_event": "IMPRESSIONS", "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "optimization_goal": "POST_ENGAGEMENT" if engagement else "LINK_CLICKS",
            "targeting": core_json(targeting)})["id"]
        if engagement:
            story = {"object_story_id": post["external_id"]}
        else:
            if not page_id:
                raise SocialError("Choose the Facebook Page the ad runs as. Reconnect Meta Ads if none are listed.")
            with image_path.open("rb") as image:
                uploaded = request("POST", f"{GRAPH}/{act}/adimages", token=token,
                                   files={"filename": ("creative.jpg", image, "image/jpeg")})
            image_hash = next(iter(uploaded.get("images", {}).values()))["hash"]
            link = copy["link"]
            story = {"object_story_spec": core_json({"page_id": page_id, "link_data": {
                "image_hash": image_hash, "link": link, "message": copy.get("primary_text", ""),
                "name": copy.get("headline", ""), "description": copy.get("description", ""),
                "call_to_action": {"type": copy.get("call_to_action", "LEARN_MORE"), "value": {"link": link}}}})}
        created["creative_id"] = request("POST", f"{GRAPH}/{act}/adcreatives", token=token,
                                         data={"name": campaign_name(campaign), **story})["id"]
        created["ad_id"] = request("POST", f"{GRAPH}/{act}/ads", token=token, data={
            "name": campaign_name(campaign), "adset_id": created["adset_id"], "status": "ACTIVE",
            "creative": core_json({"creative_id": created["creative_id"]})})["id"]
        request("POST", f"{GRAPH}/{created['campaign_id']}", token=token, data={"status": "ACTIVE"}, actual_spend=True)
    except SocialError as exc:
        raise LaunchError(str(exc), created, uncertain=exc.uncertain, expired=exc.expired) from exc
    except (KeyError, StopIteration, TypeError) as exc:
        raise LaunchError("Meta returned an incomplete response while building the ad.", created) from exc
    return created


def google_mutate(customer, token, resource, operations, actual_spend=False):
    body = request("POST", f"{GOOGLE}/customers/{customer}/{resource}:mutate", token=token,
                   headers=google_headers(), json={"operations": operations}, actual_spend=actual_spend)
    return [item["resourceName"] for item in body.get("results", [])]


def google_launch(campaign, account, token):
    customer, copy, audience = account["external_id"], campaign["copy"], campaign["audience"]
    zone = ZoneInfo(campaign.get("timezone") or "UTC")
    created = {}
    try:
        created["budget"] = google_mutate(customer, token, "campaignBudgets", [{"create": {
            "name": campaign_name(campaign) + " budget", "amountMicros": str(micros(campaign["daily_budget"])),
            "deliveryMethod": "STANDARD", "explicitlyShared": False}}])[0]
        created["campaign"] = google_mutate(customer, token, "campaigns", [{"create": {
            "name": campaign_name(campaign), "status": "PAUSED", "advertisingChannelType": "SEARCH",
            "campaignBudget": created["budget"], "targetSpend": {},
            "networkSettings": {"targetGoogleSearch": True, "targetSearchNetwork": False,
                                "targetContentNetwork": False, "targetPartnerSearchNetwork": False},
            "startDateTime": max(campaign["start_at"], core.utcnow()).astimezone(zone).strftime("%Y-%m-%d 00:00:00"),
            "endDateTime": campaign["end_at"].astimezone(zone).strftime("%Y-%m-%d 23:59:59"),
            "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}}])[0]
        targets = []
        for country in audience.get("countries") or []:
            if audience.get("locations"):
                break
            rows = google_search(customer, token, "SELECT geo_target_constant.resource_name FROM geo_target_constant "
                                 f"WHERE geo_target_constant.country_code = '{country}' "
                                 "AND geo_target_constant.target_type = 'Country' LIMIT 1")
            targets += [row["geoTargetConstant"]["resourceName"] for row in rows]
        if audience.get("locations"):
            suggested = request("POST", f"{GOOGLE}/geoTargetConstants:suggest", token=token, headers=google_headers(),
                                json={"locale": "en", "countryCode": (audience.get("countries") or ["IN"])[0],
                                      "locationNames": {"names": audience["locations"]}})
            targets += [item["geoTargetConstant"]["resourceName"]
                        for item in suggested.get("geoTargetConstantSuggestions", [])[:10]]
        if not targets:
            raise SocialError("Google could not match the target locations.")
        google_mutate(customer, token, "campaignCriteria", [
            {"create": {"campaign": created["campaign"], "location": {"geoTargetConstant": target}}}
            for target in dict.fromkeys(targets)])
        created["ad_group"] = google_mutate(customer, token, "adGroups", [{"create": {
            "name": campaign_name(campaign), "campaign": created["campaign"], "status": "ENABLED",
            "type": "SEARCH_STANDARD"}}])[0]
        google_mutate(customer, token, "adGroupAds", [{"create": {"adGroup": created["ad_group"], "status": "ENABLED", "ad": {
            "finalUrls": [copy["link"]], "responsiveSearchAd": {
                "headlines": [{"text": text} for text in copy["headlines"][:15]],
                "descriptions": [{"text": text} for text in copy["descriptions"][:4]]}}}}])
        google_mutate(customer, token, "adGroupCriteria", [
            {"create": {"adGroup": created["ad_group"], "status": "ENABLED",
                        "keyword": {"text": keyword[:80], "matchType": "PHRASE"}}} for keyword in audience["keywords"][:30]])
        google_mutate(customer, token, "campaigns", [{"update": {"resourceName": created["campaign"], "status": "ENABLED"},
                                                     "updateMask": "status"}], actual_spend=True)
    except SocialError as exc:
        raise LaunchError(str(exc), created, uncertain=exc.uncertain, expired=exc.expired) from exc
    except (KeyError, IndexError, TypeError) as exc:
        raise LaunchError("Google returned an incomplete response while building the campaign.", created) from exc
    return created


# ---------- auto budget: one shared Meta campaign per client and month ----------

def pool_name(pool):
    return f"TwoByte auto budget · {pool['month']:%B %Y}"


def pool_create(pool, account, budget, end_at):
    """Create the month's shared campaign, paused. Its lifetime budget is enforced by Meta, and Meta moves it
    between the ad sets (one per boosted post) by reach."""
    if account["sandbox"]:
        return {"campaign_id": f"sandbox-pool-{pool['id']}"}
    token = access_token(account)
    return {"campaign_id": request("POST", f"{GRAPH}/{account['external_id']}/campaigns", token=token, data={
        "name": pool_name(pool), "status": "PAUSED", "objective": "OUTCOME_AWARENESS", "special_ad_categories": "[]",
        "lifetime_budget": str(minor_units(budget, pool["currency"])), "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
        "stop_time": end_at.isoformat()})["id"]}


def pool_add(pool, campaign, account, post, image_path, page_id):
    """Add one boosted post to the shared campaign: an ad set optimising for reach, its creative and ad.
    The ad set has no budget of its own; it is created paused and switched on last."""
    if account["sandbox"]:
        return {"adset_id": f"sandbox-adset-{campaign['id']}", "ad_id": f"sandbox-ad-{campaign['id']}"}
    token = access_token(account)
    act, copy, audience = account["external_id"], campaign["copy"], campaign["audience"]
    created = {}
    try:
        targeting = {"geo_locations": {"countries": audience.get("countries") or ["IN"]},
                     "age_min": audience.get("age_min", 18), "age_max": audience.get("age_max", 65),
                     "targeting_automation": {"advantage_audience": 0}}
        created["adset_id"] = request("POST", f"{GRAPH}/{act}/adsets", token=token, data={
            "name": campaign_name(campaign), "campaign_id": pool["external"]["campaign_id"], "status": "PAUSED",
            "start_time": max(campaign["start_at"], core.utcnow()).isoformat(), "end_time": campaign["end_at"].isoformat(),
            "billing_event": "IMPRESSIONS", "optimization_goal": "REACH", "targeting": core_json(targeting)})["id"]
        story = facebook_story(post)
        if story:
            creative = {"object_story_id": story}
        else:
            if not page_id:
                raise SocialError("Choose the Facebook Page the ad runs as. Reconnect Meta Ads if none are listed.")
            with image_path.open("rb") as image:
                uploaded = request("POST", f"{GRAPH}/{act}/adimages", token=token,
                                   files={"filename": ("creative.jpg", image, "image/jpeg")})
            image_hash = next(iter(uploaded.get("images", {}).values()))["hash"]
            if copy.get("link"):
                spec = {"link_data": {"image_hash": image_hash, "link": copy["link"], "message": copy.get("primary_text", ""),
                                      "name": copy.get("headline", ""), "description": copy.get("description", ""),
                                      "call_to_action": {"type": copy.get("call_to_action", "LEARN_MORE"),
                                                         "value": {"link": copy["link"]}}}}
            else:
                spec = {"photo_data": {"image_hash": image_hash, "caption": copy.get("primary_text", "")}}
            creative = {"object_story_spec": core_json({"page_id": page_id, **spec})}
        created["creative_id"] = request("POST", f"{GRAPH}/{act}/adcreatives", token=token,
                                         data={"name": campaign_name(campaign), **creative})["id"]
        created["ad_id"] = request("POST", f"{GRAPH}/{act}/ads", token=token, data={
            "name": campaign_name(campaign), "adset_id": created["adset_id"], "status": "ACTIVE",
            "creative": core_json({"creative_id": created["creative_id"]})})["id"]
        request("POST", f"{GRAPH}/{created['adset_id']}", token=token, data={"status": "ACTIVE"}, actual_spend=True)
    except SocialError as exc:
        raise LaunchError(str(exc), created, uncertain=exc.uncertain, expired=exc.expired) from exc
    except (KeyError, StopIteration, TypeError) as exc:
        raise LaunchError("Meta returned an incomplete response while building the ad.", created) from exc
    return created


def pool_budget(pool, account, budget):
    """Set the shared campaign's lifetime budget (never below what it has already spent)."""
    if account["sandbox"]:
        return
    request("POST", f"{GRAPH}/{pool['external']['campaign_id']}", token=access_token(account),
            data={"lifetime_budget": str(minor_units(budget, pool["currency"]))})


def pool_set_active(pool, account, active):
    if account["sandbox"] or not pool["external"].get("campaign_id"):
        return
    request("POST", f"{GRAPH}/{pool['external']['campaign_id']}", token=access_token(account),
            data={"status": "ACTIVE" if active else "PAUSED"}, actual_spend=active)


def ad_quality(campaign_id):
    """Sandbox only: people reached per rupee, fixed for each ad so that some ads are clearly stronger."""
    return 40 + int(core.digest(f"reach-{campaign_id}")[:6], 16) % 160


def simulate_pool(pool, members, now=None):
    """Sandbox delivery for a shared campaign: the rest of the budget is spread evenly over the rest of the
    month (about 92% delivered), and Meta's optimiser gives stronger ads a larger share."""
    now = now or core.utcnow()
    spends = {row["id"]: Decimal(row["spend"]) for row in members}
    live = [row for row in members if row["status"] == "active" and row["start_at"] < now]
    since = pool["synced_at"] or min((row["synced_at"] or row["start_at"] for row in live), default=now)
    month_end = max((row["end_at"] for row in members), default=now)
    until = min(now, month_end)
    if live and until > since:
        remaining = Decimal(pool["budget"]) - sum(spends.values())
        days_left = Decimal(max((month_end - since) / timedelta(days=1), 1))
        elapsed = Decimal((until - since) / timedelta(days=1))
        amount = max(min(remaining, remaining / days_left * elapsed * Decimal("0.92")), Decimal(0))
        weights = {row["id"]: Decimal(ad_quality(row["id"]) ** 2) for row in live}
        total = sum(weights.values())
        for row in live:
            spends[row["id"]] += amount * weights[row["id"]] / total
    results = {}
    for row in members:
        spend = spends[row["id"]].quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        reach = int(spend * ad_quality(row["id"]))
        impressions = int(reach * 1.35)
        clicks = int(impressions * 0.012)
        results[row["id"]] = (spend, {"reach": reach, "impressions": impressions, "clicks": clicks,
                                      "ctr": round(clicks / impressions * 100, 2) if impressions else 0.0, "sandbox": True,
                                      "audience": sandbox_audience(row["id"], reach)})
    return results


def set_active(campaign, account, active):
    external = campaign["external"]
    if account["sandbox"]:
        return
    token = access_token(account)
    if account["provider"] == "meta_ads":
        if campaign.get("auto") and external.get("adset_id"):
            # In the shared campaign only this post's ad set is switched; the others keep running.
            request("POST", f"{GRAPH}/{external['adset_id']}", token=token, data={"status": "ACTIVE" if active else "PAUSED"})
            return
        if external.get("campaign_id"):
            request("POST", f"{GRAPH}/{external['campaign_id']}", token=token, data={"status": "ACTIVE" if active else "PAUSED"})
        return
    if external.get("campaign"):
        google_mutate(account["external_id"], token, "campaigns", [{
            "update": {"resourceName": external["campaign"], "status": "ENABLED" if active else "PAUSED"}, "updateMask": "status"}])


def report(campaign, account):
    """Return (lifetime spend, metrics) for a launched campaign."""
    external = campaign["external"]
    if account["sandbox"]:
        return simulate(campaign)
    token = access_token(account)
    if account["provider"] == "meta_ads":
        node = external["adset_id"] if campaign.get("auto") else external["campaign_id"]
        body = request("GET", f"{GRAPH}/{node}/insights", token=token, params={
            "fields": "spend,impressions,reach,clicks,ctr,actions", "date_preset": "maximum"})
        row = (body.get("data") or [{}])[0]
        actions = {item.get("action_type"): float(item.get("value", 0)) for item in row.get("actions", []) or []}
        metrics = {"impressions": int(row.get("impressions", 0) or 0), "reach": int(row.get("reach", 0) or 0),
                   "clicks": int(row.get("clicks", 0) or 0), "ctr": round(float(row.get("ctr", 0) or 0), 2)}
        for label, key in (("leads", "lead"), ("link_clicks", "link_click"), ("engagements", "post_engagement")):
            if key in actions:
                metrics[label] = int(actions[key])
        previous = campaign.get("metrics") or {}
        if due_breakdown(previous):
            metrics["audience"] = meta_breakdowns(node, token) or previous.get("audience", {})
            metrics["audience_at"] = core.utcnow().isoformat()
        elif previous.get("audience"):
            metrics["audience"], metrics["audience_at"] = previous["audience"], previous["audience_at"]
        return Decimal(str(row.get("spend", "0") or "0")), metrics
    rows = google_search(account["external_id"], token,
                         "SELECT metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions, "
                         f"metrics.ctr FROM campaign WHERE campaign.resource_name = '{external['campaign']}'")
    values = (rows or [{}])[0].get("metrics", {})
    spend = Decimal(str(values.get("costMicros", "0"))) / 1_000_000
    return spend, {"impressions": int(values.get("impressions", 0)), "clicks": int(values.get("clicks", 0)),
                   "conversions": round(float(values.get("conversions", 0)), 1),
                   "ctr": round(float(values.get("ctr", 0)) * 100, 2)}


# Who an ad reached, by Meta's breakdown name. Refreshed every few hours: each breakdown is a separate call.
BREAKDOWNS = {"age": "age", "gender": "gender", "placement": "publisher_platform", "region": "region"}
BREAKDOWN_HOURS = 6


def due_breakdown(metrics):
    stamp = metrics.get("audience_at")
    if not stamp:
        return True
    try:
        return datetime.fromisoformat(stamp) < core.utcnow() - timedelta(hours=BREAKDOWN_HOURS)
    except ValueError:
        return True


def meta_breakdowns(node, token):
    """People reached by age, gender, placement (Facebook, Instagram...) and region. A breakdown Meta refuses
    (some need opting in) is left out."""
    result = {}
    for label, name in BREAKDOWNS.items():
        try:
            body = request("GET", f"{GRAPH}/{node}/insights", token=token, params={
                "fields": "reach", "breakdowns": name, "date_preset": "maximum", "limit": 100})
        except SocialError as exc:
            if exc.expired:
                raise
            continue
        values = {str(row[name]): int(row.get("reach", 0) or 0) for row in body.get("data", []) if row.get(name) is not None}
        if values:
            result[label] = dict(sorted(values.items(), key=lambda pair: -pair[1])[:10])
    return result


def sandbox_audience(campaign_id, reach):
    """Sandbox only: a believable split of an ad's reach, fixed per ad."""
    seed = int(core.digest(f"audience-{campaign_id}")[:8], 16)
    def split(labels, weights):
        total = sum(weights)
        return {label: int(reach * weight / total) for label, weight in zip(labels, weights) if reach}
    young = 3 + seed % 5
    return {"age": split(["18-24", "25-34", "35-44", "45-54", "55-64"], [young, 9, 7 + seed % 3, 4, 2]),
            "gender": split(["female", "male"], [5 + seed % 3, 5]),
            "placement": split(["instagram", "facebook"], [6 + seed % 4, 4]),
            "region": split(["Tamil Nadu", "Karnataka", "Kerala"], [7, 2 + seed % 3, 1])}


def simulate(campaign):
    """Sandbox delivery: spend accrues at about 92% of the daily budget while active, never past the cap."""
    spend = Decimal(campaign["spend"])
    now = core.utcnow()
    if campaign["status"] == "active" and campaign["synced_at"] and now > campaign["start_at"]:
        since = max(campaign["synced_at"], campaign["start_at"])
        until = min(now, campaign["end_at"])
        if until > since:
            days = Decimal((until - since) / timedelta(days=1))
            spend += Decimal(campaign["daily_budget"]) * days * Decimal("0.92")
    spend = min(spend, Decimal(campaign["total_budget"])).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    impressions = int(spend * 140)
    clicks = int(impressions * 0.021)
    metrics = {"impressions": impressions, "reach": int(impressions * .72), "clicks": clicks,
               "ctr": round(clicks / impressions * 100, 2) if impressions else 0.0, "sandbox": True}
    if campaign.get("provider") == "meta_ads":
        metrics["audience"] = sandbox_audience(campaign["id"], metrics["reach"])
    return spend, metrics


def core_json(value):
    return json.dumps(value, separators=(",", ":"))
