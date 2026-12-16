import argparse
import logging
import os
import random
import time
from collections import Counter
from datetime import timedelta

import httpx
from psycopg.types.json import Jsonb

from . import core, creative as design, growth, media, quality, social, whatsapp
from .ai import GenerationError, Ollama, engine, fingerprint, next_run, similar_topics, slots
from .schemas import AIConfig, BrandKit
from .workflow import snapshot

log = logging.getLogger("postroom.worker")
GEN_LOCK = 292231
MAX_ATTEMPTS = 3
PUB_LOCK = 292232


def experiment_count(count, guidance):
    """About one post in five ignores the learned guidance, so weaker post types can recover."""
    return max(1, round(count / 5)) if guidance.strip() and count >= 3 else 0


def schedule_due(now=None):
    now = now or core.utcnow()
    with core.db() as conn:
        rows = conn.execute(
            """SELECT c.*,b.timezone FROM ai_configs c JOIN businesses b ON b.id=c.business_id
               WHERE next_run_at<=%s AND b.status='active' FOR UPDATE OF c SKIP LOCKED""",(now,)
        ).fetchall()
        for row in rows:
            cfg = AIConfig.model_validate(row["settings"])
            conn.execute(
                """INSERT INTO generation_jobs(business_id,mode,source,count)
                   VALUES (%s,'plan','recurring',%s) ON CONFLICT DO NOTHING""",(row["business_id"],cfg.batch_size)
            )
            conn.execute("UPDATE ai_configs SET next_run_at=%s WHERE business_id=%s",
                         (next_run(cfg,row["timezone"],now),row["business_id"]))
        conn.execute("DELETE FROM oauth_states WHERE expires_at<now()")
        conn.execute("DELETE FROM oauth_choices WHERE expires_at<now()")
        conn.execute("DELETE FROM sessions WHERE expires_at<now()")
        conn.execute("DELETE FROM request_limits WHERE until_at<now()")
    return len(rows)


def load_brand(conn, business_id):
    brand = conn.execute(
        """SELECT p.*, b.timezone,c.settings FROM profiles p
           JOIN businesses b ON b.id=p.business_id JOIN ai_configs c ON c.business_id=p.business_id
           WHERE p.business_id=%s""",(business_id,)
    ).fetchone()
    if not brand:
        raise GenerationError("Complete the business profile before generating.")
    return brand


def library_photo(conn, business_id, choice):
    """The least used photo from the client's library, when the brand kit asks for library artwork."""
    if choice == "ai" or (choice == "mixed" and random.random() < .5):
        return None
    return conn.execute(
        """UPDATE media SET used_count=used_count+1 WHERE id=(
             SELECT id FROM media WHERE business_id=%s AND kind='library' AND NOT archived
             ORDER BY used_count,random() LIMIT 1) RETURNING id""",(business_id,)).fetchone()


def render_set(brand, creative, platform=None):
    """The poster images for a post: one, or a cover and one per slide for a carousel.
    The artwork is drawn once and saved, so slides share it and a text-only rewrite can reuse it."""
    cfg = AIConfig.model_validate(brand["settings"])
    kit = BrandKit.model_validate(brand.get("brand_kit") or {})
    business_id = brand["business_id"]
    with core.db() as conn:
        assets = [media.decode_image(media.media_file(conn,business_id,identifier).read_bytes())
                  if identifier else None for identifier in (brand["logo_id"],brand["reference_id"])]
        saved = creative.get("artwork_id")
        artwork = (media.decode_image(media.media_file(conn,business_id,saved).read_bytes())
                   if saved and conn.execute("SELECT 1 FROM media WHERE business_id=%s AND id=%s",(business_id,saved)).fetchone()
                   else None)
        photo = None if artwork else library_photo(conn,business_id,kit.artwork)
        if photo:
            artwork = media.decode_image(media.media_file(conn,business_id,photo["id"]).read_bytes())
    logo, reference = assets
    creative["direction"] = design.choose_direction(brand["details"],creative["topic"],creative.get("direction"))
    source = "saved" if saved and artwork else "library" if photo else cfg.image_mode
    if artwork is None:
        artwork = reference
        if cfg.image_mode in {"comfyui","claude"}:
            if cfg.image_mode == "comfyui" and cfg.text_engine == "ollama":
                Ollama(cfg).release()  # free the GPU for the image model
            try:
                artwork = design.generate_art(brand["details"],creative,cfg,reference)
            except httpx.HTTPError as exc:
                raise media.ImageServiceError("ComfyUI artwork generation failed. Check the service and the image model files.") from exc
        if artwork is not None and not isinstance(artwork,str):
            with core.db() as conn:
                creative["artwork_id"] = media.write_media(conn,business_id,"creative",artwork,{"role":"artwork"})["id"]
    if photo:
        creative["artwork_id"] = photo["id"]
    profile = dict(brand["details"])
    if not kit.show_contact:
        profile["contact"] = profile["website"] = ""
    brief = dict(creative)
    if kit.default_cta:
        brief["call_to_action"] = kit.default_cta
    size = design.poster_size(platform,(cfg.width,cfg.height))
    slides = creative.get("slides") or []
    total = len(slides) + 1
    pages = [brief] + [dict(brief,headline=slide["headline"],supporting_text=slide.get("text",""),
                            call_to_action=brief.get("call_to_action","") if number == total else "")
                       for number,slide in enumerate(slides,2)]
    model = {"comfyui":cfg.image_model,"claude":cfg.claude_model}.get(cfg.image_mode)
    metadata = {"engine":cfg.image_mode,"model":model,"artwork":source,
                "reference_id":brand["reference_id"],"logo_id":brand["logo_id"],"creative":creative,
                "brand":{"name":brand["details"]["name"],"primary":brand["details"]["primary"],"secondary":brand["details"]["secondary"]}}
    return [(design.compose(profile,page,size,artwork,logo,font=kit.font,counter=f"{number}/{total}" if slides else ""),
             dict(metadata,slide=number)) for number,page in enumerate(pages,1)]


def render(brand, creative, platform=None):
    return render_set(brand,creative,platform)[0]


def plan(job, brand, model):
    business_id = job["business_id"]
    with core.db() as conn:
        recent = conn.execute("SELECT title FROM topics WHERE business_id=%s ORDER BY id DESC LIMIT 80",
                              (business_id,)).fetchall()
        occupied = conn.execute(
            """SELECT scheduled_at FROM posts WHERE business_id=%s AND scheduled_at>now() AND deleted_at IS NULL
               AND status<>'rejected'""",(business_id,)
        ).fetchall()
        guidance = growth.active_guidance(conn,business_id)
    excluded = [row["title"] for row in recent[:22]]
    trials = experiment_count(job["count"],guidance)
    ideas = model.strategy(brand["details"],excluded,job["count"],job["days"],guidance=guidance,experiments=trials)
    experiments = {idea.topic for idea in ideas.ideas[len(ideas.ideas)-trials:]} if trials else set()
    used_titles = [row["title"] for row in recent]
    unique = []

    def collect(candidates):
        for idea in candidates:
            if idea.category=="Testimonials" and not brand["details"].get("verified_claims"):
                continue
            if not fingerprint(idea.topic) or any(similar_topics(idea.topic,title) for title in used_titles):
                continue
            used_titles.append(idea.topic)
            unique.append(idea)

    collect(ideas.ideas)
    remaining = job["count"] - len(unique)
    if remaining > 0:
        try:
            replacement = model.strategy(brand["details"],excluded + [idea.topic for idea in ideas.ideas],
                                         remaining,job["days"],guidance=guidance)
            collect(replacement.ideas)
        except GenerationError:
            if not unique:
                raise
    unique = unique[:job["count"]]
    if not unique:
        raise GenerationError("No fresh topics were generated. Try again or broaden the business offerings.")
    cfg = AIConfig.model_validate(brand["settings"])
    platforms = brand["details"]["platforms"]
    def carousel(index, platform):
        return bool(cfg.carousel_every) and (index + 1) % cfg.carousel_every == 0 and platform != "google_business"

    copies = [
        (idea, platform, model.draft(brand["details"],idea.model_dump(),platform,
                                     guidance="" if idea.topic in experiments else guidance,
                                     carousel=carousel(index,platform)))
        for index, idea in enumerate(unique) for platform in [platforms[index % len(platforms)]]
    ]
    dates = slots(len(copies),job["days"],brand["timezone"],{x["scheduled_at"] for x in occupied})
    with core.db() as conn:
        conn.execute("UPDATE profiles SET strategy=%s WHERE business_id=%s",
                     (Jsonb(ideas.model_dump(exclude={"ideas"}) | {"model":cfg.model}),business_id))
    count = image_errors = 0
    directions = Counter()
    # Each draft is saved as soon as its artwork is ready, so the client sees drafts arrive one by one
    # and a cancelled or failed plan keeps what was already made.
    for (idea,platform,copy),scheduled_at in zip(copies,dates):
        if cancelled(job["id"]):
            break
        creative = copy.model_dump(exclude={"caption","hashtags"}) | {"topic":idea.topic}
        if idea.topic in experiments:
            creative["experiment"] = True
        direction = design.choose_direction(brand["details"],idea.topic,copy.direction,directions)
        directions[direction] += 1
        creative["direction"] = direction
        hashtags = [] if platform == "google_business" else copy.hashtags
        creative["checks"] = quality.check(brand["details"],platform,copy.caption,hashtags,creative)
        image_result = []
        try:
            image_result = render_set(brand,creative,platform)
        except (media.ImageServiceError, OSError, ValueError) as exc:
            log.warning("Artwork generation failed for business %s: %s",business_id,str(exc))
            image_errors += 1
            creative["image_error"] = str(exc)
        with core.db() as conn:
            topic = conn.execute(
                """INSERT INTO topics(business_id,title,category,fingerprint) VALUES (%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING id""",
                (business_id,idea.topic,idea.category,fingerprint(idea.topic))
            ).fetchone()
            if not topic:
                continue
            idea_row = conn.execute("INSERT INTO ideas(business_id,topic_id,angle) VALUES (%s,%s,%s) RETURNING id",
                                    (business_id,topic["id"],idea.angle)).fetchone()
            images = [media.write_media(conn,business_id,"creative",*item)["id"] for item in image_result]
            account = conn.execute(
                "SELECT id FROM accounts WHERE business_id=%s AND platform=%s AND is_default AND status='connected'",
                (business_id,platform)
            ).fetchone()
            conn.execute(
                """INSERT INTO posts(business_id,idea_id,platform,topic,category,caption,hashtags,creative,media_ids,
                   scheduled_at,account_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (business_id,idea_row["id"],platform,idea.topic,idea.category,copy.caption,hashtags,Jsonb(creative),
                 images,scheduled_at,account["id"] if account else None)
            )
            conn.execute("UPDATE generation_jobs SET done_count=done_count+1 WHERE id=%s",(job["id"],))
            count += 1
    with core.db() as conn:
        core.audit(conn,business_id,"generation.completed",count=count,source=job["source"],model=cfg.model)
        if count:
            core.notify(conn,business_id,"drafts_ready",f"{count} new drafts are ready for approval.")
            whatsapp.drafts_ready(conn,business_id,count)
        if image_errors:
            core.notify(conn,business_id,"generation_failed",
                        f"{image_errors} creatives could not be generated. Open the drafts to retry or upload a creative.")
        conn.execute("UPDATE generation_jobs SET state='done' WHERE id=%s AND state='running'",(job["id"],))


def cancelled(job_id):
    with core.db() as conn:
        return conn.execute("SELECT state FROM generation_jobs WHERE id=%s",(job_id,)).fetchone()["state"] == "cancelled"


def regenerate(job, brand, model):
    """Redo the image, or rewrite the copy. A rewrite with instructions, or a change to a carousel,
    also redraws the posters with the new text (keeping the artwork when it was saved)."""
    with core.db() as conn:
        post = conn.execute("SELECT * FROM posts WHERE business_id=%s AND id=%s",
                            (job["business_id"],job["post_id"])).fetchone()
        guidance = growth.active_guidance(conn,job["business_id"])
    creative = dict(post["creative"],topic=post["topic"])
    caption, hashtags = post["caption"], post["hashtags"]
    images = None
    if job["mode"]=="image":
        creative.pop("artwork_id",None)  # a new image means new artwork
        images = render_set(brand,creative,post["platform"])
    else:
        idea = {"topic":post["topic"],"category":post["category"],"angle":"Develop a fresh take on the current topic."}
        carousel = job["mode"] == "carousel" or bool(creative.get("slides"))
        previous = {"caption":post["caption"],"headline":creative.get("headline",""),
                    "slides":creative.get("slides",[])} if job["instructions"] else None
        copy = model.draft(brand["details"],idea,post["platform"],guidance=guidance,instructions=job["instructions"],
                           carousel=carousel,previous=previous)
        caption = copy.caption
        hashtags = [] if post["platform"] == "google_business" else copy.hashtags
        redraw = bool(job["instructions"]) or job["mode"] == "carousel" or not post["media_ids"]
        if redraw:
            creative.update(copy.model_dump(exclude={"caption","hashtags"}))
            if not carousel:
                creative.pop("slides",None)
            if post["media_ids"] or job["mode"] == "carousel":
                images = render_set(brand,creative,post["platform"])
    creative["checks"] = quality.check(brand["details"],post["platform"],caption,hashtags,creative)
    with core.db() as conn:
        media_ids = post["media_ids"]
        if images is not None:
            media_ids = [media.write_media(conn,job["business_id"],"creative",*item)["id"] for item in images]
            creative.pop("image_error",None)
        conn.execute(
            """UPDATE posts SET caption=%s,hashtags=%s,media_ids=%s,creative=%s,status='awaiting_approval',error=NULL
               WHERE id=%s AND revision=%s AND status='generating'""",
            (caption,hashtags,media_ids,Jsonb(creative),post["id"],job["revision"])
        )
        conn.execute("UPDATE generation_jobs SET state='done' WHERE id=%s AND state='running'",(job["id"],))
        core.audit(conn,job["business_id"],"post.regenerated",post_id=post["id"],mode=job["mode"],
                   instructions=job["instructions"] or None)
        core.notify(conn,job["business_id"],"drafts_ready",f"“{post['topic']}” is ready for another review.")
        whatsapp.drafts_ready(conn,job["business_id"],1)


def generate_once():
    # The session-level lock spans both model calls and file composition across worker processes.
    with core.db() as guard:
        if not guard.execute("SELECT pg_try_advisory_lock(%s,hashtext(current_schema())) AS held",(GEN_LOCK,)).fetchone()["held"]:
            return False
        guard.commit()
        with core.db() as conn:
            # A job still marked running was interrupted by a crash or restart. Retry it a few times, then give up,
            # so a job that crashes the worker can't block the queue forever.
            conn.execute("""UPDATE generation_jobs SET state='failed',error='Generation stopped repeatedly. Try again or contact support.'
                            WHERE state='running' AND attempts>=%s""",(MAX_ATTEMPTS,))
            conn.execute("UPDATE generation_jobs SET state='queued',started_at=NULL WHERE state='running'")
            # Small regenerations go first; then clients take turns, starting with the one served least recently.
            job = conn.execute(
                """UPDATE generation_jobs SET state='running',started_at=now(),attempts=attempts+1 WHERE id=
                   (SELECT j.id FROM generation_jobs j WHERE j.state='queued' AND j.ready_at<=now()
                    AND j.business_id IN (SELECT id FROM businesses WHERE status='active')
                    ORDER BY (j.mode='plan'),
                             (SELECT max(g.started_at) FROM generation_jobs g WHERE g.business_id=j.business_id AND g.id<>j.id) NULLS FIRST,
                             j.id
                    LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *"""
            ).fetchone()
        if not job:
            return False
        cfg = None
        try:
            with core.db() as conn:
                brand = load_brand(conn,job["business_id"])
            cfg = AIConfig.model_validate(brand["settings"])
            model = engine(cfg)
            if job["mode"]=="plan":
                plan(job,brand,model)
            else:
                regenerate(job,brand,model)
        except Exception as exc:
            reason = str(exc) if isinstance(exc,(GenerationError,media.ImageServiceError)) else "Generation failed. See the worker log."
            if reason != str(exc):
                log.error("Generation job %s failed with %s",job["id"],type(exc).__name__)
            with core.db() as conn:
                conn.execute("UPDATE generation_jobs SET state='failed',error=%s WHERE id=%s AND state='running'",(reason,job["id"]))
                if job["post_id"]:
                    conn.execute(
                        "UPDATE posts SET status='awaiting_approval',error=%s WHERE id=%s AND revision=%s AND status='generating'",
                        (reason,job["post_id"],job["revision"])
                    )
                core.notify(conn,job["business_id"],"generation_failed",reason)
                core.audit(conn,job["business_id"],"generation.failed",post_id=job["post_id"],reason=reason)
        finally:
            if cfg and cfg.image_mode == "comfyui" and job["mode"] in {"image","plan"}:
                media.ComfyUI(cfg).release()
        return True


def finish_publication(conn, job, outcome, data, *, external_id=None, error=None, uncertain=False):
    state = {"published":"done","retry":"queued","failed":"failed"}[outcome]
    status = {"published":"published","retry":"scheduled","failed":"failed"}[outcome]
    wait = min(3600,30 * 2 ** job["attempt"])
    conn.execute(
        """UPDATE publication_jobs SET state=%s,started_at=NULL,
           run_at=CASE WHEN %s='queued' THEN now()+make_interval(secs=>%s) ELSE run_at END WHERE post_id=%s""",
        (state,state,wait,job["post_id"])
    )
    conn.execute(
        """UPDATE posts SET status=%s,error=%s,uncertain=%s,external_id=%s,
           published_at=CASE WHEN %s='published' THEN now() ELSE published_at END WHERE id=%s""",
        (status,error,uncertain,external_id,status,job["post_id"])
    )
    conn.execute(
        """INSERT INTO publication_logs(business_id,post_id,key,attempt,outcome,response)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (job["business_id"],job["post_id"],job["key"],job["attempt"],outcome,Jsonb(data))
    )
    core.audit(conn,job["business_id"],"publication." + outcome,post_id=job["post_id"],key=job["key"])
    if outcome != "retry":
        core.notify(conn,job["business_id"],outcome,
                    f"Post #{job['post_id']} was published." if outcome=="published" else f"Post #{job['post_id']}: {error}")


def publish_once():
    # One dispatcher owns the outbound side effect. A crash leaves an ambiguous attempt.
    with core.db() as guard:
        if not guard.execute("SELECT pg_try_advisory_lock(%s,hashtext(current_schema())) AS held",(PUB_LOCK,)).fetchone()["held"]:
            return False
        guard.commit()
        with core.db() as conn:
            for interrupted in conn.execute("SELECT * FROM publication_jobs WHERE state='running' FOR UPDATE").fetchall():
                reason = "Publishing was interrupted. Verify the post directly on the platform."
                finish_publication(conn,interrupted,"failed",{"error":reason},error=reason,uncertain=True)
            post = conn.execute(
                """SELECT p.* FROM publication_jobs j JOIN posts p ON p.id=j.post_id
                   WHERE j.state='queued' AND j.run_at<=now()
                     AND p.business_id IN (SELECT id FROM businesses WHERE status='active')
                   ORDER BY j.run_at LIMIT 1 FOR UPDATE OF p SKIP LOCKED"""
            ).fetchone()
            if not post:
                return False
            job = conn.execute("SELECT * FROM publication_jobs WHERE post_id=%s FOR UPDATE",(post["id"],)).fetchone()
            approved = conn.execute(
                "SELECT * FROM approvals WHERE post_id=%s AND business_id=%s ORDER BY id DESC LIMIT 1",
                (post["id"],post["business_id"])
            ).fetchone()
            if (post["deleted_at"] or post["status"] != "scheduled" or job["revision"] != post["revision"]
                or not approved or approved["decision"]!="approve" or approved["revision"]!=post["revision"]
                or approved["snapshot_hash"]!=snapshot(post)):
                conn.execute("UPDATE publication_jobs SET state='cancelled' WHERE post_id=%s",(job["post_id"],))
                core.audit(conn,job["business_id"],"publication.blocked",post_id=post["id"])
                if post["status"] == "scheduled":
                    conn.execute("UPDATE posts SET status='awaiting_approval' WHERE id=%s",(post["id"],))
                return True
            account = conn.execute(
                "SELECT * FROM accounts WHERE id=%s AND business_id=%s AND platform=%s FOR SHARE",
                (post["account_id"],post["business_id"],post["platform"])
            ).fetchone()
            if not account or account["status"]!="connected" or not account["token"]:
                reason = "The selected social account needs to be reconnected."
                finish_publication(conn,job,"failed",{"error":reason},error=reason)
                return True
            conn.execute("UPDATE posts SET status='publishing' WHERE id=%s",(post["id"],))
            job = conn.execute(
                """UPDATE publication_jobs SET state='running',started_at=now(),attempt=attempt+1
                   WHERE post_id=%s RETURNING *""",(post["id"],)
            ).fetchone()
        try:
            token, renewed = social.refreshed(account)
            if renewed:
                with core.db() as conn:
                    access, refresh, expires = renewed
                    conn.execute("UPDATE accounts SET token=%s,refresh_token=%s,expires_at=%s WHERE id=%s",
                                 (core.cipher().encrypt(access.encode()).decode(),core.cipher().encrypt(refresh.encode()).decode(),
                                  expires,account["id"]))
            external_id, response = social.publish(post, account, token)
        except Exception as exc:
            recognized = isinstance(exc,social.SocialError)
            error = str(exc) if recognized else "Publication could not be confirmed. Check the connected platform."
            retry = recognized and exc.retryable and not exc.uncertain and job["attempt"] < 4
            uncertain = exc.uncertain if recognized else True
            with core.db() as conn:
                if recognized and exc.expired:
                    conn.execute("UPDATE accounts SET status='expired' WHERE id=%s AND status='connected'",(account["id"],))
                    core.notify(conn,post["business_id"],"account_expired",f"Reconnect {account['label']} to resume publishing.")
                finish_publication(conn,job,"retry" if retry else "failed",{"error":error},error=error,uncertain=uncertain)
        else:
            with core.db() as conn:
                finish_publication(conn,job,"published",response,external_id=external_id)
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=["scheduler","generation","publication","growth"])
    args = parser.parse_args()
    core.validate_runtime()
    logging.basicConfig(level=logging.INFO)
    # The publication worker also sends WhatsApp messages: both are outbound sends that must not repeat.
    if args.mode == "publication":
        whatsapp.recover()
    worker = {"scheduler":schedule_due,"generation":generate_once,"growth":growth.tick,
              "publication":lambda: publish_once() | whatsapp.send_once()}[args.mode]
    beat = 0.0
    while True:
        try:
            busy = worker()
        except Exception as exc:
            log.error("%s tick failed with %s",args.mode,type(exc).__name__)
            busy = False
        if time.monotonic() - beat > 30:
            try:
                core.heartbeat(args.mode)
                beat = time.monotonic()
            except Exception as exc:
                log.error("%s heartbeat failed with %s",args.mode,type(exc).__name__)
        time.sleep(.2 if busy else float(os.getenv("WORKER_POLL_SECONDS","3")))


if __name__=="__main__":
    main()
