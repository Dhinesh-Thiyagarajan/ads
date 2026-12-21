"""Background work after publication: comments, metrics, paid promotion and performance learning."""

import json
import logging
import re
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from statistics import median
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import ads, core, media, quality, social
from .ai import GenerationError, engine
from .schemas import AIConfig, Audience, GrowthSettings

log = logging.getLogger("postroom.growth")
GROWTH_LOCK = 292233
LIVE = ("approved", "launching", "active", "paused", "completed")
MIN_LEARNING_POSTS = 4
# Engagement keeps arriving for a few days, so newer posts would always look weakest.
MATURE_DAYS = 3
# A post type needs this many posts before the guidance may steer away from it.
MIN_TYPE_POSTS = 5


def growth_settings(raw):
    # Ignore settings from older versions (such as the former day-based learning interval).
    known = {key: value for key, value in (raw or {}).items() if key in GrowthSettings.model_fields}
    return GrowthSettings.model_validate(known)


def brand(conn, business_id):
    row = conn.execute(
        """SELECT p.details,c.settings AS ai,b.timezone FROM profiles p JOIN ai_configs c USING (business_id)
           JOIN businesses b ON b.id=p.business_id WHERE p.business_id=%s""", (business_id,)).fetchone()
    if not row:
        raise GenerationError("Complete the business profile first.")
    return row["details"], AIConfig.model_validate(row["ai"]), row["timezone"]


def active_guidance(conn, business_id):
    row = conn.execute("SELECT guidance FROM prompt_versions WHERE business_id=%s AND active", (business_id,)).fetchone()
    return row["guidance"] if row else ""


def due(last, interval):
    return last is None or last <= core.utcnow() - interval


def mark(conn, business_id, column):
    conn.execute(f"UPDATE growth_state SET {column}=now() WHERE business_id=%s", (business_id,))


# ---------- comments ----------

def sync_comments(business_id, cfg):
    with core.db() as conn:
        rows = conn.execute(
            """SELECT p.id AS post_id,p.platform AS post_platform,p.external_id AS post_external,a.*
               FROM posts p JOIN accounts a ON a.id=p.account_id AND a.business_id=p.business_id
               WHERE p.business_id=%s AND p.status='published' AND p.deleted_at IS NULL AND p.external_id IS NOT NULL
                 AND p.platform IN ('facebook','instagram') AND a.status='connected'
                 AND p.published_at > now() - make_interval(days=>%s)""", (business_id, cfg.comment_window_days)).fetchall()
    added = 0
    for row in rows:
        try:
            token, _ = social.refreshed(row)
            found = social.comments(row["post_platform"], row["post_external"], token)
        except social.SocialError as exc:
            with core.db() as conn:
                if exc.expired and conn.execute("UPDATE accounts SET status='expired' WHERE id=%s AND status='connected'",
                                                (row["id"],)).rowcount:
                    core.notify(conn, business_id, "account_expired", f"Reconnect {row['label']} to keep reading comments.")
                conn.execute("UPDATE growth_state SET last_error=%s WHERE business_id=%s", (str(exc), business_id))
            continue
        with core.db() as conn:
            for item in found:
                if item["author_id"] and item["author_id"] == row["external_id"]:
                    continue  # the business's own replies and comments
                added += conn.execute(
                    """INSERT INTO comments(business_id,post_id,platform,external_id,author,author_id,message,commented_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,COALESCE(%s::timestamptz,now())) ON CONFLICT DO NOTHING""",
                    (business_id, row["post_id"], row["post_platform"], item["id"], item["author"][:120],
                     item["author_id"][:80], item["message"][:4000], item["created"])).rowcount
    return added


def sync_messages(business_id):
    """Direct messages to connected Instagram accounts and Facebook Pages join the comment inbox."""
    if not social.messaging_enabled():
        return 0
    with core.db() as conn:
        accounts = conn.execute(
            """SELECT * FROM accounts WHERE business_id=%s AND status='connected' AND platform IN ('facebook','instagram')
               AND (scopes && ARRAY['pages_messaging','instagram_manage_messages'])""", (business_id,)).fetchall()
    added = 0
    for account in accounts:
        try:
            token, _ = social.refreshed(account)
            found = social.conversations(account["platform"], token)
        except social.SocialError as exc:
            with core.db() as conn:
                conn.execute("UPDATE growth_state SET last_error=%s WHERE business_id=%s", (str(exc), business_id))
            continue
        with core.db() as conn:
            for item in found:
                if not item["author_id"] or item["author_id"] == account["external_id"]:
                    continue  # the business's own messages
                added += conn.execute(
                    """INSERT INTO comments(business_id,kind,account_id,thread_id,platform,external_id,author,author_id,
                       message,commented_at) VALUES (%s,'message',%s,%s,%s,%s,%s,%s,%s,COALESCE(%s::timestamptz,now()))
                       ON CONFLICT DO NOTHING""",
                    (business_id, account["id"], item["thread"], account["platform"], item["id"], item["author"][:120],
                     item["author_id"][:80], item["message"][:4000], item["created"])).rowcount
    return added


def warn_expiring(business_id):
    """Tell the owner a week before a platform connection runs out, once per connection."""
    with core.db() as conn:
        rows = conn.execute(
            """UPDATE accounts SET expiry_warned_at=now() WHERE business_id=%s AND status='connected'
               AND expires_at IS NOT NULL AND expires_at < now()+interval '7 days' AND refresh_token IS NULL
               AND (expiry_warned_at IS NULL OR expiry_warned_at < expires_at-interval '8 days')
               RETURNING label,platform,expires_at""", (business_id,)).fetchall()
        for row in rows:
            core.notify(conn, business_id, "account_expiring",
                        f"{row['label']} ({row['platform'].replace('_', ' ').title()}) disconnects on "
                        f"{row['expires_at']:%d %b}. Reconnect it in Social accounts to keep posting.")
    return bool(rows)


def report_due(business_id, timezone, last_month):
    """On the first days of a month, announce last month's report once."""
    now = core.utcnow().astimezone(ZoneInfo(timezone))
    previous = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    if now.day > 7 or last_month == previous:
        return False
    with core.db() as conn:
        conn.execute("UPDATE growth_state SET report_month=%s WHERE business_id=%s", (previous, business_id))
        published = conn.execute(
            """SELECT count(*) FROM posts WHERE business_id=%s AND status='published'
               AND to_char(published_at AT TIME ZONE %s,'YYYY-MM')=%s""", (business_id, timezone, previous)).fetchone()["count"]
        if published:
            month = datetime.strptime(previous, "%Y-%m").strftime("%B %Y")
            core.notify(conn, business_id, "report", f"Your {month} report is ready: {published} posts published. "
                                                     "Download it from Analytics.")
    return True


def clip(text, limit):
    """Shorten to the platform limit at a word break, never mid-word."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit + 1]
    cut = cut[:cut.rfind(" ")] if " " in cut else text[:limit]
    return cut.rstrip(" ,;:-–—")


def analyze_comments(business_id, cfg):
    with core.db() as conn:
        pending = conn.execute(
            """SELECT c.*,COALESCE(p.topic,'') AS topic FROM comments c LEFT JOIN posts p ON p.id=c.post_id
               WHERE c.business_id=%s AND c.status='new' ORDER BY c.id LIMIT 10""", (business_id,)).fetchall()
        if not pending:
            return False
        profile, ai_cfg, _ = brand(conn, business_id)
    batch = [{"index": i, "platform": c["platform"], "author": c["author"], "comment": c["message"][:1500],
              "on_post_about": c["topic"] if c["kind"] == "comment" else "a private direct message to the business"}
             for i, c in enumerate(pending)]
    results = {r.index: r for r in engine(ai_cfg).analyze_comments(profile, batch).results}
    with core.db() as conn:
        recent_auto = conn.execute(
            """SELECT count(*) FROM comments WHERE business_id=%s AND auto_replied
               AND (replied_at > now()-interval '1 hour' OR status IN ('approved','sending'))""",
            (business_id,)).fetchone()["count"]
        for index, comment in enumerate(pending):
            result = results.get(index)
            if result is None:
                conn.execute("UPDATE comments SET status='awaiting_approval',category='other',summary=%s WHERE id=%s",
                             ("Not classified. Review manually.", comment["id"]))
                continue
            status, auto = "awaiting_approval", False
            summary = result.summary
            # A reply that goes out with nobody checking it must pass every check, whatever the model thought.
            held = quality.reply_issues(profile, result.reply) if result.reply.strip() else []
            if result.category == "spam":
                status = "hidden"
            elif held:
                summary = f"{result.summary} Held for you: {held[0]['message']}".strip()
            # A warm thank-you needs no business facts, so praise doesn't have to be marked answerable.
            elif (cfg.auto_reply and result.category in cfg.auto_reply_categories
                  and (result.answerable or (result.category == "praise" and result.sentiment == "positive"))
                  and result.confidence >= cfg.min_confidence and result.reply.strip()
                  and result.sentiment != "negative" and recent_auto < cfg.max_auto_replies_per_hour):
                status, auto = "approved", True
                recent_auto += 1
            conn.execute(
                """UPDATE comments SET category=%s,sentiment=%s,confidence=%s,summary=%s,reply=%s,status=%s,auto_replied=%s
                   WHERE id=%s AND status='new'""",
                (result.category, result.sentiment, result.confidence, summary, result.reply.strip(),
                 status, auto, comment["id"]))
            if status != "awaiting_approval":
                continue
            # Every comment held for review alerts the owner, so questions never sit unseen.
            who, quote = comment["author"] or "someone", comment["message"][:120]
            noun = "Message" if comment["kind"] == "message" else "Comment"
            kind, text = {
                "registration": ("lead", f"Registration enquiry from {who}: “{quote}”"),
                "complaint": ("complaint", f"Complaint from {who} needs a reply: “{quote}”"),
                "pricing": ("question", f"Fee question from {who} needs a reply: “{quote}”"),
            }.get(result.category, ("comment", f"{noun} from {who} is waiting for a reply: “{quote}”"))
            core.notify(conn, business_id, kind, text)
    return True


def send_replies(business_id):
    with core.db() as conn:
        rows = conn.execute(
            """UPDATE comments SET status='sending' WHERE id IN (
                 SELECT id FROM comments WHERE business_id=%s AND status='approved' ORDER BY id LIMIT 5 FOR UPDATE SKIP LOCKED)
               RETURNING *""", (business_id,)).fetchall()
    for comment in rows:
        if comment["is_test"]:
            with core.db() as conn:
                conn.execute("""UPDATE comments SET status='replied',replied_at=now(),reply_external_id='sandbox',error=NULL
                                WHERE id=%s""", (comment["id"],))
            continue
        try:
            with core.db() as conn:
                if comment["kind"] == "message":
                    account = conn.execute("SELECT * FROM accounts WHERE id=%s AND business_id=%s AND status='connected'",
                                           (comment["account_id"], business_id)).fetchone()
                else:
                    account = conn.execute(
                        """SELECT a.* FROM posts p JOIN accounts a ON a.id=p.account_id AND a.business_id=p.business_id
                           WHERE p.id=%s AND a.status='connected'""", (comment["post_id"],)).fetchone()
            if not account:
                raise social.SocialError("Reconnect the account that received this.")
            token, _ = social.refreshed(account)
            if comment["kind"] == "message":
                if comment["commented_at"] < core.utcnow() - timedelta(hours=24):
                    raise social.SocialError("Meta only allows replies within 24 hours of the customer's message. "
                                             "Reply from the Instagram or Facebook app instead.")
                reply_id = social.send_message(comment["platform"], comment["author_id"], comment["reply"], token)
            else:
                reply_id = social.reply(comment["platform"], comment["external_id"], comment["reply"], token)
        except social.SocialError as exc:
            note = " It may have been posted: check the platform before sending again." if exc.uncertain else ""
            with core.db() as conn:
                conn.execute("UPDATE comments SET status='failed',error=%s WHERE id=%s", (str(exc) + note, comment["id"]))
            continue
        with core.db() as conn:
            conn.execute("""UPDATE comments SET status='replied',replied_at=now(),reply_external_id=%s,error=NULL
                            WHERE id=%s""", (reply_id, comment["id"]))
            core.audit(conn, business_id, "comment.replied", comment_id=comment["id"], auto=comment["auto_replied"])
    return bool(rows)


# ---------- importing past posts ----------

IMPORT_BATCH = 10


def split_hashtags(caption):
    """Move a trailing block of hashtags out of the caption, as drafts keep them; inline tags stay in the text."""
    lines = (caption or "").rstrip().split("\n")
    while lines and lines[-1].strip() and all(word.startswith("#") for word in lines[-1].split()):
        lines.pop()
    tags = list(dict.fromkeys("#" + tag for tag in re.findall(r"#(\w{1,48})", caption or "")))[:30]
    return "\n".join(lines).rstrip(), tags


def import_due(business_id):
    """Run any past-post import an owner or admin asked for."""
    with core.db() as conn:
        accounts = conn.execute(
            """SELECT * FROM accounts WHERE business_id=%s AND status='connected' AND import_requested_at IS NOT NULL
               AND (imported_at IS NULL OR imported_at < import_requested_at) ORDER BY id""", (business_id,)).fetchall()
    for account in accounts:
        import_history(business_id, account)
    return bool(accounts)


def finish_import(business_id, account, result):
    with core.db() as conn:
        conn.execute("UPDATE accounts SET imported_at=now(),import_result=%s WHERE id=%s",
                     (Jsonb(result), account["id"]))
        if result.get("error"):
            message = f"Couldn't import past posts from {account['label']}: {result['error']}"
        else:
            message = (f"Imported {result['imported']} past post{'s' if result['imported'] != 1 else ''} from "
                       f"{account['label']}" + (f" ({result['videos']} videos or Reels skipped)" if result["videos"] else "")
                       + ". Learning now starts from your real results.")
        core.notify(conn, business_id, "import", message)
        core.audit(conn, business_id, "posts.imported", None, account_id=account["id"], **result)


def import_history(business_id, account):
    """Copy an account's recent posts and their counts into the workspace as published posts.

    Imports are idempotent: posts already in the workspace (published here or imported before) are skipped,
    so an import interrupted by the AI being unavailable simply continues on the next run."""
    with core.db() as conn:
        profile, ai_cfg, _ = brand(conn, business_id)
    result = {"imported": 0, "existing": 0, "videos": 0, "error": ""}
    since = core.utcnow() - timedelta(days=30 * account["import_months"])
    try:
        token, _ = social.refreshed(account)
        items = social.history(account["platform"], account, token, since)
    except social.SocialError as exc:
        if exc.expired:
            with core.db() as conn:
                conn.execute("UPDATE accounts SET status='expired' WHERE id=%s AND status='connected'", (account["id"],))
        finish_import(business_id, account, result | {"error": str(exc)})
        return
    with core.db() as conn:
        known = {row["external_id"] for row in conn.execute(
            "SELECT external_id FROM posts WHERE business_id=%s AND platform=%s AND external_id = ANY(%s)",
            (business_id, account["platform"], [item["id"] for item in items])).fetchall()}
    fresh = [item for item in items if item["id"] not in known]
    result["existing"] = len(items) - len(fresh)
    result["videos"] = sum(item["kind"] == "video" for item in fresh)
    fresh = [item for item in fresh if item["kind"] != "video"]
    writer = engine(ai_cfg)
    for start in range(0, len(fresh), IMPORT_BATCH):
        batch = fresh[start:start + IMPORT_BATCH]
        texts = [{"index": n, "caption": clip(item["caption"], 600), "format": item["kind"]}
                 for n, item in enumerate(batch) if item["caption"].strip()]
        labels = {label.index: label for label in writer.classify_posts(profile, texts).results} if texts else {}
        for n, item in enumerate(batch):
            caption, hashtags = split_hashtags(item["caption"])
            label = labels.get(n)
            category = label.category if label else ("Showcase" if not caption else "Informational")
            topic = label.topic if label else (clip(caption.split("\n")[0], 60) or "Photo post")
            values = item["values"]
            if account["platform"] == "linkedin":
                try:
                    values = social.insights("linkedin", item["id"], account, token)
                except social.SocialError:
                    values = {}
            image = None
            if item["image"]:
                try:
                    data = social.fetch_image(item["image"])
                    image = media.decode_image(data) if data else None
                except ValueError:
                    image = None
            with core.db() as conn:
                if conn.execute("SELECT 1 FROM posts WHERE business_id=%s AND platform=%s AND external_id=%s",
                                (business_id, account["platform"], item["id"])).fetchone():
                    continue
                media_ids = [media.write_media(conn, business_id, "creative", image, {"role": "imported"})["id"]] if image else []
                post = conn.execute(
                    """INSERT INTO posts(business_id,platform,topic,category,caption,hashtags,creative,media_ids,account_id,
                                         status,external_id,published_at,origin)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'published',%s,to_timestamp(%s),'imported') RETURNING id""",
                    (business_id, account["platform"], topic, category, caption, hashtags,
                     Jsonb({"imported": True, "format": item["kind"], "link": item["link"]}), media_ids,
                     account["id"], item["id"], item["time"])).fetchone()
                if values:
                    conn.execute("INSERT INTO metrics(business_id,post_id,values) VALUES (%s,%s,%s)",
                                 (business_id, post["id"], Jsonb(values)))
            result["imported"] += 1
    finish_import(business_id, account, result)


# ---------- metrics and learning ----------

def sync_metrics(business_id):
    with core.db() as conn:
        rows = conn.execute(
            """SELECT p.id AS post_id,p.platform AS post_platform,p.external_id AS post_external,a.*
               FROM posts p JOIN accounts a ON a.id=p.account_id AND a.business_id=p.business_id
               WHERE p.business_id=%s AND p.status='published' AND p.external_id IS NOT NULL AND a.status='connected'
                 AND p.published_at > now() - interval '45 days'""", (business_id,)).fetchall()
    for row in rows:
        try:
            token, _ = social.refreshed(row)
            values = social.insights(row["post_platform"], row["post_external"], row, token)
        except (social.SocialError, KeyError, TypeError, ValueError):
            continue
        with core.db() as conn:
            conn.execute("""INSERT INTO metrics(business_id,post_id,values) VALUES (%s,%s,%s)
                            ON CONFLICT(post_id) DO UPDATE SET values=excluded.values,collected_at=now()""",
                         (business_id, row["post_id"], Jsonb(values)))


# ---------- account analytics from Meta ----------

AGE_ORDER = ["13-17", "18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
GENDER_NAMES = {"F": "women", "M": "men", "U": "unspecified"}
DEFAULT_HOURS = (11, 13, 15, 17, 19)
POSTING_WINDOW = range(8, 22)  # local hours a post may be scheduled in


def sync_account_stats(business_id, timezone):
    """Save today's snapshot of every connected Facebook Page and Instagram account. Meta keeps account
    data for about 90 days; these rows keep the history for monthly and yearly comparisons."""
    with core.db() as conn:
        accounts = conn.execute(
            """SELECT * FROM accounts WHERE business_id=%s AND status='connected' AND platform IN ('facebook','instagram')""",
            (business_id,)).fetchall()
    day = core.utcnow().astimezone(ZoneInfo(timezone)).date()
    saved = 0
    for account in accounts:
        try:
            token, _ = social.refreshed(account)
            found = social.account_stats(account, token)
        except (social.SocialError, KeyError, TypeError, ValueError) as exc:
            log.info("Account analytics for %s skipped: %s", account["id"], exc)
            continue
        with core.db() as conn:
            conn.execute(
                """INSERT INTO account_stats(business_id,account_id,day,stats,audience,online) VALUES (%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(account_id,day) DO UPDATE SET stats=excluded.stats,
                     audience=CASE WHEN excluded.audience='{}' THEN account_stats.audience ELSE excluded.audience END,
                     online=CASE WHEN excluded.online='{}' THEN account_stats.online ELSE excluded.online END,
                     collected_at=now()""",
                (business_id, account["id"], day, Jsonb(found["stats"]), Jsonb(found["audience"]), Jsonb(found["online"])))
        saved += 1
    return saved


def audience(conn, business_id):
    """The latest follower demographics, summed over the client's Instagram accounts (Meta gives them only
    for accounts with 100+ followers). Empty when Meta hasn't reported any."""
    rows = conn.execute(
        """SELECT DISTINCT ON (s.account_id) s.audience FROM account_stats s
           WHERE s.business_id=%s AND s.audience<>'{}' AND s.day > current_date - 45
           ORDER BY s.account_id,s.day DESC""", (business_id,)).fetchall()
    merged = {}
    for row in rows:
        for dimension, values in row["audience"].items():
            target = merged.setdefault(dimension, {})
            for key, count in values.items():
                target[key] = target.get(key, 0) + count
    return merged


def shares(values, limit=None):
    """[(label, percent)] largest first."""
    total = sum(values.values())
    if not total:
        return []
    ranked = sorted(values.items(), key=lambda pair: -pair[1])[:limit]
    return [(label, round(count * 100 / total)) for label, count in ranked]


def audience_text(found):
    """One plain sentence for the AI writer, e.g. "58% women; ages 25-34 (41%), 35-44 (22%); top cities: Chennai"."""
    parts = []
    gender = [(GENDER_NAMES.get(label, label), pct) for label, pct in shares(found.get("gender", {})) if label != "U"]
    if gender:
        parts.append(f"{gender[0][1]}% {gender[0][0]}")
    ages = shares(found.get("age", {}), 2)
    if ages:
        parts.append("ages " + ", ".join(f"{label} ({pct}%)" for label, pct in ages))
    cities = shares(found.get("city", {}), 3)
    if cities:
        parts.append("top cities: " + ", ".join(label.split(",")[0] for label, _ in cities))
    return "Followers: " + "; ".join(parts) + "." if parts else ""


def with_audience(conn, business_id, profile):
    """The business profile plus who actually follows the account, when Meta reports it."""
    text = audience_text(audience(conn, business_id))
    return profile | {"audience_from_meta": text} if text else profile


def targeting_hint(found):
    """Default ad targeting from the followers: the narrowest age range holding about 70% of them and the
    countries with at least 10%. None when Meta hasn't reported an audience."""
    ages = {label: count for label, count in found.get("age", {}).items() if label in AGE_ORDER and label != "13-17"}
    total = sum(ages.values())
    if not total:
        return None
    ordered = [label for label in AGE_ORDER if label in ages]
    best = (0, len(ordered) - 1)
    for start in range(len(ordered)):
        held = 0
        for end in range(start, len(ordered)):
            held += ages[ordered[end]]
            if held >= total * .7:
                if end - start < best[1] - best[0]:
                    best = (start, end)
                break
    low, high = ordered[best[0]], ordered[best[1]]
    countries = [label for label, pct in shares(found.get("country", {})) if pct >= 10]
    return {"age_min": max(18, int(low.split("-")[0].rstrip("+"))),
            "age_max": 65 if high.endswith("+") else min(65, int(high.split("-")[1])),
            "countries": countries or ["IN"],
            "summary": audience_text(found)}


def best_hours(conn, business_id, timezone):
    """Hours (local, best first) to schedule posts at, and where they came from:
    'followers' (when Meta says the followers are online), 'past_posts' (hours of the client's best posts)
    or 'default'."""
    zone = ZoneInfo(timezone)
    row = conn.execute(
        """SELECT online FROM account_stats WHERE business_id=%s AND online<>'{}' AND day > current_date - 30
           ORDER BY day DESC LIMIT 1""", (business_id,)).fetchone()
    if row:
        today = core.utcnow().date()
        local = {}
        for hour, count in row["online"].items():
            moment = datetime(today.year, today.month, today.day, int(hour), tzinfo=ZoneInfo("UTC")).astimezone(zone)
            local[moment.hour] = local.get(moment.hour, 0) + count
        ranked = [hour for hour, _ in sorted(local.items(), key=lambda pair: (-pair[1], pair[0])) if hour in POSTING_WINDOW]
        if ranked:
            return ranked[:3], "followers"
    ranked = performance(conn, business_id, mature_only=True)
    if len(ranked) >= 8:
        by_hour = {}
        for item in ranked:
            if item["published_at"]:
                by_hour.setdefault(item["published_at"].astimezone(zone).hour, []).append(item["score"])
        good = sorted(((median(scores), hour) for hour, scores in by_hour.items()
                       if len(scores) >= 2 and median(scores) >= 1 and hour in POSTING_WINDOW), reverse=True)
        if good:
            return [hour for _, hour in good[:3]], "past_posts"
    return list(DEFAULT_HOURS[:3]), "default"


def performance(conn, business_id, mature_only=False):
    """Published posts with metrics, scored as engagement relative to that platform's typical post.

    mature_only keeps posts old enough for their engagement to have settled, as learning needs."""
    rows = conn.execute(
        """SELECT p.id,p.platform,p.topic,p.category,p.caption,p.hashtags,p.creative,p.published_at,m.values,
                  COALESCE(c.positive,0) AS positive,COALESCE(c.negative,0) AS negative
           FROM posts p JOIN metrics m ON m.post_id=p.id
           LEFT JOIN (SELECT post_id,count(*) FILTER (WHERE sentiment='positive') AS positive,
                             count(*) FILTER (WHERE sentiment='negative') AS negative
                      FROM comments WHERE business_id=%s AND category IS DISTINCT FROM 'spam' GROUP BY post_id) c
             ON c.post_id=p.id
           WHERE p.business_id=%s AND p.status='published' AND p.deleted_at IS NULL
             AND (NOT %s OR p.published_at <= now() - make_interval(days=>%s))""",
        (business_id, business_id, mature_only, MATURE_DAYS)).fetchall()
    scored = []
    for row in rows:
        values = row["values"] or {}
        number = lambda key: int(values.get(key, 0) or 0)
        likes = int(values.get("likes", values.get("reactions", 0)) or 0)
        # Saves, shares and follows say more about a post than a like does, so they weigh more.
        engagement = (likes + 2 * number("comments") + 3 * number("shares") + 3 * number("saves") + 5 * number("follows")
                      + number("profile_visits") + 2 * row["positive"] - 3 * row["negative"])
        reach = number("reach") or number("impressions")
        scored.append(row | {"likes": likes, "comments": number("comments"), "shares": number("shares"),
                             "saves": number("saves"), "follows": number("follows"), "reach": reach,
                             "engagement": engagement})
    overall = median([item["engagement"] for item in scored]) if scored else 0
    for platform in {item["platform"] for item in scored}:
        group = [item for item in scored if item["platform"] == platform]
        base = median([item["engagement"] for item in group]) if len(group) >= 2 else overall
        reached = [item["reach"] for item in group if item["reach"]]
        base_reach = median(reached) if len(reached) >= 2 else 0
        for item in group:
            ratio = item["engagement"] / max(base, 1)
            # Where Meta reports reach, a post is judged half on interactions and half on how many people it reached.
            if base_reach and item["reach"]:
                ratio = (ratio + item["reach"] / base_reach) / 2
            item["score"] = round(ratio, 2)
    return sorted(scored, key=lambda item: (item["score"], item["engagement"]), reverse=True)


def examples(conn, business_id, limit=6):
    """The best performing published posts (the app's or imported), as voice samples for new drafts.
    Only once there are enough scored posts for "best" to mean something, and only posts above typical."""
    ranked = performance(conn, business_id, mature_only=True)
    if len(ranked) < MIN_LEARNING_POSTS:
        return []
    return [{"platform": item["platform"], "category": item["category"], "caption": item["caption"],
             "headline": (item["creative"] or {}).get("headline", "")}
            for item in ranked[:limit] if item["score"] >= 1 and item["caption"].strip()]


def learning_brief(conn, item, zone):
    quotes = conn.execute(
        """SELECT message FROM comments WHERE post_id=%s AND sentiment='positive' AND category<>'spam'
           ORDER BY id DESC LIMIT 3""", (item["id"],)).fetchall()
    local = item["published_at"].astimezone(zone) if item["published_at"] else None
    return {"topic": item["topic"], "category": item["category"], "platform": item["platform"],
            "caption": item["caption"][:400], "headline": item["creative"].get("headline", ""),
            "visual_direction": item["creative"].get("direction", ""), "hashtags": item["hashtags"][:8],
            "published": local.strftime("%A %H:00") if local else "", "likes": item["likes"],
            "comments": item["comments"], "shares": item["shares"], "saves": item["saves"], "follows": item["follows"],
            "reach": item["reach"], "positive_comments": item["positive"], "negative_comments": item["negative"],
            "score": item["score"], "sample_positive_comments": [q["message"][:200] for q in quotes]}


def type_stats(ranked):
    """Posts and average score per post type; types with too few posts are marked as not yet judged."""
    groups = {}
    for item in ranked:
        groups.setdefault(item["category"], []).append(item["score"])
    return [{"category": category, "posts": len(scores), "average_score": round(sum(scores) / len(scores), 2),
             "enough_evidence": len(scores) >= MIN_TYPE_POSTS} for category, scores in sorted(groups.items())]


def owner_feedback(conn, business_id, limit=15):
    """What the owner said when rejecting drafts or asking for changes, newest first."""
    rows = conn.execute(
        """SELECT * FROM (
             SELECT p.topic,p.category,a.reason AS said,'rejected' AS action,a.created_at FROM approvals a
             JOIN posts p ON p.id=a.post_id WHERE a.business_id=%s AND a.decision='reject' AND a.reason<>''
             UNION ALL
             SELECT p.topic,p.category,j.instructions,'asked to change',j.created_at FROM generation_jobs j
             JOIN posts p ON p.id=j.post_id WHERE j.business_id=%s AND j.instructions<>''
           ) f ORDER BY created_at DESC LIMIT %s""", (business_id, business_id, limit)).fetchall()
    return [{"topic": row["topic"], "type": row["category"], "action": row["action"], "said": row["said"]} for row in rows]


def mature_count(conn, business_id):
    return len(performance(conn, business_id, mature_only=True))


def learn(business_id, actor=None):
    """Analyse performance and replace the active guidance. Returns the new version or None if data is thin."""
    with core.db() as conn:
        ranked = performance(conn, business_id, mature_only=True)
        if len(ranked) < MIN_LEARNING_POSTS:
            return None
        profile, ai_cfg, timezone = brand(conn, business_id)
        zone = ZoneInfo(timezone)
        size = min(5, len(ranked) // 2)
        top = [learning_brief(conn, item, zone) for item in ranked[:size]]
        bottom = [learning_brief(conn, item, zone) for item in ranked[-size:]]
        current = active_guidance(conn, business_id)
        feedback = owner_feedback(conn, business_id)
    types = type_stats(ranked)
    result = engine(ai_cfg).learn(profile, top, bottom, current, types, feedback)
    best = ranked[0]
    reached = f"{best['reach']:,} reached, " if best["reach"] else ""
    keys = ("id", "topic", "platform", "score", "likes", "reach", "saves", "shares", "positive")
    evidence = {"top": [{key: item[key] for key in keys} for item in ranked[:size]],
                "bottom": [{key: item[key] for key in keys} for item in ranked[-size:]],
                "types": types, "feedback": feedback}
    with core.db() as conn:
        version = activate(conn, business_id, result.guidance, "learning", actor, result.summary,
                           [insight.model_dump() for insight in result.insights], evidence)
        core.notify(conn, business_id, "learning",
                    f"Top post: “{best['topic']}” ({reached}{best['likes']} likes, {best['positive']} positive comments). "
                    f"Content guidance updated: {result.summary}")
        core.audit(conn, business_id, "learning.updated", actor, version=version["id"])
        conn.execute("UPDATE growth_state SET learned_posts=%s,learned_at=now() WHERE business_id=%s",
                     (len(ranked), business_id))
    return version


def activate(conn, business_id, guidance, source, actor, summary="", insights=None, evidence=None):
    conn.execute("UPDATE prompt_versions SET active=false WHERE business_id=%s AND active", (business_id,))
    return conn.execute(
        """INSERT INTO prompt_versions(business_id,guidance,summary,insights,evidence,source,active,created_by)
           VALUES (%s,%s,%s,%s,%s,%s,true,%s) RETURNING *""",
        (business_id, guidance, summary, Jsonb(insights or []), Jsonb(evidence or {}), source, actor)).fetchone()


# ---------- paid promotion ----------

def campaign_hash(campaign):
    keys = ("id", "revision", "post_id", "ad_account_id", "objective", "daily_budget", "total_budget",
            "start_at", "end_at", "audience", "copy")
    return core.digest(json.dumps({key: campaign[key] for key in keys}, sort_keys=True, default=str))


def month_bounds(timezone, moment=None):
    """Start and end of the calendar month containing moment (default now) in the client's timezone."""
    zone = ZoneInfo(timezone)
    now = (moment or core.utcnow()).astimezone(zone)
    start = datetime(now.year, now.month, 1, tzinfo=zone)
    end = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=zone)
    return start, end


def auto_window(start, timezone):
    """An ad in the auto budget runs from start to the end of that month (or all of next month when
    less than a day of this one is left)."""
    _, end = month_bounds(timezone, start)
    if end - start < timedelta(days=1):
        start = end
        _, end = month_bounds(timezone, start)
    return start, end


def committed(conn, business_id, timezone, exclude=None, moment=None):
    """Budget already committed to campaigns starting this month: each fixed campaign can spend at most its
    total; ads in the auto budget count what they have spent (the auto budget gets whatever is left)."""
    start, end = month_bounds(timezone, moment)
    return conn.execute(
        """SELECT COALESCE(sum(CASE WHEN auto OR status='completed' THEN spend ELSE total_budget END),0) AS total
           FROM ad_campaigns WHERE business_id=%s AND status = ANY(%s) AND start_at>=%s AND start_at<%s
             AND id IS DISTINCT FROM %s""", (business_id, list(LIVE), start, end, exclude)).fetchone()["total"]


def check_caps(conn, campaign, cfg, timezone):
    if cfg.ads_monthly_cap <= 0:
        raise ValueError("Set a monthly ad budget cap on the Ads page before approving paid promotion.")
    if campaign.get("auto"):
        left = Decimal(str(cfg.ads_monthly_cap)) - committed(conn, campaign["business_id"], timezone, campaign["id"])
        if left <= 0:
            raise ValueError("Nothing is left of this month's ad budget cap.")
        return
    if cfg.ads_max_daily_budget and Decimal(campaign["daily_budget"]) > Decimal(str(cfg.ads_max_daily_budget)):
        raise ValueError(f"The daily budget is above your limit of {cfg.ads_max_daily_budget:g}.")
    start, end = month_bounds(timezone)
    if campaign["start_at"] >= end:
        return
    used = committed(conn, campaign["business_id"], timezone, campaign["id"])
    if used + Decimal(campaign["total_budget"]) > Decimal(str(cfg.ads_monthly_cap)):
        left = max(Decimal(str(cfg.ads_monthly_cap)) - used, Decimal(0))
        raise ValueError(f"This campaign's total budget would exceed the monthly cap. {left:.2f} is left this month.")


def ad_brief(post):
    return {"topic": post["topic"], "caption": post["caption"][:1200], "hashtags": post["hashtags"],
            "headline": post["creative"].get("headline", ""), "call_to_action": post["creative"].get("call_to_action", "")}


def write_ad_copy(business_id):
    with core.db() as conn:
        campaign = conn.execute(
            "SELECT * FROM ad_campaigns WHERE business_id=%s AND status='generating' ORDER BY id LIMIT 1",
            (business_id,)).fetchone()
        if not campaign:
            return False
        post = conn.execute("SELECT * FROM posts WHERE id=%s", (campaign["post_id"],)).fetchone()
        profile, ai_cfg, _ = brand(conn, business_id)
        profile = with_audience(conn, business_id, profile)
    copy = dict(campaign["copy"])
    audience = dict(campaign["audience"])
    error = None
    try:
        written = engine(ai_cfg).ad_copy(profile, ad_brief(post), campaign["provider"], copy.get("link", ""))
        copy["headlines"] = list(dict.fromkeys(h.strip() for h in written.headlines if 0 < len(h.strip()) <= 30))[:15]
        # Smaller models often reuse the long poster headline; prefer one of their own short headlines over a cut one.
        headline = written.headline.strip()
        if len(headline) > 40 and copy["headlines"]:
            headline = copy["headlines"][0]
        copy.update(primary_text=written.primary_text, headline=clip(headline, 40), description=clip(written.description, 30))
        copy["descriptions"] = list(dict.fromkeys(d.strip() for d in written.descriptions if 0 < len(d.strip()) <= 90))[:4]
        if not audience.get("keywords"):
            audience["keywords"] = list(dict.fromkeys(k.strip().lower() for k in written.keywords if k.strip()))[:15]
    except GenerationError as exc:
        error = f"The ad copy could not be written automatically ({exc}). Fill it in before approving."
    with core.db() as conn:
        conn.execute("""UPDATE ad_campaigns SET copy=%s,audience=%s,status='awaiting_approval',error=%s
                        WHERE id=%s AND status='generating'""", (Jsonb(copy), Jsonb(audience), error, campaign["id"]))
        core.notify(conn, business_id, "ad_ready", f"Ad draft for “{post['topic']}” is ready for approval.")
    return True


def launch_ads(business_id):
    with core.db() as conn:
        conn.execute("SELECT 1 FROM businesses WHERE id=%s FOR UPDATE", (business_id,))
        campaign = conn.execute(
            "SELECT * FROM ad_campaigns WHERE business_id=%s AND status='approved' ORDER BY id LIMIT 1 FOR UPDATE",
            (business_id,)).fetchone()
        if not campaign:
            return False
        state = conn.execute("""SELECT g.settings,b.timezone FROM growth_state g JOIN businesses b ON b.id=g.business_id
                                WHERE g.business_id=%s""", (business_id,)).fetchone()
        post = conn.execute("SELECT * FROM posts WHERE id=%s", (campaign["post_id"],)).fetchone()
        try:
            if campaign["approved_hash"] != campaign_hash(campaign):
                raise ValueError("The campaign changed after approval. Approve it again.")
            if campaign["end_at"] <= core.utcnow():
                raise ValueError("The campaign end date has passed.")
            ads.validate(campaign, post)
            check_caps(conn, campaign, growth_settings(state["settings"]), state["timezone"])
            image = media.media_file(conn, business_id, post["media_ids"][0]) if post["media_ids"] else None
        except HTTPException as exc:
            conn.execute("UPDATE ad_campaigns SET status='awaiting_approval',error=%s WHERE id=%s",
                         (f"The post image is unavailable: {exc.detail}", campaign["id"]))
            return True
        except ValueError as exc:
            conn.execute("UPDATE ad_campaigns SET status='awaiting_approval',error=%s WHERE id=%s", (str(exc), campaign["id"]))
            return True
        conn.execute("UPDATE ad_campaigns SET status='launching',error=NULL WHERE id=%s", (campaign["id"],))
        account = conn.execute("SELECT * FROM ad_accounts WHERE id=%s", (campaign["ad_account_id"],)).fetchone()
    pages = account["details"].get("pages") or []
    page_id = campaign["copy"].get("page_id") or (pages[0]["id"] if pages else None)
    pool_id = None
    try:
        if account["status"] != "connected":
            raise ads.LaunchError("Reconnect the ad account before launching.")
        if campaign["auto"]:
            pool_id, external = launch_into_pool(campaign, account, post, image, page_id,
                                                 growth_settings(state["settings"]), state["timezone"])
        else:
            external = ads.launch(dict(campaign, timezone=state["timezone"]), account, post, image, page_id)
    except ads.SocialError as exc:
        created = getattr(exc, "created", {})
        note = " Parts created before the failure were left paused in the ad account." if created else ""
        if exc.uncertain:
            note += " The platform did not confirm the final step: check the ad account before relaunching."
        with core.db() as conn:
            conn.execute("UPDATE ad_campaigns SET status='failed',error=%s,external=%s,uncertain=%s WHERE id=%s",
                         (str(exc) + note, Jsonb(created), exc.uncertain, campaign["id"]))
            if exc.expired:
                conn.execute("UPDATE ad_accounts SET status='expired' WHERE id=%s", (account["id"],))
            core.notify(conn, business_id, "ad_failed", f"Ad for “{post['topic']}” did not launch: {exc}")
        return True
    with core.db() as conn:
        conn.execute("""UPDATE ad_campaigns SET status='active',external=%s,pool_id=%s,launched_at=now(),synced_at=now()
                        WHERE id=%s""", (Jsonb(external), pool_id, campaign["id"]))
        if not campaign["auto"]:
            # A fixed budget takes part of the cap: the auto budget shrinks on the next rebalance.
            conn.execute("UPDATE ad_pools SET rebalanced_at=NULL WHERE business_id=%s AND status='active'", (business_id,))
        core.audit(conn, business_id, "ad.launched", campaign_id=campaign["id"], provider=campaign["provider"])
        core.notify(conn, business_id, "ad_live",
                    f"Ad for “{post['topic']}” is live{' in the sandbox' if account['sandbox'] else ''}.")
    return True


def sync_ads(business_id, cfg, timezone):
    with core.db() as conn:
        rows = conn.execute(
            """SELECT c.*,a.provider AS account_provider,a.sandbox,a.external_id AS account_external,a.token,
                      a.refresh_token,a.expires_at,a.status AS account_status,a.details
               FROM ad_campaigns c JOIN ad_accounts a ON a.id=c.ad_account_id
               WHERE c.business_id=%s AND c.status='active'""", (business_id,)).fetchall()
    # Sandbox ads sharing a budget are simulated together, so stronger ads take a larger share.
    simulated = {}
    for pool_id in {row["pool_id"] for row in rows if row["auto"] and row["sandbox"] and row["pool_id"]}:
        with core.db() as conn:
            pool = conn.execute("SELECT * FROM ad_pools WHERE id=%s", (pool_id,)).fetchone()
            members = conn.execute("SELECT * FROM ad_campaigns WHERE pool_id=%s", (pool_id,)).fetchall()
        simulated |= ads.simulate_pool(pool, members)
    for row in rows:
        account = {"id": row["ad_account_id"], "provider": row["account_provider"], "sandbox": row["sandbox"],
                   "external_id": row["account_external"], "token": row["token"], "refresh_token": row["refresh_token"],
                   "expires_at": row["expires_at"], "details": row["details"]}
        try:
            spend, metrics = simulated[row["id"]] if row["id"] in simulated else ads.report(row, account)
        except ads.SocialError as exc:
            with core.db() as conn:
                conn.execute("UPDATE ad_campaigns SET error=%s WHERE id=%s", (f"Reporting failed: {exc}", row["id"]))
            continue
        status, reason = "active", None
        # Ads in the auto budget have no budget of their own; the shared campaign's budget stops them.
        if not row["auto"] and spend >= Decimal(row["total_budget"]) * Decimal("0.995"):
            status, reason = "completed", "Total budget reached."
        elif core.utcnow() >= row["end_at"]:
            status, reason = "completed", "Campaign end date reached."
        if status != "active":
            try:
                ads.set_active(row, account, False)
            except ads.SocialError as exc:
                reason = f"{reason} Pausing on the platform failed ({exc}); it stops at its end date."
        with core.db() as conn:
            conn.execute("""UPDATE ad_campaigns SET spend=%s,metrics=%s,synced_at=now(),status=%s,
                            error=CASE WHEN %s::text IS NULL THEN NULL ELSE %s END WHERE id=%s""",
                         (spend, Jsonb(metrics), status, reason, reason, row["id"]))
            if status == "completed":
                core.notify(conn, business_id, "ad_done", f"Ad campaign #{row['id']} finished. {reason}")
    with core.db() as conn:
        for pool_id in {row["pool_id"] for row in rows if row["pool_id"]}:
            conn.execute("""UPDATE ad_pools SET synced_at=now(),
                            spend=(SELECT COALESCE(sum(spend),0) FROM ad_campaigns WHERE pool_id=%s) WHERE id=%s""",
                         (pool_id, pool_id))
    if cfg.ads_monthly_cap > 0:
        start, end = month_bounds(timezone)
        with core.db() as conn:
            spent = conn.execute("""SELECT COALESCE(sum(spend),0) AS total FROM ad_campaigns
                                    WHERE business_id=%s AND start_at>=%s AND start_at<%s""",
                                 (business_id, start, end)).fetchone()["total"]
        if spent >= Decimal(str(cfg.ads_monthly_cap)):
            pause_all(business_id, "Monthly ad budget cap reached.")


def pause_all(business_id, reason):
    with core.db() as conn:
        pools = conn.execute("SELECT * FROM ad_pools WHERE business_id=%s AND status='active'", (business_id,)).fetchall()
    # The shared campaign is paused first: that stops every ad in the auto budget at once.
    for pool in pools:
        with core.db() as conn:
            account = conn.execute("SELECT * FROM ad_accounts WHERE id=%s", (pool["ad_account_id"],)).fetchone()
        try:
            ads.pool_set_active(pool, account, False)
        except ads.SocialError as exc:
            with core.db() as conn:
                conn.execute("UPDATE ad_pools SET error=%s WHERE id=%s",
                             (f"{reason} Pausing failed: {exc}. Pause it in the ad account.", pool["id"]))
            continue
        with core.db() as conn:
            conn.execute("UPDATE ad_pools SET status='paused',error=%s WHERE id=%s", (reason, pool["id"]))
    with core.db() as conn:
        rows = conn.execute(
            """SELECT c.*,a.provider AS account_provider,a.sandbox,a.external_id AS account_external,a.token,
                      a.refresh_token,a.expires_at FROM ad_campaigns c JOIN ad_accounts a ON a.id=c.ad_account_id
               WHERE c.business_id=%s AND c.status='active'""", (business_id,)).fetchall()
    for row in rows:
        account = {"id": row["ad_account_id"], "provider": row["account_provider"], "sandbox": row["sandbox"],
                   "external_id": row["account_external"], "token": row["token"], "refresh_token": row["refresh_token"],
                   "expires_at": row["expires_at"]}
        try:
            ads.set_active(row, account, False)
            paused, note = True, reason
        except ads.SocialError as exc:
            paused, note = False, f"{reason} Pausing failed: {exc}. Pause it in the ad account."
        with core.db() as conn:
            conn.execute("UPDATE ad_campaigns SET status=%s,error=%s WHERE id=%s",
                         ("paused" if paused else "active", note, row["id"]))
    if rows:
        with core.db() as conn:
            core.notify(conn, business_id, "ad_paused", f"{len(rows)} ad campaign(s) paused. {reason}")


# ---------- auto budget ----------
# Meta ads in the auto budget share one campaign per client and month. Its lifetime budget is the rest of
# the month's allowance, so Meta can never spend past the cap; Meta spreads it over the remaining days and
# moves it between the ads by reach. The rules below are plain arithmetic, never the language model.

def pool_allowance(conn, pool, cfg, timezone, now=None):
    """Lifetime budget for a shared campaign: what it has spent plus what is left of the monthly cap after
    fixed-budget ads, and never faster than the largest daily budget allows."""
    now = now or core.utcnow()
    start, end = month_bounds(timezone, datetime(pool["month"].year, pool["month"].month, 2, tzinfo=ZoneInfo(timezone)))
    moment = max(now, start)
    left = max(Decimal(str(cfg.ads_monthly_cap)) - committed(conn, pool["business_id"], timezone, moment=moment), Decimal(0))
    if cfg.ads_max_daily_budget:
        days = Decimal(max((end - moment) / timedelta(days=1), 0))
        left = min(left, Decimal(str(cfg.ads_max_daily_budget)) * days)
    return (Decimal(pool["spend"]) + left).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def launch_into_pool(campaign, account, post, image, page_id, cfg, timezone):
    """Add an approved auto-budget ad to its month's shared campaign, creating the campaign if needed.
    Returns (pool id, external ids)."""
    zone = ZoneInfo(timezone)
    month = campaign["start_at"].astimezone(zone).date().replace(day=1)
    with core.db() as conn:
        conn.execute("""INSERT INTO ad_pools(business_id,ad_account_id,month,currency) VALUES (%s,%s,%s,%s)
                        ON CONFLICT (business_id,ad_account_id,month) DO NOTHING""",
                     (campaign["business_id"], account["id"], month, account["currency"]))
        pool = conn.execute("SELECT * FROM ad_pools WHERE business_id=%s AND ad_account_id=%s AND month=%s",
                            (campaign["business_id"], account["id"], month)).fetchone()
        budget = pool_allowance(conn, pool, cfg, timezone)
    if not pool["external"].get("campaign_id"):
        created = ads.pool_create(pool, account, budget, campaign["end_at"])
        with core.db() as conn:
            # Saved before anything else, so a retry adds to this campaign instead of creating another.
            pool = conn.execute("UPDATE ad_pools SET external=%s,budget=%s WHERE id=%s RETURNING *",
                                (Jsonb(created), budget, pool["id"])).fetchone()
            log_change(conn, campaign["business_id"], "budget", f"Auto budget for {month:%B} started: up to "
                       f"{budget:.2f} {pool['currency']}, shared by your boosted posts by reach.", pool["id"], new=budget)
    external = ads.pool_add(pool, campaign, account, post, image, page_id)
    if pool["status"] != "active":
        try:
            ads.pool_set_active(pool, account, True)
        except ads.SocialError as exc:
            raise ads.LaunchError(f"The ad was added but the shared campaign did not start: {exc}", external,
                                  uncertain=exc.uncertain) from exc
    with core.db() as conn:
        conn.execute("UPDATE ad_pools SET status='active',error=NULL,rebalanced_at=NULL WHERE id=%s", (pool["id"],))
    return pool["id"], external | {"pool_campaign_id": pool["external"]["campaign_id"]}


def reach_rate(row):
    """People reached per unit of money spent (impressions where a platform has no reach figure)."""
    spend = Decimal(row["spend"] or 0)
    reached = (row["metrics"] or {}).get("reach") or (row["metrics"] or {}).get("impressions") or 0
    return float(Decimal(reached) / spend) if spend > 0 else 0.0


def weak_ads(members, cfg, now=None):
    """Live ads to pause: after a fair test (enough spend and days), they reach fewer than pause_ratio of the
    best tested ad's people per rupee. Needs two tested ads to compare and never pauses the last live ad.
    Returns [(row, its rate, best rate)], weakest first."""
    now = now or core.utcnow()
    tested = [row for row in members if row["status"] in ("active", "paused", "completed")
              and Decimal(row["spend"] or 0) >= Decimal(str(cfg.ads_test_spend))
              and (row["launched_at"] or row["start_at"]) <= now - timedelta(days=cfg.ads_test_days)]
    if len(tested) < 2:
        return []
    best = max(reach_rate(row) for row in tested)
    weak = sorted((row for row in tested if row["status"] == "active" and reach_rate(row) < cfg.ads_pause_ratio * best),
                  key=reach_rate)
    live = sum(row["status"] == "active" for row in members)
    return [(row, reach_rate(row), best) for row in weak[:max(live - 1, 0)]]


def log_change(conn, business_id, kind, reason, pool_id=None, campaign_id=None, old=None, new=None):
    conn.execute("""INSERT INTO ad_budget_changes(business_id,pool_id,campaign_id,kind,old_value,new_value,reason)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)""", (business_id, pool_id, campaign_id, kind, old, new, reason))


def rebalance_pools(business_id, cfg, timezone, now=None):
    """Once a day per shared campaign: pause weak ads, keep its budget in step with the cap, and close it
    when its month ends. Returns True when anything changed."""
    now = now or core.utcnow()
    with core.db() as conn:
        pools = conn.execute("""SELECT * FROM ad_pools WHERE business_id=%s AND status='active'
                                AND (rebalanced_at IS NULL OR rebalanced_at <= %s)""",
                             (business_id, now - timedelta(hours=20))).fetchall()
    changed = False
    for pool in pools:
        notes = []
        with core.db() as conn:
            account = conn.execute("SELECT * FROM ad_accounts WHERE id=%s", (pool["ad_account_id"],)).fetchone()
            members = conn.execute("SELECT * FROM ad_campaigns WHERE pool_id=%s", (pool["id"],)).fetchall()
        _, month_end = month_bounds(timezone, datetime(pool["month"].year, pool["month"].month, 2, tzinfo=ZoneInfo(timezone)))
        if now >= month_end:
            try:
                ads.pool_set_active(pool, account, False)
            except ads.SocialError as exc:
                log.warning("Closing auto budget %s failed: %s", pool["id"], exc)
            with core.db() as conn:
                conn.execute("UPDATE ad_pools SET status='closed',rebalanced_at=now() WHERE id=%s", (pool["id"],))
                log_change(conn, business_id, "closed", f"{pool['month']:%B} auto budget closed: "
                           f"{pool['spend']:.2f} {pool['currency']} spent.", pool["id"])
            changed = True
            continue
        for row, rate, best in weak_ads(members, cfg, now):
            reason = (f"Paused: reached {rate:,.0f} people per {pool['currency']} after {Decimal(row['spend']):.0f} spent, "
                      f"under {cfg.ads_pause_ratio:.0%} of the best ad ({best:,.0f}).")
            try:
                ads.set_active(row, account, False)
            except ads.SocialError as exc:
                log.warning("Pausing weak ad %s failed: %s", row["id"], exc)
                continue
            with core.db() as conn:
                conn.execute("UPDATE ad_campaigns SET status='paused',error=%s WHERE id=%s", (reason, row["id"]))
                log_change(conn, business_id, "paused", f"“{row['name']}” {reason[0].lower()}{reason[1:]}",
                           pool["id"], row["id"])
            notes.append(f"paused “{row['name']}” for weak reach")
        with core.db() as conn:
            budget = max(pool_allowance(conn, pool, cfg, timezone, now), Decimal(pool["spend"]))
        old = Decimal(pool["budget"])
        if abs(budget - old) >= max(Decimal("1"), old * Decimal("0.01")):
            try:
                ads.pool_budget(pool, account, budget)
            except ads.SocialError as exc:
                with core.db() as conn:
                    conn.execute("UPDATE ad_pools SET error=%s WHERE id=%s", (f"Budget update failed: {exc}", pool["id"]))
                continue
            left = budget - Decimal(pool["spend"])
            with core.db() as conn:
                conn.execute("UPDATE ad_pools SET budget=%s,error=NULL WHERE id=%s", (budget, pool["id"]))
                log_change(conn, business_id, "budget", f"Auto budget set to {budget:.2f} {pool['currency']} for "
                           f"{pool['month']:%B}: {Decimal(pool['spend']):.2f} spent, up to {left:.2f} more.",
                           pool["id"], old=old, new=budget)
            notes.append(f"budget {'raised' if budget > old else 'lowered'} to {budget:.0f} {pool['currency']}")
        with core.db() as conn:
            conn.execute("UPDATE ad_pools SET rebalanced_at=now() WHERE id=%s", (pool["id"],))
            if notes:
                core.notify(conn, business_id, "ad_budget", "Auto budget: " + "; ".join(notes) + ".")
        changed |= bool(notes)
    return changed


def suggest_boosts(business_id, cfg, timezone, now=None):
    """Weekly: the best organic posts by reach that were never promoted become auto-budget ad drafts.
    The AI then writes their ad copy; nothing spends until the owner approves."""
    now = now or core.utcnow()
    with core.db() as conn:
        account = conn.execute("""SELECT * FROM ad_accounts WHERE business_id=%s AND provider='meta_ads'
                                  AND status='connected' ORDER BY sandbox,id LIMIT 1""", (business_id,)).fetchone()
        if not account:
            return False
        pending = conn.execute("""SELECT count(*) AS n FROM ad_campaigns WHERE business_id=%s AND source='suggested'
                                  AND status IN ('generating','awaiting_approval')""", (business_id,)).fetchone()["n"]
        rows = conn.execute(
            """SELECT p.*,m.values FROM posts p JOIN metrics m ON m.post_id=p.id
               WHERE p.business_id=%s AND p.status='published' AND p.deleted_at IS NULL
                 AND p.published_at BETWEEN %s AND %s AND p.media_ids <> '{}'
                 AND NOT EXISTS (SELECT 1 FROM ad_campaigns c WHERE c.post_id=p.id)""",
            (business_id, now - timedelta(days=30), now - timedelta(days=2))).fetchall()
        profile = conn.execute("SELECT details FROM profiles WHERE business_id=%s", (business_id,)).fetchone()["details"]
    wanted = 2 - pending
    reach = {row["id"]: int(row["values"].get("reach") or row["values"].get("impressions") or 0) for row in rows}
    if wanted <= 0 or len(rows) < 3:
        return False
    picks = []
    for platform in {row["platform"] for row in rows}:
        group = [row for row in rows if row["platform"] == platform]
        usual = median(reach[row["id"]] for row in rows) if len(group) < 3 else median(reach[row["id"]] for row in group)
        picks += [(reach[row["id"]] / max(usual, 1), row, usual) for row in group if reach[row["id"]] > 0]
    picks = sorted((item for item in picks if item[0] >= 1.2), key=lambda item: -item[0])[:wanted]
    if not picks:
        return False
    with core.db() as conn:
        for ratio, post, usual in picks:
            start, end = auto_window(now, timezone)
            note = (f"Suggested: reached {reach[post['id']]:,} people without ads, {ratio:.1f}× your usual post "
                    f"({usual:,.0f}).")
            row = conn.execute(
                """INSERT INTO ad_campaigns(business_id,post_id,ad_account_id,provider,name,objective,daily_budget,
                     total_budget,currency,start_at,end_at,audience,copy,auto,source,note)
                   VALUES (%s,%s,%s,'meta_ads',%s,'reach',0,0,%s,%s,%s,%s,%s,true,'suggested',%s) RETURNING id""",
                (business_id, post["id"], account["id"], post["topic"][:120], account["currency"], start, end,
                 Jsonb(Audience().model_dump()), Jsonb({"link": profile.get("website", ""), "call_to_action": "LEARN_MORE"}),
                 note)).fetchone()
            log_change(conn, business_id, "suggested", f"“{post['topic']}” {note[0].lower()}{note[1:]}", campaign_id=row["id"])
    return True


def recover_interrupted():
    with core.db() as conn:
        for row in conn.execute("""UPDATE ad_campaigns SET status='failed',uncertain=true,
                                   error='Launch was interrupted. Check the ad account before relaunching.'
                                   WHERE status='launching' RETURNING business_id,id""").fetchall():
            core.notify(conn, row["business_id"], "ad_failed", f"Ad campaign #{row['id']} launch was interrupted.")
        conn.execute("""UPDATE comments SET status='failed',
                        error='Sending was interrupted. Check the platform before sending again.' WHERE status='sending'""")


# ---------- worker ----------

def business_tick(state):
    business_id = state["business_id"]
    cfg = growth_settings(state["settings"])
    if state.get("status", "active") != "active":
        # A paused client gets no new AI work, replies or launches, but live ads still respect their caps.
        if due(state["ads_synced_at"], timedelta(minutes=30)):
            with core.db() as conn:
                mark(conn, business_id, "ads_synced_at")
            sync_ads(business_id, cfg, state["timezone"])
        return False
    ai_ready = not state["paused_until"] or state["paused_until"] <= core.utcnow()
    busy = False
    try:
        if ai_ready:
            busy |= write_ad_copy(business_id)
        busy |= launch_ads(business_id)
        if due(state["ads_synced_at"], timedelta(minutes=30)):
            with core.db() as conn:
                mark(conn, business_id, "ads_synced_at")
            sync_ads(business_id, cfg, state["timezone"])
        busy |= rebalance_pools(business_id, cfg, state["timezone"])
        if (cfg.ads_auto_budget and cfg.ads_suggest and cfg.ads_monthly_cap > 0
                and due(state["suggested_at"], timedelta(days=7))):
            with core.db() as conn:
                mark(conn, business_id, "suggested_at")
            busy |= suggest_boosts(business_id, cfg, state["timezone"])
        # A webhook from Meta asks for an immediate sync instead of waiting for the next poll.
        pushed = state["sync_requested_at"] and (not state["comments_synced_at"]
                                                 or state["sync_requested_at"] > state["comments_synced_at"])
        if pushed or due(state["comments_synced_at"], timedelta(minutes=cfg.comment_sync_minutes)):
            with core.db() as conn:
                mark(conn, business_id, "comments_synced_at")
            sync_comments(business_id, cfg)
        if pushed or due(state["messages_synced_at"], timedelta(minutes=cfg.comment_sync_minutes)):
            with core.db() as conn:
                mark(conn, business_id, "messages_synced_at")
            busy |= bool(sync_messages(business_id))
        if ai_ready:
            busy |= import_due(business_id)
            busy |= analyze_comments(business_id, cfg)
        busy |= send_replies(business_id)
        if due(state["metrics_synced_at"], timedelta(hours=6)):
            with core.db() as conn:
                mark(conn, business_id, "metrics_synced_at")
            sync_metrics(business_id)
        if due(state["stats_synced_at"], timedelta(hours=20)):
            with core.db() as conn:
                mark(conn, business_id, "stats_synced_at")
            sync_account_stats(business_id, state["timezone"])
            warn_expiring(business_id)
        report_due(business_id, state["timezone"], state["report_month"])
        if ai_ready and cfg.learning_enabled:
            with core.db() as conn:
                ready = mature_count(conn, business_id)
            # The hourly guard stops a failing refinement from retrying on every tick.
            if (ready >= MIN_LEARNING_POSTS and ready - state["learned_posts"] >= cfg.learning_every_posts
                    and due(state["learned_at"], timedelta(hours=1))):
                with core.db() as conn:
                    mark(conn, business_id, "learned_at")
                learn(business_id)
    except GenerationError as exc:
        with core.db() as conn:
            conn.execute("""UPDATE growth_state SET last_error=%s,paused_until=now()+interval '15 minutes'
                            WHERE business_id=%s""", (f"AI unavailable: {exc}", business_id))
        log.warning("Growth AI work for business %s paused: %s", business_id, exc)
    return busy


def tick():
    with core.db() as guard:
        if not guard.execute("SELECT pg_try_advisory_lock(%s,hashtext(current_schema())) AS held",
                             (GROWTH_LOCK,)).fetchone()["held"]:
            return False
        guard.commit()
        if not getattr(tick, "recovered", False):
            recover_interrupted()
            tick.recovered = True
        with core.db() as conn:
            conn.execute("INSERT INTO growth_state(business_id) SELECT id FROM businesses ON CONFLICT DO NOTHING")
            states = conn.execute("""SELECT g.*,b.timezone,b.status FROM growth_state g JOIN businesses b ON b.id=g.business_id
                                     JOIN profiles p ON p.business_id=b.id""").fetchall()
        busy = False
        for state in states:
            try:
                busy |= business_tick(state)
            except Exception as exc:
                log.error("Growth work for business %s failed with %s: %s", state["business_id"], type(exc).__name__, exc)
                with core.db() as conn:
                    conn.execute("UPDATE growth_state SET last_error=%s WHERE business_id=%s",
                                 ("Background work failed. See the growth worker log.", state["business_id"]))
        return busy
