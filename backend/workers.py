import argparse
import logging
import os
import time
from collections import Counter
from datetime import timedelta

import httpx
from psycopg.types.json import Jsonb

from . import core, creative as design, growth, media, social
from .ai import GenerationError, Ollama, engine, fingerprint, next_run, similar_topics, slots
from .schemas import AIConfig
from .workflow import snapshot

log = logging.getLogger("postroom.worker")
GEN_LOCK = 292231
PUB_LOCK = 292232


def schedule_due(now=None):
    now = now or core.utcnow()
    with core.db() as conn:
        rows = conn.execute(
            """SELECT c.*,b.timezone FROM ai_configs c JOIN businesses b ON b.id=c.business_id
               WHERE next_run_at<=%s FOR UPDATE OF c SKIP LOCKED""",(now,)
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


def render(brand, creative):
    cfg = AIConfig.model_validate(brand["settings"])
    with core.db() as conn:
        assets = [media.decode_image(media.media_file(conn,brand["business_id"],identifier).read_bytes())
                  if identifier else None for identifier in (brand["logo_id"],brand["reference_id"])]
    logo, reference = assets
    if cfg.image_mode == "comfyui" and cfg.text_engine == "ollama":
        Ollama(cfg).release()  # free the GPU for the image model
    creative["direction"] = design.choose_direction(brand["details"],creative["topic"],creative.get("direction"))
    artwork = reference
    if cfg.image_mode in {"comfyui","claude"}:
        try:
            artwork = design.generate_art(brand["details"],creative,cfg,reference)
        except httpx.HTTPError as exc:
            raise media.ImageServiceError("ComfyUI artwork generation failed. Check the service and the image model files.") from exc
    image = design.compose(brand["details"],creative,(cfg.width,cfg.height),artwork,logo)
    model = {"comfyui":cfg.image_model,"claude":cfg.claude_model}.get(cfg.image_mode)
    return image, {"engine":cfg.image_mode,"model":model,
                   "reference_id":brand["reference_id"],"logo_id":brand["logo_id"],"creative":creative,
                   "brand":{"name":brand["details"]["name"],"primary":brand["details"]["primary"],"secondary":brand["details"]["secondary"]}}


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
    ideas = model.strategy(brand["details"],excluded,job["count"],job["days"],guidance=guidance)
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
    copies = [
        (idea, platform, model.draft(brand["details"],idea.model_dump(),platform,guidance=guidance))
        for index, idea in enumerate(unique) for platform in [platforms[index % len(platforms)]]
    ]
    creative_results = []
    image_errors = 0
    directions = Counter()
    for idea, platform, copy in copies:
        creative = copy.model_dump(exclude={"caption","hashtags"}) | {"topic":idea.topic}
        direction = design.choose_direction(brand["details"],idea.topic,copy.direction,directions)
        directions[direction] += 1
        creative["direction"] = direction
        image_result = None
        try:
            image_result = render(brand,creative)
        except (media.ImageServiceError, OSError, ValueError) as exc:
            log.warning("Artwork generation failed for business %s: %s",business_id,str(exc))
            image_errors += 1
            creative["image_error"] = str(exc)
        creative_results.append((idea,platform,copy,creative,image_result))
    dates = slots(len(copies),job["days"],brand["timezone"],{x["scheduled_at"] for x in occupied})
    with core.db() as conn:
        count = 0
        for (idea,platform,copy,creative,image_result),scheduled_at in zip(creative_results,dates):
            topic = conn.execute(
                """INSERT INTO topics(business_id,title,category,fingerprint) VALUES (%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING id""",
                (business_id,idea.topic,idea.category,fingerprint(idea.topic))
            ).fetchone()
            if not topic:
                continue
            idea_row = conn.execute("INSERT INTO ideas(business_id,topic_id,angle) VALUES (%s,%s,%s) RETURNING id",
                                    (business_id,topic["id"],idea.angle)).fetchone()
            images = []
            if image_result:
                images.append(media.write_media(conn,business_id,"creative",*image_result)["id"])
            account = conn.execute(
                "SELECT id FROM accounts WHERE business_id=%s AND platform=%s AND is_default AND status='connected'",
                (business_id,platform)
            ).fetchone()
            conn.execute(
                """INSERT INTO posts(business_id,idea_id,platform,topic,category,caption,hashtags,creative,media_ids,
                   scheduled_at,account_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (business_id,idea_row["id"],platform,idea.topic,idea.category,copy.caption,copy.hashtags,Jsonb(creative),
                 images,scheduled_at,account["id"] if account else None)
            )
            count += 1
        conn.execute("UPDATE profiles SET strategy=%s WHERE business_id=%s",
                     (Jsonb(ideas.model_dump(exclude={"ideas"}) | {"model":cfg.model}),business_id))
        core.audit(conn,business_id,"generation.completed",count=count,source=job["source"],model=cfg.model)
        core.notify(conn,business_id,"drafts_ready",f"{count} new drafts are ready for approval.")
        if image_errors:
            core.notify(conn,business_id,"generation_failed",
                        f"{image_errors} creatives could not be generated. Open the drafts to retry or upload a creative.")
        conn.execute("UPDATE generation_jobs SET state='done' WHERE id=%s",(job["id"],))


def regenerate(job, brand, model):
    with core.db() as conn:
        post = conn.execute("SELECT * FROM posts WHERE business_id=%s AND id=%s",
                            (job["business_id"],job["post_id"])).fetchone()
        guidance = growth.active_guidance(conn,job["business_id"])
    creative = dict(post["creative"],topic=post["topic"])
    if job["mode"]=="image":
        result = render(brand,creative)
    else:
        idea = {"topic":post["topic"],"category":post["category"],"angle":"Develop a fresh take on the current topic."}
        copy = model.draft(brand["details"],idea,post["platform"],guidance=guidance)
    with core.db() as conn:
        if job["mode"]=="image":
            image = media.write_media(conn,job["business_id"],"creative",*result)
            creative.pop("image_error",None)
            conn.execute(
                """UPDATE posts SET media_ids=%s,creative=%s,status='awaiting_approval',error=NULL
                   WHERE id=%s AND revision=%s AND status='generating'""",
                ([image["id"]],Jsonb(creative),post["id"],job["revision"])
            )
        else:
            if not post["media_ids"]:
                creative.update(copy.model_dump(exclude={"caption","hashtags"}))
            conn.execute(
                """UPDATE posts SET caption=%s,hashtags=%s,creative=%s,status='awaiting_approval',error=NULL
                   WHERE id=%s AND revision=%s AND status='generating'""",
                (copy.caption,copy.hashtags,Jsonb(creative),post["id"],job["revision"])
            )
        conn.execute("UPDATE generation_jobs SET state='done' WHERE id=%s",(job["id"],))
        core.audit(conn,job["business_id"],"post.regenerated",post_id=post["id"],mode=job["mode"])
        core.notify(conn,job["business_id"],"drafts_ready",f"“{post['topic']}” is ready for another review.")


def generate_once():
    # The session-level lock spans both model calls and file composition across worker processes.
    with core.db() as guard:
        if not guard.execute("SELECT pg_try_advisory_lock(%s,hashtext(current_schema())) AS held",(GEN_LOCK,)).fetchone()["held"]:
            return False
        guard.commit()
        with core.db() as conn:
            conn.execute("UPDATE generation_jobs SET state='queued',started_at=NULL WHERE state='running'")
            job = conn.execute(
                """UPDATE generation_jobs SET state='running',started_at=now() WHERE id=
                   (SELECT id FROM generation_jobs WHERE state='queued' AND ready_at<=now() ORDER BY id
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
                conn.execute("UPDATE generation_jobs SET state='failed',error=%s WHERE id=%s",(reason,job["id"]))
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
    worker = {"scheduler":schedule_due,"generation":generate_once,"publication":publish_once,"growth":growth.tick}[args.mode]
    while True:
        try:
            busy = worker()
        except Exception as exc:
            log.error("%s tick failed with %s",args.mode,type(exc).__name__)
            busy = False
        time.sleep(.2 if busy else float(os.getenv("WORKER_POLL_SECONDS","3")))


if __name__=="__main__":
    main()
