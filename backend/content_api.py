"""Routes for bulk approval, the calendar, review links, the media library, brand kit, WhatsApp,
monthly reports, job cancelling and Meta webhooks."""

import hashlib
import hmac
import json
import os
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from psycopg.types.json import Jsonb

from . import core, media, report, whatsapp, workflow
from .schemas import BrandKit, BulkDecision, MediaLabel, Reschedule, ReviewDecision, WhatsApp

router = APIRouter()
PAGE = 50


# ---------- posts ----------

@router.get("/api/businesses/{bid}/posts")
def list_posts(bid: int, request: Request, status: str = "", before: int = 0, limit: int = PAGE):
    """Posts newest first, one page at a time. Pass the last id as `before` for the next page."""
    if status and status not in {"draft","awaiting_approval","approved","scheduled","publishing","published","rejected","failed","generating"}:
        raise HTTPException(422, "Unknown status.")
    limit = max(1, min(limit, 100))
    with core.db() as conn:
        core.tenant(conn, request, bid)
        rows = conn.execute(
            """SELECT * FROM posts WHERE business_id=%s AND deleted_at IS NULL AND (%s='' OR status=%s)
               AND (%s=0 OR id<%s) ORDER BY id DESC LIMIT %s""",
            (bid, status, status, before, before, limit + 1)).fetchall()
    return {"posts": rows[:limit], "next": rows[limit - 1]["id"] if len(rows) > limit else None}


@router.post("/api/businesses/{bid}/posts/bulk")
def bulk_decide(bid: int, body: BulkDecision, request: Request):
    """Approve or reject many drafts at once. Each post is decided on its own: one that changed
    since it was loaded, or can't be approved yet, is reported back and the rest still go through."""
    done, skipped = [], []
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
    for item in body.posts:
        try:
            with core.db() as conn:
                row = workflow.post_row(conn, bid, item.id, True)
                updated = workflow.decide(conn, row, item.revision, body.decision, actor["id"], body.reason)
                done.append({"id": item.id, "status": updated["status"]})
        except HTTPException as exc:
            skipped.append({"id": item.id, "reason": exc.detail})
    return {"done": done, "skipped": skipped}


@router.post("/api/businesses/{bid}/posts/{pid}/reschedule")
def reschedule(bid: int, pid: int, body: Reschedule, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        return workflow.reschedule(conn, workflow.post_row(conn, bid, pid, True), body.revision, body.scheduled_at, actor["id"])


@router.post("/api/businesses/{bid}/jobs/{jid}/cancel")
def cancel_job(bid: int, jid: int, request: Request):
    """Stop a queued or running generation. A running plan stops after the draft it is working on."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        job = conn.execute(
            """UPDATE generation_jobs SET state='cancelled',error='Cancelled.' WHERE id=%s AND business_id=%s
               AND state IN ('queued','running') RETURNING id,post_id,revision""", (jid, bid)).fetchone()
        if not job:
            raise HTTPException(409, "This generation has already finished.")
        if job["post_id"]:
            conn.execute("""UPDATE posts SET status='awaiting_approval',error='Regeneration was cancelled.'
                            WHERE id=%s AND revision=%s AND status='generating'""", (job["post_id"], job["revision"]))
        core.audit(conn, bid, "generation.cancelled", actor["id"], job_id=jid)
    return {"ok": True}


# ---------- review links (no sign-in) ----------

def review_media_url(bid, mid):
    expires = int(time.time()) + 3600
    return f"/api/review/media/{bid}/{mid}?expires={expires}&sig={review_signature(bid, mid, expires)}"


def review_signature(bid, mid, expires):
    return hmac.new(core.SECRET.encode(), f"review-media:{bid}:{mid}:{expires}".encode(), hashlib.sha256).hexdigest()


@router.post("/api/review/open")
def open_review(body: dict, request: Request):
    token = body.get("token")
    if not isinstance(token, str) or not 20 <= len(token) <= 100:
        raise HTTPException(404, "This link is not valid.")
    core.rate_limit("review-ip:" + (request.client.host if request.client else "unknown"), 60, 900)
    with core.db() as conn:
        link = whatsapp.valid_review(conn, token)
        if not link:
            raise HTTPException(404, "This link has expired. Sign in to review your posts.")
        conn.execute("UPDATE review_links SET opened_at=COALESCE(opened_at,now()) WHERE token_hash=%s", (link["token_hash"],))
        posts = conn.execute(
            """SELECT id,revision,platform,topic,caption,hashtags,media_ids,scheduled_at,status,creative FROM posts
               WHERE business_id=%s AND id=ANY(%s) AND deleted_at IS NULL ORDER BY scheduled_at NULLS LAST,id""",
            (link["business_id"], link["post_ids"])).fetchall()
        timezone = conn.execute("SELECT timezone FROM businesses WHERE id=%s", (link["business_id"],)).fetchone()["timezone"]
    return {"business": link["name"], "timezone": timezone, "expires_at": link["expires_at"],
            "posts": [{key: post[key] for key in ("id","revision","platform","topic","caption","hashtags","scheduled_at","status")}
                      | {"checks": (post["creative"] or {}).get("checks", []),
                         "images": [review_media_url(link["business_id"], mid) for mid in post["media_ids"]]}
                      for post in posts]}


@router.get("/api/review/media/{bid}/{mid}")
def review_media(bid: int, mid: int, expires: int, sig: str):
    if not time.time() < expires <= time.time() + 3601 or not secrets.compare_digest(sig, review_signature(bid, mid, expires)):
        raise HTTPException(404, "Image not found.")
    with core.db() as conn:
        return FileResponse(media.media_file(conn, bid, mid), media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=300"})


@router.post("/api/review/decide")
def review_decide(body: ReviewDecision, request: Request):
    core.rate_limit("review:" + core.digest(body.token), 60, 900)
    with core.db() as conn:
        link = whatsapp.valid_review(conn, body.token, body.post_id)
        if not link:
            raise HTTPException(404, "This link has expired. Sign in to review your posts.")
        row = workflow.post_row(conn, link["business_id"], body.post_id, True)
        if body.decision == "change":
            if not body.reason.strip():
                raise HTTPException(422, "Say what should change.")
            workflow.queue_regeneration(conn, row, "caption", body.revision, link["user_id"], body.reason)
            return {"id": row["id"], "status": "generating"}
        updated = workflow.decide(conn, row, body.revision, body.decision, link["user_id"], body.reason, channel="link")
        return {"id": updated["id"], "status": updated["status"], "revision": updated["revision"]}


# ---------- media library and brand kit ----------

@router.get("/api/businesses/{bid}/media")
def list_media(bid: int, request: Request, kind: str = "library", archived: bool = False, before: int = 0):
    if kind not in {"library", "creative"}:
        raise HTTPException(422, "Unknown media type.")
    with core.db() as conn:
        core.tenant(conn, request, bid)
        rows = conn.execute(
            """SELECT id,kind,label,width,height,archived,used_count,created_at FROM media
               WHERE business_id=%s AND kind=%s AND archived=%s AND (%s=0 OR id<%s)
               AND NOT (metadata ? 'role') ORDER BY id DESC LIMIT %s""",
            (bid, kind, archived, before, before, PAGE + 1)).fetchall()
    return {"media": rows[:PAGE], "next": rows[PAGE - 1]["id"] if len(rows) > PAGE else None}


@router.put("/api/businesses/{bid}/media/{mid}")
def label_media(bid: int, mid: int, body: MediaLabel, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        row = conn.execute("UPDATE media SET label=%s,archived=%s WHERE business_id=%s AND id=%s AND kind='library' RETURNING id",
                           (body.label, body.archived, bid, mid)).fetchone()
        if not row:
            raise HTTPException(404, "Photo not found.")
        core.audit(conn, bid, "media.updated", actor["id"], media_id=mid, archived=body.archived)
    return {"ok": True}


@router.put("/api/businesses/{bid}/brand-kit")
def brand_kit(bid: int, body: BrandKit, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        conn.execute("UPDATE profiles SET brand_kit=%s WHERE business_id=%s", (Jsonb(body.model_dump()), bid))
        core.audit(conn, bid, "brand_kit.updated", actor["id"])
    return body.model_dump()


# ---------- WhatsApp ----------

@router.put("/api/businesses/{bid}/whatsapp")
def whatsapp_settings(bid: int, body: WhatsApp, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, owner=True)
        if body.whatsapp_alerts and not body.whatsapp:
            raise HTTPException(422, "Enter a WhatsApp number first.")
        conn.execute("UPDATE businesses SET whatsapp=%s,whatsapp_alerts=%s WHERE id=%s",
                     (body.whatsapp, body.whatsapp_alerts, bid))
        core.audit(conn, bid, "whatsapp.updated", actor["id"], alerts=body.whatsapp_alerts)
    return {"ok": True}


@router.post("/api/businesses/{bid}/whatsapp/review")
def send_review_link(bid: int, request: Request):
    """Send the drafts waiting now to the owner's WhatsApp."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        core.rate_limit(f"whatsapp:{bid}", 10, 3600)
        waiting = conn.execute("""SELECT count(*) FROM posts WHERE business_id=%s AND status='awaiting_approval'
                                  AND deleted_at IS NULL""", (bid,)).fetchone()["count"]
        if not waiting:
            raise HTTPException(409, "No drafts are waiting for approval.")
        if not whatsapp.drafts_ready(conn, bid, waiting):
            raise HTTPException(422, "Add a WhatsApp number and turn WhatsApp alerts on in Settings.")
        core.audit(conn, bid, "whatsapp.review_sent", actor["id"])
    return {"ok": True, "sandbox": not whatsapp.configured()}


@router.get("/api/admin/outbox")
def outbox(request: Request):
    with core.db() as conn:
        core.require_admin(conn, request)
        return conn.execute(
            """SELECT o.id,o.business_id,b.name AS business,o.recipient,o.body,o.state,o.attempts,o.error,o.created_at,o.sent_at
               FROM outbox o JOIN businesses b ON b.id=o.business_id ORDER BY o.id DESC LIMIT 100""").fetchall()


# ---------- monthly report ----------

@router.get("/api/businesses/{bid}/report")
def monthly_report(bid: int, request: Request, month: str = ""):
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
        raise HTTPException(422, "Choose a month as YYYY-MM.")
    with core.db() as conn:
        row, actor = core.tenant(conn, request, bid, feature="analytics")
        core.rate_limit(f"report:{actor['id']}", 20, 3600)
        try:
            document, _ = report.pdf(conn, bid, month)
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
    name = re.sub(r"[^A-Za-z0-9]+", "-", row["name"]).strip("-")[:40] or "report"
    return Response(document, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}-{month}.pdf"'})


# ---------- Meta webhooks ----------

@router.get("/api/webhooks/meta")
def verify_webhook(request: Request):
    """Meta calls this once when the webhook is set up in the app dashboard."""
    params = request.query_params
    expected = os.getenv("META_WEBHOOK_VERIFY_TOKEN", "")
    if not expected or params.get("hub.mode") != "subscribe" or not secrets.compare_digest(params.get("hub.verify_token", ""), expected):
        raise HTTPException(403, "Verification failed.")
    return PlainTextResponse(params.get("hub.challenge", ""))


@router.post("/api/webhooks/meta")
async def meta_webhook(request: Request):
    """New comments and messages. The payload only triggers an immediate sync of that client;
    the content itself is fetched through the normal, permission-checked API calls."""
    secret = os.getenv("META_APP_SECRET", "")
    body = await request.body()
    signature = request.headers.get("x-hub-signature-256", "")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not secret or not secrets.compare_digest(signature, expected):
        raise HTTPException(403, "Signature check failed.")
    try:
        entries = json.loads(body).get("entry", [])
        targets = {str(entry["id"]) for entry in entries if isinstance(entry, dict) and "id" in entry}
    except (ValueError, AttributeError):
        raise HTTPException(422, "Unreadable payload.")
    if targets:
        with core.db() as conn:
            conn.execute(
                """UPDATE growth_state SET sync_requested_at=now() WHERE business_id IN (
                     SELECT business_id FROM accounts WHERE external_id=ANY(%s) AND status='connected')""",
                (sorted(targets)[:100],))
    return {"ok": True}

