"""Routes for bulk approval, the calendar, review links, the media library, brand kit, WhatsApp,
monthly reports, job cancelling and Meta webhooks."""

import base64
import binascii
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from psycopg.types.json import Jsonb

from . import core, creative as design, cutout, media, quality, report, themes, whatsapp, workflow
from .schemas import (AIConfig, BrandKit, BulkDecision, ImportRequest, MediaLabel, PosterCopy, PosterEdit, PosterTemplate, Reschedule,
                      ReviewDecision, Revision, WhatsApp)
from .social import MAX_IMAGES

router = APIRouter()
PAGE = 50


# ---------- importing past posts ----------

@router.post("/api/businesses/{bid}/accounts/{aid}/import")
def request_import(bid: int, aid: int, body: ImportRequest, request: Request):
    """Queue an import of the account's past posts; the growth worker runs it and sends a notification."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid, owner=True)
        row = conn.execute("""SELECT platform,external_id,import_requested_at,imported_at FROM accounts
                              WHERE id=%s AND business_id=%s AND status='connected'""", (aid, bid)).fetchone()
        if not row:
            raise HTTPException(404, "Connect the account first.")
        if row["platform"] not in {"facebook", "instagram", "linkedin"}:
            raise HTTPException(422, "Past posts can be imported from Facebook, Instagram and LinkedIn.")
        if row["platform"] == "linkedin" and not row["external_id"].startswith("urn:li:organization:"):
            raise HTTPException(422, "LinkedIn shares post history for organization pages only, not personal profiles.")
        if row["import_requested_at"] and (not row["imported_at"] or row["imported_at"] < row["import_requested_at"]):
            raise HTTPException(409, "An import is already running for this account.")
        conn.execute("UPDATE accounts SET import_requested_at=now(),import_months=%s WHERE id=%s", (body.months, aid))
        core.audit(conn, bid, "posts.import_requested", actor["id"], account_id=aid, months=body.months)
    return {"ok": True}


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


def poster_source(conn, bid, row):
    """The brand, brand kit and image size behind a post's poster, if its images were made by the app."""
    creative = row["creative"]
    pages = 1 + len(creative.get("slides") or [])
    made = conn.execute("SELECT count(*) FROM media WHERE business_id=%s AND id=ANY(%s) AND metadata ? 'creative'",
                        (bid, row["media_ids"])).fetchone()["count"]
    if not creative.get("artwork_id") or len(row["media_ids"]) != pages or made != pages:
        raise HTTPException(409, "Only posters made by the app can be edited here. Regenerate the image first.")
    brand = conn.execute("""SELECT p.details,p.brand_kit,p.logo_id,p.reference_id,c.settings FROM profiles p
                            JOIN ai_configs c ON c.business_id=p.business_id WHERE p.business_id=%s""", (bid,)).fetchone()
    cfg = AIConfig.model_validate(brand["settings"])
    return brand, BrandKit.model_validate(brand["brand_kit"] or {}), design.poster_size(row["platform"], (cfg.width, cfg.height))


@router.get("/api/businesses/{bid}/posts/{pid}/poster")
def get_poster(bid: int, pid: int, request: Request):
    """The poster as separate parts, for the poster editor."""
    with core.db() as conn:
        core.tenant(conn, request, bid)
        row = workflow.post_row(conn, bid, pid)
        brand, kit, size = poster_source(conn, bid, row)
    profile, pages = design.poster_pages(brand["details"], dict(row["creative"], topic=row["topic"]), kit)
    total = len(pages)
    changes = row["creative"].get("design") or {}
    return {"revision": row["revision"], "width": size[0], "height": size[1], "logo_id": changes.get("logo_id"),
            "brand_logo_id": brand["logo_id"], "art_id": row["creative"]["artwork_id"], "name": changes.get("name"), "contact": changes.get("contact"),
            "pages": [design.poster_layout(profile, page, font=kit.font, counter=f"{number}/{total}" if total > 1 else "")
                      for number, page in enumerate(pages, 1)]}


def poster_assets(conn, bid, creative, brand):
    """The pictures a poster is made of: the main one, the logo, and any added in the editor."""
    logo_id = (creative.get("design") or {}).get("logo_id") or brand["logo_id"]
    artwork, logo = (media.decode_image(media.media_file(conn, bid, mid).read_bytes()) if mid else None
                     for mid in (creative["artwork_id"], logo_id))
    return artwork, logo, media.poster_images(conn, bid, creative)


def compose_poster(brand, kit, creative, size, assets):
    """Every image of a poster. A few seconds each, so don't hold a database connection meanwhile."""
    artwork, logo, images = assets
    profile, pages = design.poster_pages(brand["details"], creative, kit)
    total = len(pages)
    return [design.compose(profile, page, size, artwork, logo, font=kit.font, images=images, counter=f"{number}/{total}" if total > 1 else "")
            for number, page in enumerate(pages, 1)]


def store_poster(conn, bid, creative, brand, images):
    logo_id = (creative.get("design") or {}).get("logo_id") or brand["logo_id"]
    return [media.write_media(conn, bid, "creative", image, {"engine": "editor", "artwork": "saved", "slide": number,
                                                             "logo_id": logo_id, "creative": creative})["id"]
            for number, image in enumerate(images, 1)]


@router.put("/api/businesses/{bid}/posts/{pid}/poster")
def save_poster(bid: int, pid: int, body: PosterEdit, request: Request):
    """Render the poster again with the editor's text, colours and positions, and any picture or logo swapped in."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        core.rate_limit(f"poster:{actor['id']}", 60, 3600)
        row = workflow.post_row(conn, bid, pid)
        workflow.assert_revision(row, body.revision)
        brand, kit, size = poster_source(conn, bid, row)
        creative = dict(row["creative"], topic=row["topic"])
        slides = creative.get("slides") or []
        if len(body.pages) != len(slides) + 1:
            raise HTTPException(422, "The number of images changed. Close the editor and open it again.")
        creative["artwork_id"] = body.art_id or creative["artwork_id"]
        creative.update(headline=body.pages[0].headline, supporting_text=body.pages[0].support, call_to_action=body.cta)
        if slides:
            creative["slides"] = [{"headline": page.headline, "text": page.support} for page in body.pages[1:]]
        creative["direction"] = body.direction or design.poster_layout(brand["details"], creative)["direction"]
        creative["design"] = {"direction": creative["direction"], "own_cta": True, "name": body.name, "contact": body.contact,
                              "logo_id": body.logo_id, "style": body.design.model_dump(exclude_none=True)}
        assets = poster_assets(conn, bid, creative, brand)
    creative["checks"] = quality.check(brand["details"], row["platform"], row["caption"], row["hashtags"], creative)
    try:
        posters = compose_poster(brand, kit, creative, size, assets)
    except media.ImageServiceError as exc:
        raise HTTPException(422, str(exc)) from exc
    with core.db() as conn:
        row = workflow.post_row(conn, bid, pid, True)
        workflow.assert_revision(row, body.revision)
        return workflow.save_poster(conn, row, creative, store_poster(conn, bid, creative, brand, posters), actor["id"])


@router.post("/api/businesses/{bid}/posts/{pid}/poster/copy")
def copy_poster(bid: int, pid: int, body: PosterCopy, request: Request):
    """The same post and poster for other platforms, each as a new draft with its image in that platform's shape."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        core.rate_limit(f"poster:{actor['id']}", 60, 3600)
        row = workflow.post_row(conn, bid, pid)
        if row["revision"] != body.revision:
            raise HTTPException(409, "The post changed. Refresh it before copying.")
        brand, kit, size = poster_source(conn, bid, row)
        assets = poster_assets(conn, bid, row["creative"], brand)
    cfg = AIConfig.model_validate(brand["settings"])
    wide = lambda shape: shape[0] >= shape[1] * 1.2
    made, skipped = [], []
    for platform in dict.fromkeys(body.platforms):
        if platform == row["platform"]:
            continue
        creative = dict(row["creative"], topic=row["topic"])
        target = design.poster_size(platform, (cfg.width, cfg.height))
        if MAX_IMAGES[platform] == 1:
            creative.pop("slides", None)
        elif creative.get("slides"):
            creative["slides"] = creative["slides"][:MAX_IMAGES[platform] - 1]
        changes = creative.get("design")
        if changes and changes.get("style"):
            creative["design"] = {**changes, "style": design.restyle(changes["style"], wide(size) != wide(target))}
        hashtags = row["hashtags"][:quality.HASHTAG_LIMITS[platform]]
        creative["checks"] = quality.check(brand["details"], platform, row["caption"], hashtags, creative)
        try:
            posters = compose_poster(brand, kit, creative, target, assets)
        except media.ImageServiceError as exc:
            skipped.append({"platform": platform, "reason": str(exc)})
            continue
        with core.db() as conn:
            core.tenant(conn, request, bid)
            account = conn.execute("""SELECT id FROM accounts WHERE business_id=%s AND platform=%s AND is_default
                                      AND status='connected'""", (bid, platform)).fetchone()
            when = row["scheduled_at"] if row["scheduled_at"] and row["scheduled_at"] > core.utcnow() else None
            post = conn.execute(
                """INSERT INTO posts(business_id,idea_id,platform,topic,category,caption,hashtags,creative,media_ids,scheduled_at,account_id)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (bid, row["idea_id"], platform, row["topic"], row["category"], row["caption"], hashtags, Jsonb(creative),
                 store_poster(conn, bid, creative, brand, posters), when, account["id"] if account else None)).fetchone()
            core.audit(conn, bid, "post.copied", actor["id"], post["id"], source=pid, platform=platform)
        made.append({"id": post["id"], "platform": platform})
    return {"made": made, "skipped": skipped}


@router.get("/api/businesses/{bid}/posts/{pid}/poster/versions")
def poster_versions(bid: int, pid: int, request: Request):
    """The posters this post had before, newest first."""
    with core.db() as conn:
        core.tenant(conn, request, bid)
        row = workflow.post_row(conn, bid, pid)
        return conn.execute("""SELECT id,media_ids,created_at FROM poster_versions WHERE business_id=%s AND post_id=%s
                               AND media_ids<>%s::bigint[] ORDER BY created_at DESC,id DESC""", (bid, pid, row["media_ids"])).fetchall()


@router.post("/api/businesses/{bid}/posts/{pid}/poster/versions/{vid}")
def restore_poster(bid: int, pid: int, vid: int, body: Revision, request: Request):
    """Go back to an earlier poster. The current one becomes an earlier one, so this can be undone too."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        row = workflow.post_row(conn, bid, pid, True)
        workflow.assert_revision(row, body.revision)
        version = conn.execute("SELECT * FROM poster_versions WHERE business_id=%s AND post_id=%s AND id=%s", (bid, pid, vid)).fetchone()
        if not version:
            raise HTTPException(404, "That poster is no longer kept.")
        profile = conn.execute("SELECT details FROM profiles WHERE business_id=%s", (bid,)).fetchone()["details"]
        creative = dict(version["creative"])
        creative["checks"] = quality.check(profile, row["platform"], row["caption"], row["hashtags"], creative)
        return workflow.save_poster(conn, row, creative, version["media_ids"], actor["id"], "post.poster_restored")


@router.get("/api/businesses/{bid}/poster-templates")
def poster_templates(bid: int, request: Request):
    with core.db() as conn:
        core.tenant(conn, request, bid)
        return conn.execute("""SELECT id,name,direction,logo_id,design FROM poster_templates WHERE business_id=%s
                               ORDER BY lower(name)""", (bid,)).fetchall()


@router.post("/api/businesses/{bid}/poster-templates", status_code=201)
def save_template(bid: int, body: PosterTemplate, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        style = body.design.model_dump(exclude_none=True)
        for mid in filter(None, [body.logo_id, *(image.media_id for image in body.design.images)]):
            media.media_file(conn, bid, mid)
        if conn.execute("SELECT count(*) FROM poster_templates WHERE business_id=%s AND name<>%s", (bid, body.name)).fetchone()["count"] >= 50:
            raise HTTPException(422, "You can keep up to 50 templates. Delete one first.")
        row = conn.execute(
            """INSERT INTO poster_templates(business_id,name,direction,logo_id,design) VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (business_id,name) DO UPDATE SET direction=excluded.direction,logo_id=excluded.logo_id,
                 design=excluded.design,updated_at=now() RETURNING id,name,direction,logo_id,design""",
            (bid, body.name, body.direction, body.logo_id, Jsonb(style))).fetchone()
        core.audit(conn, bid, "poster_template.saved", actor["id"], name=body.name)
        return row


@router.delete("/api/businesses/{bid}/poster-templates/{tid}")
def delete_template(bid: int, tid: int, request: Request):
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        row = conn.execute("DELETE FROM poster_templates WHERE business_id=%s AND id=%s RETURNING name", (bid, tid)).fetchone()
        if not row:
            raise HTTPException(404, "Template not found.")
        core.audit(conn, bid, "poster_template.deleted", actor["id"], name=row["name"])
    return {"ok": True}


@router.post("/api/businesses/{bid}/media/{mid}/cutout", status_code=201)
def cut_out(bid: int, mid: int, request: Request, crop: bool = True):
    """A copy of a picture without its background. The original stays."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        core.rate_limit(f"cutout:{actor['id']}", 40, 3600)
        image = media.decode_image(media.media_file(conn, bid, mid).read_bytes())
    try:
        image = cutout.remove_background(image, crop)
    except media.ImageServiceError as exc:
        raise HTTPException(422, str(exc)) from exc
    with core.db() as conn:
        core.tenant(conn, request, bid)
        # Stored like a logo: a PNG, which keeps the see-through parts.
        return media.write_media(conn, bid, "logo", image, {"engine": "cutout", "source": mid})


@router.post("/api/businesses/{bid}/jobs/{jid}/cancel")
def cancel_job(bid: int, jid: int, request: Request):
    """Stop a queued or running generation. A running plan stops after the draft it is working on."""
    with core.db() as conn:
        _, actor = core.tenant(conn, request, bid)
        job = conn.execute(
            """UPDATE generation_jobs SET state='cancelled',error='Cancelled.' WHERE id=%s AND business_id=%s
               AND state IN ('queued','running','drawing') RETURNING id,post_id,revision""", (jid, bid)).fetchone()
        if not job:
            raise HTTPException(409, "This generation has already finished.")
        # Drafts already written keep their text and wait for a picture to be uploaded or regenerated.
        conn.execute("""UPDATE posts SET status='awaiting_approval',
                        creative=(creative - 'needs_art' - 'art_attempts') || '{"image_error":"Cancelled before the picture was made."}'
                        WHERE job_id=%s AND business_id=%s AND status='generating' AND creative ? 'needs_art'
                        AND id IS DISTINCT FROM %s""", (jid, bid, job["post_id"]))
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
        themes.check(conn, body.theme)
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



# ---------- Meta deauthorize and data deletion ----------

def signed_request(raw):
    """Decode Meta's signed_request (base64url signature, a dot, base64url JSON) after checking its HMAC."""
    secret = os.getenv("META_APP_SECRET", "")
    try:
        signature, payload = raw.split(".", 1)
        decode = lambda part: base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
        expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()
        if not secret or not hmac.compare_digest(decode(signature), expected):
            raise HTTPException(403, "Signature check failed.")
        data = json.loads(decode(payload))
    except (ValueError, binascii.Error):
        raise HTTPException(422, "Unreadable signed request.")
    if data.get("algorithm", "").upper() != "HMAC-SHA256" or not str(data.get("user_id", "")):
        raise HTTPException(422, "Unreadable signed request.")
    return str(data["user_id"])


def forget_meta_user(user_id, kind):
    """Disconnect every Page and Instagram account the user connected and remove their tokens."""
    code = secrets.token_hex(8)
    with core.db() as conn:
        rows = conn.execute(
            """UPDATE accounts SET token=NULL,refresh_token=NULL,is_default=false,status='disconnected',meta_user_id=''
               WHERE meta_user_id=%s RETURNING id,business_id,label""", (user_id,)).fetchall()
        for row in rows:
            core.notify(conn, row["business_id"], "account_expired",
                        f"{row['label']} was disconnected because the Facebook user who connected it removed the app. "
                        "Reconnect it in Social accounts to keep posting.")
            core.audit(conn, row["business_id"], "account.meta_" + kind, None, account_id=row["id"])
        conn.execute("""INSERT INTO data_deletions(code,meta_user_id,kind,accounts,completed_at)
                        VALUES (%s,%s,%s,%s,now())""", (code, user_id, kind, len(rows)))
    return code


async def form_field(request, name):
    fields = parse_qs((await request.body()).decode("utf-8", "replace"))
    return (fields.get(name) or [""])[0]


@router.post("/api/webhooks/meta/deauthorize")
async def meta_deauthorize(request: Request):
    """Meta calls this when someone removes the app from their Facebook account."""
    forget_meta_user(signed_request(await form_field(request, "signed_request")), "deauthorize")
    return {"ok": True}


@router.post("/api/webhooks/meta/data-deletion")
async def meta_data_deletion(request: Request):
    """Meta's data deletion callback: remove the user's data and return where they can check the result."""
    code = forget_meta_user(signed_request(await form_field(request, "signed_request")), "deletion")
    return {"url": f"{core.ORIGIN}/api/webhooks/meta/deletion/{code}", "confirmation_code": code}


@router.get("/api/webhooks/meta/deletion/{code}")
def deletion_status(code: str):
    with core.db() as conn:
        row = conn.execute("SELECT * FROM data_deletions WHERE code=%s", (code,)).fetchone()
    if not row:
        raise HTTPException(404, "No deletion request has this code.")
    contact = os.getenv("SUPPORT_EMAIL", "")
    body = (f"<h1>Data deletion request {html.escape(code)}</h1>"
            f"<p>Received {row['created_at']:%d %B %Y}. "
            + (f"Completed {row['completed_at']:%d %B %Y}. " if row["completed_at"] else "In progress. ")
            + f"We removed the access to {row['accounts']} Facebook Page or Instagram account connection"
            f"{'' if row['accounts'] == 1 else 's'} linked to your Facebook login and deleted the stored access tokens.</p>"
            "<p>Posts a business published on its own Page stay on that Page; the business can remove them there.</p>"
            + (f"<p>Questions: <a href=\"mailto:{html.escape(contact)}\">{html.escape(contact)}</a></p>" if contact else ""))
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                        f"<title>Data deletion</title><body style='font:16px/1.5 system-ui;max-width:640px;margin:40px auto;padding:0 16px'>{body}")
