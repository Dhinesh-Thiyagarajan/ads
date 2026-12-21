"""HTTP routes for paid promotion, comment handling and performance learning."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from . import ads, core, growth
from .ai import GenerationError
from .schemas import COMMENT_CATEGORIES, CampaignDraft, CampaignEdit, GrowthSettings, GuidanceEdit, ReplyDecision, Revision, TestComment

router = APIRouter()
EDITABLE_CAMPAIGN = ("awaiting_approval", "rejected", "failed")
CLIENT_SETTINGS = ("ads_monthly_cap", "ads_max_daily_budget", "ads_auto_budget", "ads_suggest")


def state(conn, bid):
    conn.execute("INSERT INTO growth_state(business_id) VALUES (%s) ON CONFLICT DO NOTHING", (bid,))
    return conn.execute("SELECT * FROM growth_state WHERE business_id=%s", (bid,)).fetchone()


def settings_for(conn, bid):
    return growth.growth_settings(state(conn, bid)["settings"])


@router.get("/api/businesses/{bid}/growth")
def get_growth(bid: int, request: Request):
    with core.db() as conn:
        core.tenant(conn, request, bid)
        row = state(conn, bid)
        return {"settings": growth.growth_settings(row["settings"]).model_dump(),
                "last_error": row["last_error"], "comments_synced_at": row["comments_synced_at"],
                "metrics_synced_at": row["metrics_synced_at"], "learned_at": row["learned_at"],
                "sandbox": ads.sandbox_enabled(), "providers": {p: ads.configured(p) for p in ads.PROVIDERS}}


@router.put("/api/businesses/{bid}/growth")
def put_growth(bid: int, body: GrowthSettings, request: Request):
    with core.db() as conn:
        business, actor = core.tenant(conn, request, bid, owner=True)
        current = growth.growth_settings(state(conn, bid)["settings"]).model_dump()
        values = body.model_dump()
        if not core.manages(actor, business):
            # Clients set their own ad budgets; replies and refinement are set by the account manager.
            values = current | {key: values[key] for key in CLIENT_SETTINGS}
        conn.execute("UPDATE growth_state SET settings=%s WHERE business_id=%s", (Jsonb(values), bid))
        # A new cap or daily limit reaches the auto budget on the next worker pass, not the next day.
        conn.execute("UPDATE ad_pools SET rebalanced_at=NULL WHERE business_id=%s AND status='active'", (bid,))
        core.audit(conn, bid, "growth.configured", actor["id"])
    return {"ok": True}


# ---------- ads ----------

def safe_ad_accounts(conn, bid):
    return conn.execute(
        """SELECT id,provider,external_id,label,currency,sandbox,details,
                  CASE WHEN expires_at<=now() AND status='connected' THEN 'expired' ELSE status END AS status
           FROM ad_accounts WHERE business_id=%s AND status<>'disconnected' ORDER BY provider,label""", (bid,)).fetchall()


def campaign_row(conn, bid, cid, lock=False):
    row = conn.execute("SELECT * FROM ad_campaigns WHERE business_id=%s AND id=%s" + (" FOR UPDATE" if lock else ""),
                       (bid, cid)).fetchone()
    if not row:
        raise HTTPException(404, "Campaign not found.")
    return row


@router.get("/api/businesses/{bid}/ads")
def list_ads(bid: int, request: Request):
    with core.db() as conn:
        business, _ = core.tenant(conn, request, bid, feature="ads")
        campaigns = conn.execute(
            """SELECT c.*,p.topic,p.platform,p.media_ids,a.label AS account_label,a.sandbox
               FROM ad_campaigns c JOIN posts p ON p.id=c.post_id JOIN ad_accounts a ON a.id=c.ad_account_id
               WHERE c.business_id=%s ORDER BY c.id DESC LIMIT 100""", (bid,)).fetchall()
        eligible = conn.execute(
            """SELECT id,topic,platform,status,media_ids,external_id FROM posts WHERE business_id=%s AND deleted_at IS NULL
               AND status IN ('approved','scheduled','published') ORDER BY id DESC LIMIT 100""", (bid,)).fetchall()
        start, end = growth.month_bounds(business["timezone"])
        spent = conn.execute("""SELECT COALESCE(sum(spend),0) AS total FROM ad_campaigns
                                WHERE business_id=%s AND start_at>=%s AND start_at<%s""", (bid, start, end)).fetchone()["total"]
        pools = conn.execute("""SELECT id,month,status,budget,spend,currency,error,rebalanced_at FROM ad_pools
                                WHERE business_id=%s ORDER BY month DESC,id DESC LIMIT 6""", (bid,)).fetchall()
        changes = conn.execute("""SELECT id,kind,reason,old_value,new_value,campaign_id,created_at FROM ad_budget_changes
                                  WHERE business_id=%s ORDER BY id DESC LIMIT 30""", (bid,)).fetchall()
        return {"accounts": safe_ad_accounts(conn, bid), "campaigns": campaigns, "eligible_posts": eligible,
                "pools": pools, "budget_changes": changes,
                "audience_hint": growth.targeting_hint(growth.audience(conn, bid)),
                "month_spend": spent, "month_committed": growth.committed(conn, bid, business["timezone"]),
                "settings": settings_for(conn, bid).model_dump(), "sandbox": ads.sandbox_enabled(),
                "providers": {p: ads.configured(p) for p in ads.PROVIDERS}}


@router.post("/api/businesses/{bid}/ads/sandbox/{provider}", status_code=201)
def connect_sandbox(bid: int, provider: str, request: Request):
    if provider not in ads.PROVIDERS:
        raise HTTPException(404, "Unknown ads provider.")
    if not ads.sandbox_enabled():
        raise HTTPException(403, "Sandbox mode is off. Set SANDBOX_MODE=true on the server to use it.")
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, owner=True, feature="ads")
        row = conn.execute(
            """INSERT INTO ad_accounts(business_id,provider,external_id,label,currency,sandbox,details)
               VALUES (%s,%s,%s,%s,'INR',true,%s)
               ON CONFLICT (business_id,provider,external_id) DO UPDATE SET status='connected' RETURNING id""",
            (bid, provider, "sandbox-" + provider, f"Sandbox {ads.PROVIDER_NAME[provider]} (no real spend)",
             Jsonb({"pages": [{"id": "sandbox-page", "name": "Sandbox Page"}]}))).fetchone()
        core.audit(conn, bid, "ads.sandbox_connected", actor["id"], provider=provider)
        return row


@router.post("/api/businesses/{bid}/ad-accounts/{aid}/disconnect")
def disconnect_ad_account(bid: int, aid: int, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, owner=True, feature="ads")
        if conn.execute("SELECT 1 FROM ad_campaigns WHERE ad_account_id=%s AND status IN ('launching','active')",
                        (aid,)).fetchone():
            raise HTTPException(409, "Pause the active campaigns on this account first.")
        conn.execute("""UPDATE ad_accounts SET status='disconnected',token=NULL,refresh_token=NULL
                        WHERE id=%s AND business_id=%s""", (aid, bid))
        core.audit(conn, bid, "ads.account_disconnected", actor["id"], account_id=aid)
    return {"ok": True}


@router.post("/api/businesses/{bid}/ads/campaigns", status_code=201)
def create_campaign(bid: int, body: CampaignDraft, request: Request):
    with core.db() as conn:
        business, actor = core.tenant(conn, request, bid, feature="ads")
        core.rate_limit(f"ads-create:{actor['id']}", 30, 3600)
        post = conn.execute("""SELECT * FROM posts WHERE business_id=%s AND id=%s AND deleted_at IS NULL
                               AND status IN ('approved','scheduled','published')""", (bid, body.post_id)).fetchone()
        if not post:
            raise HTTPException(422, "Choose an approved, scheduled or published post to promote.")
        account = conn.execute("SELECT * FROM ad_accounts WHERE business_id=%s AND id=%s AND status='connected'",
                               (bid, body.ad_account_id)).fetchone()
        if not account:
            raise HTTPException(422, "Choose a connected ad account.")
        objective = "search" if account["provider"] == "google_ads" else body.objective
        if account["provider"] == "meta_ads" and objective == "search":
            objective = "traffic"
        # With the auto budget on, Meta ads join the month's shared budget and are judged on reach.
        auto = account["provider"] == "meta_ads" and settings_for(conn, bid).ads_auto_budget
        profile = conn.execute("SELECT details FROM profiles WHERE business_id=%s", (bid,)).fetchone()["details"]
        link = body.link or profile.get("website", "")
        start = max(body.start_at or core.utcnow(), core.utcnow())
        daily = Decimal(str(body.daily_budget)).quantize(Decimal("0.01"))
        if auto:
            objective, daily = "reach", Decimal(0)
            start, end = growth.auto_window(start, business["timezone"])
        else:
            if daily <= 0:
                raise HTTPException(422, "Set a daily budget.")
            end = start + timedelta(days=body.days)
        audience = body.audience.model_dump()
        if not audience["locations"] and profile.get("location") and account["provider"] == "google_ads":
            audience["locations"] = [profile["location"]]
        row = conn.execute(
            """INSERT INTO ad_campaigns(business_id,post_id,ad_account_id,provider,name,objective,daily_budget,total_budget,
                 currency,start_at,end_at,audience,copy,auto) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (bid, post["id"], account["id"], account["provider"], post["topic"][:120], objective, daily,
             daily * body.days if not auto else Decimal(0), account["currency"], start, end, Jsonb(audience),
             Jsonb({"link": link, "call_to_action": "LEARN_MORE"}), auto)).fetchone()
        core.audit(conn, bid, "ads.campaign_drafted", actor["id"], post["id"], campaign_id=row["id"])
        return row


@router.put("/api/businesses/{bid}/ads/campaigns/{cid}")
def edit_campaign(bid: int, cid: int, body: CampaignEdit, request: Request):
    with core.db() as conn:
        business, actor = core.tenant(conn, request, bid, feature="ads")
        row = campaign_row(conn, bid, cid, True)
        if row["revision"] != body.revision or row["status"] not in EDITABLE_CAMPAIGN or row["uncertain"]:
            raise HTTPException(409, "This campaign changed or is running. Refresh before editing.")
        daily = Decimal(str(body.daily_budget)).quantize(Decimal("0.01"))
        if row["auto"]:
            daily, total = Decimal(0), Decimal(0)
            start, end = growth.auto_window(max(body.start_at, core.utcnow()), business["timezone"])
        else:
            if daily <= 0:
                raise HTTPException(422, "Set a daily budget.")
            total, start, end = daily * body.days, body.start_at, body.start_at + timedelta(days=body.days)
        copy = body.copy_.model_dump() | {key: row["copy"][key] for key in ("page_id",) if key in row["copy"]}
        updated = conn.execute(
            """UPDATE ad_campaigns SET daily_budget=%s,total_budget=%s,start_at=%s,end_at=%s,audience=%s,copy=%s,
               revision=revision+1,status='awaiting_approval',approved_hash=NULL,error=NULL WHERE id=%s RETURNING *""",
            (daily, total, start, end, Jsonb(body.audience.model_dump()), Jsonb(copy), cid)).fetchone()
        core.audit(conn, bid, "ads.campaign_edited", actor["id"], campaign_id=cid, revision=updated["revision"])
        return updated


@router.post("/api/businesses/{bid}/ads/campaigns/{cid}/{action}")
def campaign_action(bid: int, cid: int, action: str, body: Revision, request: Request):
    if action not in {"approve", "reject", "pause", "resume"}:
        raise HTTPException(404, "Unknown campaign action.")
    with core.db() as conn:
        business, actor = core.tenant(conn, request, bid, owner=action != "reject", feature="ads")
        conn.execute("SELECT 1 FROM businesses WHERE id=%s FOR UPDATE", (bid,))
        row = campaign_row(conn, bid, cid, True)
        if row["revision"] != body.revision:
            raise HTTPException(409, "This campaign changed. Refresh before continuing.")
        if action in {"approve", "reject"}:
            if row["status"] not in EDITABLE_CAMPAIGN or row["uncertain"]:
                raise HTTPException(409, "Only drafts awaiting approval can be approved or rejected.")
            if action == "reject":
                conn.execute("UPDATE ad_campaigns SET status='rejected',approved_hash=NULL WHERE id=%s", (cid,))
            else:
                post = conn.execute("SELECT * FROM posts WHERE id=%s", (row["post_id"],)).fetchone()
                try:
                    ads.validate(row, post)
                    growth.check_caps(conn, row, settings_for(conn, bid), business["timezone"])
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if row["end_at"] <= core.utcnow():
                    raise HTTPException(422, "The end date has passed. Edit the schedule first.")
                conn.execute("""UPDATE ad_campaigns SET status='approved',approved_hash=%s,approved_by=%s,approved_at=now(),
                                error=NULL WHERE id=%s""", (growth.campaign_hash(row), actor["id"], cid))
            core.audit(conn, bid, f"ads.campaign_{action}", actor["id"], campaign_id=cid, revision=row["revision"])
            return {"ok": True}
        wanted = {"pause": "active", "resume": "paused"}[action]
        if row["status"] != wanted:
            raise HTTPException(409, f"Only {wanted} campaigns can be {action}d.")
        if action == "resume":
            if row["end_at"] <= core.utcnow():
                raise HTTPException(422, "This campaign has ended.")
            try:
                growth.check_caps(conn, row, settings_for(conn, bid), business["timezone"])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        account = conn.execute("SELECT * FROM ad_accounts WHERE id=%s", (row["ad_account_id"],)).fetchone()
        pool = conn.execute("SELECT * FROM ad_pools WHERE id=%s", (row["pool_id"],)).fetchone() if row["pool_id"] else None
        try:
            ads.set_active(row, account, action == "resume")
            # Reaching the cap pauses the whole shared campaign; resuming an ad in it restarts it.
            if action == "resume" and pool and pool["status"] == "paused":
                ads.pool_set_active(pool, account, True)
                conn.execute("UPDATE ad_pools SET status='active',error=NULL,rebalanced_at=NULL WHERE id=%s", (pool["id"],))
        except ads.SocialError as exc:
            raise HTTPException(502, str(exc)) from exc
        conn.execute("UPDATE ad_campaigns SET status=%s,synced_at=now(),error=NULL WHERE id=%s",
                     ("active" if action == "resume" else "paused", cid))
        core.audit(conn, bid, f"ads.campaign_{action}", actor["id"], campaign_id=cid)
        return {"ok": True}


# ---------- comments ----------

class CategoryChange(BaseModel):
    category: str


@router.get("/api/businesses/{bid}/comments")
def list_comments(bid: int, request: Request):
    with core.db() as conn:
        core.tenant(conn, request, bid, feature="comments")
        rows = conn.execute(
            """SELECT c.*,COALESCE(p.topic,'') AS topic FROM comments c LEFT JOIN posts p ON p.id=c.post_id
               WHERE c.business_id=%s ORDER BY c.commented_at DESC,c.id DESC LIMIT 400""", (bid,)).fetchall()
        counts = conn.execute("""SELECT COALESCE(category,'unsorted') AS category,count(*) FROM comments
                                 WHERE business_id=%s GROUP BY 1""", (bid,)).fetchall()
        posts = conn.execute("""SELECT id,topic,platform,status FROM posts WHERE business_id=%s AND deleted_at IS NULL
                                ORDER BY id DESC LIMIT 100""", (bid,)).fetchall()
        return {"comments": rows, "counts": {row["category"]: row["count"] for row in counts},
                "settings": settings_for(conn, bid).model_dump(), "sandbox": ads.sandbox_enabled(), "posts": posts,
                "synced_at": state(conn, bid)["comments_synced_at"], "last_error": state(conn, bid)["last_error"]}


def comment_row(conn, bid, comment_id):
    row = conn.execute("SELECT * FROM comments WHERE business_id=%s AND id=%s FOR UPDATE", (bid, comment_id)).fetchone()
    if not row:
        raise HTTPException(404, "Comment not found.")
    return row


@router.post("/api/businesses/{bid}/comments/{comment_id}/send")
def send_reply(bid: int, comment_id: int, body: ReplyDecision, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, feature="comments")
        row = comment_row(conn, bid, comment_id)
        if row["status"] not in {"awaiting_approval", "failed", "skipped", "hidden"}:
            raise HTTPException(409, "This comment was already answered or is being sent.")
        reply = (body.reply or row["reply"]).strip()
        if not reply:
            raise HTTPException(422, "Write a reply first.")
        conn.execute("""UPDATE comments SET reply=%s,status='approved',auto_replied=false,error=NULL WHERE id=%s""",
                     (reply, comment_id))
        core.audit(conn, bid, "comment.reply_approved", actor["id"], comment_id=comment_id)
    return {"ok": True}


@router.post("/api/businesses/{bid}/comments/{comment_id}/skip")
def skip_comment(bid: int, comment_id: int, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, feature="comments")
        row = comment_row(conn, bid, comment_id)
        if row["status"] in {"sending", "replied"}:
            raise HTTPException(409, "This comment was already answered.")
        conn.execute("UPDATE comments SET status='skipped' WHERE id=%s", (comment_id,))
    return {"ok": True}


@router.put("/api/businesses/{bid}/comments/{comment_id}/category")
def recategorize(bid: int, comment_id: int, body: CategoryChange, request: Request):
    if body.category not in COMMENT_CATEGORIES:
        raise HTTPException(422, "Unknown category.")
    with core.db() as conn:
        core.tenant(conn, request, bid, feature="comments")
        comment_row(conn, bid, comment_id)
        conn.execute("""UPDATE comments SET category=%s,
                        status=CASE WHEN %s='spam' AND status='awaiting_approval' THEN 'hidden'
                                    WHEN %s<>'spam' AND status='hidden' THEN 'awaiting_approval' ELSE status END
                        WHERE id=%s""", (body.category, body.category, body.category, comment_id))
    return {"ok": True}


@router.post("/api/businesses/{bid}/comments/test", status_code=201)
def test_comment(bid: int, body: TestComment, request: Request):
    if not ads.sandbox_enabled():
        raise HTTPException(403, "Sandbox mode is off.")
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, feature="comments")
        core.rate_limit(f"test-comment:{actor['id']}", 60, 3600)
        post = conn.execute("SELECT platform FROM posts WHERE business_id=%s AND id=%s AND deleted_at IS NULL",
                            (bid, body.post_id)).fetchone()
        if not post:
            raise HTTPException(404, "Post not found.")
        return conn.execute(
            """INSERT INTO comments(business_id,post_id,platform,external_id,author,message,is_test)
               VALUES (%s,%s,%s,%s,%s,%s,true) RETURNING id""",
            (bid, body.post_id, post["platform"], "test-" + uuid4().hex, body.author, body.message)).fetchone()


# ---------- insights ----------

def public_rank(item):
    return {key: item[key] for key in ("id", "platform", "topic", "category", "published_at", "likes", "comments",
                                       "shares", "positive", "negative", "engagement", "score")}


@router.get("/api/businesses/{bid}/insights")
def insights(bid: int, request: Request):
    with core.db() as conn:
        core.tenant(conn, request, bid, feature="insights")
        ranked = growth.performance(conn, bid)
        versions = conn.execute("""SELECT v.*,u.name AS author FROM prompt_versions v LEFT JOIN users u ON u.id=v.created_by
                                   WHERE business_id=%s ORDER BY id DESC LIMIT 25""", (bid,)).fetchall()
        row = state(conn, bid)
        return {"ranked": [public_rank(item) for item in ranked[:50]], "versions": versions,
                "minimum": growth.MIN_LEARNING_POSTS, "learned_at": row["learned_at"],
                "mature_posts": growth.mature_count(conn, bid), "learned_posts": row["learned_posts"],
                "mature_days": growth.MATURE_DAYS,
                "settings": growth.growth_settings(row["settings"]).model_dump()}


@router.post("/api/businesses/{bid}/insights/learn")
def learn_now(bid: int, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, admin=True, feature="insights")
        core.rate_limit(f"learn:{actor['id']}", 6, 3600)
        count = growth.mature_count(conn, bid)
    if count < growth.MIN_LEARNING_POSTS:
        raise HTTPException(409, f"Learning needs at least {growth.MIN_LEARNING_POSTS} published posts with metrics, "
                                 f"each at least {growth.MATURE_DAYS} days old. "
                                 f"There {'is' if count == 1 else 'are'} {count} so far.")
    try:
        version = growth.learn(bid, actor["id"])
    except GenerationError as exc:
        raise HTTPException(502, str(exc)) from exc
    return version


@router.put("/api/businesses/{bid}/insights/guidance")
def edit_guidance(bid: int, body: GuidanceEdit, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, admin=True, feature="insights")
        conn.execute("SELECT 1 FROM businesses WHERE id=%s FOR UPDATE", (bid,))
        return growth.activate(conn, bid, body.guidance, "manual", actor["id"], "Edited by hand.")


@router.post("/api/businesses/{bid}/insights/versions/{vid}/restore")
def restore_guidance(bid: int, vid: int, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, admin=True, feature="insights")
        conn.execute("SELECT 1 FROM businesses WHERE id=%s FOR UPDATE", (bid,))
        old = conn.execute("SELECT * FROM prompt_versions WHERE business_id=%s AND id=%s", (bid, vid)).fetchone()
        if not old:
            raise HTTPException(404, "Version not found.")
        return growth.activate(conn, bid, old["guidance"], "undo", actor["id"], f"Restored version #{vid}.",
                               old["insights"], old["evidence"])
