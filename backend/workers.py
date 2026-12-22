import argparse
import logging
import os
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
from psycopg.types.json import Jsonb

from . import core, creative as design, gpu, growth, media, quality, social, themes, whatsapp
from .ai import GenerationError, Ollama, engine, fingerprint, next_run, similar_topics, slots
from .schemas import AIConfig, BrandKit
from .workflow import snapshot

log = logging.getLogger("postroom.worker")
GEN_LOCK = 292231
MAX_ATTEMPTS = 3
PUB_LOCK = 292232


class ArtworkWaiting(Exception):
    """The image service went away (the GPU window ended or the pod stopped): try the picture again later."""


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
    # Who actually follows the account, from Meta's demographics, so drafts are written for them.
    brand["details"] = growth.with_audience(conn, business_id, brand["details"])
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
    logo_id = (creative.get("design") or {}).get("logo_id") or brand["logo_id"]  # the poster editor can set its own
    with core.db() as conn:
        assets = [media.decode_image(media.media_file(conn,business_id,identifier).read_bytes())
                  if identifier else None for identifier in (logo_id,brand["reference_id"])]
        extras = media.poster_images(conn,business_id,creative)
        saved = creative.get("artwork_id")
        artwork = (media.decode_image(media.media_file(conn,business_id,saved).read_bytes())
                   if saved and conn.execute("SELECT 1 FROM media WHERE business_id=%s AND id=%s",(business_id,saved)).fetchone()
                   else None)
        photo = None if artwork else library_photo(conn,business_id,kit.artwork)
        if photo:
            artwork = media.decode_image(media.media_file(conn,business_id,photo["id"]).read_bytes())
        theme = themes.get(conn,creative.get("theme"))
    logo, reference = assets
    creative["direction"] = design.choose_direction(brand["details"],creative["topic"],creative.get("direction"))
    source = "saved" if saved and artwork else "library" if photo else cfg.image_mode
    if artwork is None:
        artwork = reference
        if cfg.image_mode in {"comfyui","claude"}:
            try:
                artwork = design.generate_art(brand["details"],creative,cfg,reference,theme=theme)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                raise ArtworkWaiting("The image service is not reachable.") from exc
            except httpx.HTTPError as exc:
                raise media.ImageServiceError("ComfyUI artwork generation failed. Check the service and the image model files.") from exc
        if artwork is not None and not isinstance(artwork,str):
            with core.db() as conn:
                creative["artwork_id"] = media.write_media(conn,business_id,"creative",artwork,{"role":"artwork"})["id"]
    if photo:
        creative["artwork_id"] = photo["id"]
    profile, pages = design.poster_pages(brand["details"],creative,kit)
    size = design.poster_size(platform,(cfg.width,cfg.height))
    total = len(pages)
    model = {"comfyui":cfg.image_model,"claude":cfg.claude_model}.get(cfg.image_mode)
    metadata = {"engine":cfg.image_mode,"model":model,"artwork":source,"theme":theme["key"] if theme else None,
                "reference_id":brand["reference_id"],"logo_id":logo_id,"creative":creative,
                "brand":{"name":brand["details"]["name"],"primary":brand["details"]["primary"],"secondary":brand["details"]["secondary"]}}
    return [(design.compose(profile,page,size,artwork,logo,font=kit.font,images=extras,counter=f"{number}/{total}" if total > 1 else ""),
             dict(metadata,slide=number)) for number,page in enumerate(pages,1)]


def render(brand, creative, platform=None):
    return render_set(brand,creative,platform)[0]


def text_concurrency():
    """How many text requests go to the model at once. 1 suits Ollama on one GPU; a vLLM server batches
    many requests together, so 8 or more is much faster there."""
    return max(1, int(os.getenv("TEXT_CONCURRENCY", "1")))


def parallel(task, items):
    workers = min(text_concurrency(), len(items))
    if workers <= 1:
        return [task(item) for item in items]
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(task, items))


def reviewing():
    """A second model read of every draft. Worth it on a GPU server; it doubles the text time on a laptop."""
    return os.getenv("AI_REVIEW", "false").strip().lower() in {"1", "true", "yes", "on"}


def draft_checks(model, profile, platform, copy):
    hashtags = [] if platform == "google_business" else copy.hashtags
    creative = copy.model_dump(exclude={"caption","hashtags"})
    issues = quality.check(profile,platform,copy.caption,hashtags,creative)
    if reviewing():
        try:
            review = model.review(profile,platform,copy.model_dump())
            issues += [{"level":item.level,"message":"Reviewer: " + item.message} for item in review.issues]
        except GenerationError as exc:
            log.warning("Draft review failed: %s",exc)
    return issues


def checked_draft(model, profile, idea, platform, **options):
    """Write a draft; when it breaks a rule, show the writer what's wrong and let it fix it once.
    Keeps whichever version has fewer problems, so a fix can't make things worse."""
    copy = model.draft(profile,idea,platform,**options)
    copy.supporting_text = quality.tidy_support(copy.supporting_text)
    issues = draft_checks(model,profile,platform,copy)
    found = quality.problems(issues)
    if not found:
        return copy, issues
    fix = "Fix these problems: " + " ".join(issue["message"] for issue in found)
    request = (options.get("instructions") or "").strip()
    retry = dict(options, instructions=(request + " " + fix).strip() if request else fix,
                 previous=copy.model_dump(include={"caption","headline","supporting_text","call_to_action","slides"}))
    try:
        fixed = model.draft(profile,idea,platform,**retry)
    except GenerationError:
        return copy, issues
    fixed.supporting_text = quality.tidy_support(fixed.supporting_text)
    again = draft_checks(model,profile,platform,fixed)
    log.info("Draft had %s problem(s); the rewrite has %s",len(found),len(quality.problems(again)))
    return (fixed, again) if len(quality.problems(again)) < len(found) else (copy, issues)


def plan(job, brand, model):
    """Text phase of a content plan: ideas and every draft's copy. Posts are saved straight away, waiting
    for their pictures, which the image phase draws for all clients together."""
    business_id = job["business_id"]
    with core.db() as conn:
        recent = conn.execute("SELECT title FROM topics WHERE business_id=%s ORDER BY id DESC LIMIT 80",
                              (business_id,)).fetchall()
        occupied = conn.execute(
            """SELECT scheduled_at FROM posts WHERE business_id=%s AND scheduled_at>now() AND deleted_at IS NULL
               AND status<>'rejected'""",(business_id,)
        ).fetchall()
        guidance = growth.active_guidance(conn,business_id)
        examples = growth.examples(conn,business_id)
        # The plan's own theme, else the brand kit's default. "auto" means none: each direction sets the style.
        theme = themes.get(conn,job.get("theme") or BrandKit.model_validate(brand.get("brand_kit") or {}).theme)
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

    work = [(index, idea, platforms[index % len(platforms)]) for index, idea in enumerate(unique)]
    copies = parallel(lambda item: (item[1], item[2], *checked_draft(
        model, brand["details"], item[1].model_dump(), item[2], guidance="" if item[1].topic in experiments else guidance,
        carousel=carousel(item[0], item[2]), examples=examples, art_style=themes.writer_note(theme))), work)
    with core.db() as conn:
        hours, _ = growth.best_hours(conn, business_id, brand["timezone"])
    dates = slots(len(copies),job["days"],brand["timezone"],{x["scheduled_at"] for x in occupied},hours=hours)
    with core.db() as conn:
        conn.execute("UPDATE profiles SET strategy=%s WHERE business_id=%s",
                     (Jsonb(ideas.model_dump(exclude={"ideas"}) | {"model":cfg.model}),business_id))
    count = 0
    directions = Counter()
    for (idea,platform,copy,issues),scheduled_at in zip(copies,dates):
        if cancelled(job["id"]):
            break
        creative = copy.model_dump(exclude={"caption","hashtags"}) | {"topic":idea.topic,"needs_art":True}
        if idea.topic in experiments:
            creative["experiment"] = True
        if theme:
            creative["theme"] = theme["key"]
        direction = design.choose_direction(brand["details"],idea.topic,copy.direction,directions)
        directions[direction] += 1
        creative["direction"] = direction
        hashtags = [] if platform == "google_business" else copy.hashtags
        creative["checks"] = issues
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
            account = conn.execute(
                "SELECT id FROM accounts WHERE business_id=%s AND platform=%s AND is_default AND status='connected'",
                (business_id,platform)
            ).fetchone()
            conn.execute(
                """INSERT INTO posts(business_id,idea_id,platform,topic,category,caption,hashtags,creative,
                   scheduled_at,account_id,status,job_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'generating',%s)""",
                (business_id,idea_row["id"],platform,idea.topic,idea.category,copy.caption,hashtags,Jsonb(creative),
                 scheduled_at,account["id"] if account else None,job["id"])
            )
            count += 1
    with core.db() as conn:
        core.audit(conn,business_id,"generation.written",count=count,source=job["source"],model=cfg.model)
        conn.execute("UPDATE generation_jobs SET state=%s WHERE id=%s AND state='running'",
                     ("drawing" if count else "done",job["id"]))


def cancelled(job_id):
    with core.db() as conn:
        return conn.execute("SELECT state FROM generation_jobs WHERE id=%s",(job_id,)).fetchone()["state"] == "cancelled"


def regenerate(job, brand, model):
    """Text phase of a regeneration. A new picture, or new text on a poster, waits for the image phase;
    a caption-only rewrite is finished here."""
    with core.db() as conn:
        post = conn.execute("SELECT * FROM posts WHERE business_id=%s AND id=%s",
                            (job["business_id"],job["post_id"])).fetchone()
        guidance = growth.active_guidance(conn,job["business_id"])
        examples = growth.examples(conn,job["business_id"])
    creative = dict(post["creative"],topic=post["topic"])
    if job.get("theme") == themes.AUTO:
        creative.pop("theme",None)
    elif job.get("theme"):
        creative["theme"] = job["theme"]
    with core.db() as conn:
        theme = themes.get(conn,creative.get("theme"))
    caption, hashtags = post["caption"], post["hashtags"]
    needs_art = False
    if job["mode"]=="image":
        creative.pop("artwork_id",None)  # a new image means new artwork
        style = (creative.get("design") or {}).get("style") or {}
        if style:  # the new picture goes back on a poster it was removed from, without the old one's crop
            elements = dict(style.get("elements") or {})
            if "art" in elements:
                elements["art"] = {key:value for key,value in elements["art"].items() if key not in {"zoom","focus_x","focus_y"}}
            creative["design"] = {**creative["design"],"style":{**style,"elements":elements,
                                  "hidden":[part for part in style.get("hidden") or [] if part != "art"]}}
        needs_art = True
    else:
        idea = {"topic":post["topic"],"category":post["category"],"angle":"Develop a fresh take on the current topic."}
        carousel = job["mode"] == "carousel" or bool(creative.get("slides"))
        previous = {"caption":post["caption"],"headline":creative.get("headline",""),
                    "slides":creative.get("slides",[])} if job["instructions"] else None
        copy, _ = checked_draft(model,brand["details"],idea,post["platform"],guidance=guidance,
                                instructions=job["instructions"],carousel=carousel,previous=previous,examples=examples,
                                art_style=themes.writer_note(theme))
        caption = copy.caption
        hashtags = [] if post["platform"] == "google_business" else copy.hashtags
        if bool(job["instructions"]) or job["mode"] == "carousel" or not post["media_ids"]:
            creative.update(copy.model_dump(exclude={"caption","hashtags"}))
            if creative.get("design"):
                creative["design"] = {**creative["design"],"own_cta":False}  # the rewrite replaced that text
            if not carousel:
                creative.pop("slides",None)
            needs_art = bool(post["media_ids"]) or job["mode"] == "carousel"
    creative["checks"] = quality.check(brand["details"],post["platform"],caption,hashtags,creative)
    with core.db() as conn:
        if needs_art:
            creative["needs_art"] = True
            conn.execute("""UPDATE posts SET caption=%s,hashtags=%s,creative=%s,job_id=%s
                            WHERE id=%s AND revision=%s AND status='generating'""",
                         (caption,hashtags,Jsonb(creative),job["id"],post["id"],job["revision"]))
            conn.execute("UPDATE generation_jobs SET state='drawing' WHERE id=%s AND state='running'",(job["id"],))
            return
        conn.execute(
            """UPDATE posts SET caption=%s,hashtags=%s,creative=%s,status='awaiting_approval',error=NULL
               WHERE id=%s AND revision=%s AND status='generating'""",
            (caption,hashtags,Jsonb(creative),post["id"],job["revision"]))
        conn.execute("UPDATE generation_jobs SET state='done' WHERE id=%s AND state='running'",(job["id"],))
        regenerated(conn,job,post)


def regenerated(conn, job, post):
    core.audit(conn,job["business_id"],"post.regenerated",post_id=post["id"],mode=job["mode"],
               instructions=job["instructions"] or None)
    core.notify(conn,job["business_id"],"drafts_ready",f"“{post['topic']}” is ready for another review.")
    whatsapp.drafts_ready(conn,job["business_id"],1)


def draw(post, job):
    """Image phase for one post: artwork (or the saved artwork, for new poster text) and the finished posters."""
    with core.db() as conn:
        brand = load_brand(conn,job["business_id"])
    creative = dict(post["creative"],topic=post["topic"])
    creative.pop("needs_art",None)
    creative.pop("art_attempts",None)
    images, failure = None, ""
    if (post["creative"].get("art_attempts") or 0) > MAX_ATTEMPTS:
        failure = "The picture could not be made after several tries. Regenerate the image or upload one."
    else:
        try:
            images = render_set(brand,creative,post["platform"])
        except ArtworkWaiting:
            with core.db() as conn:
                conn.execute("""UPDATE posts SET creative=jsonb_set(creative,'{art_attempts}',to_jsonb(%s::int))
                                WHERE id=%s""",(post["creative"]["art_attempts"] - 1,post["id"]))
            raise
        except (media.ImageServiceError, OSError, ValueError) as exc:
            log.warning("Artwork generation failed for business %s: %s",job["business_id"],str(exc))
            failure = str(exc)
    regeneration = bool(job["post_id"])
    with core.db() as conn:
        media_ids = post["media_ids"]
        if images is not None:
            media_ids = [media.write_media(conn,job["business_id"],"creative",*item)["id"] for item in images]
            creative.pop("image_error",None)
        elif not regeneration:
            creative["image_error"] = failure
        conn.execute(
            """UPDATE posts SET media_ids=%s,creative=%s,status='awaiting_approval',error=%s
               WHERE id=%s AND revision=%s AND status='generating'""",
            (media_ids,Jsonb(creative),failure if regeneration and failure else None,post["id"],post["revision"]))
        conn.execute("UPDATE generation_jobs SET done_count=done_count+1 WHERE id=%s",(job["id"],))
        if conn.execute("SELECT 1 FROM posts WHERE job_id=%s AND status='generating' AND deleted_at IS NULL LIMIT 1",
                        (job["id"],)).fetchone():
            return
        finish(conn,job,regeneration,post,failure)


def finish(conn, job, regeneration, post=None, failure=""):
    """Every picture of the job is drawn: close it and tell the client once."""
    if regeneration and failure:
        conn.execute("UPDATE generation_jobs SET state='failed',error=%s WHERE id=%s",(failure,job["id"]))
        core.notify(conn,job["business_id"],"generation_failed",failure)
        core.audit(conn,job["business_id"],"generation.failed",post_id=job["post_id"],reason=failure)
        return
    conn.execute("UPDATE generation_jobs SET state='done' WHERE id=%s AND state='drawing'",(job["id"],))
    if regeneration:
        regenerated(conn,job,post)
        return
    made = conn.execute("""SELECT count(*) AS n,count(*) FILTER (WHERE creative ? 'image_error') AS failed
                           FROM posts WHERE job_id=%s AND deleted_at IS NULL""",(job["id"],)).fetchone()
    core.audit(conn,job["business_id"],"generation.completed",count=made["n"],source=job["source"])
    if made["n"]:
        core.notify(conn,job["business_id"],"drafts_ready",f"{made['n']} new drafts are ready for approval.")
        whatsapp.drafts_ready(conn,job["business_id"],made["n"])
    if made["failed"]:
        core.notify(conn,job["business_id"],"generation_failed",
                    f"{made['failed']} creatives could not be generated. Open the drafts to retry or upload a creative.")


# ---------- the two phases ----------

ACTIVE = "j.business_id IN (SELECT id FROM businesses WHERE status='active')"
# Small regenerations go first; then clients take turns, starting with the one served least recently.
QUEUE = f"""SELECT j.id FROM generation_jobs j WHERE j.state='queued' AND j.ready_at<=now() AND {ACTIVE}
            AND (%(all)s OR j.post_id IS NOT NULL)
            ORDER BY (j.mode='plan'),
                     (SELECT max(g.started_at) FROM generation_jobs g WHERE g.business_id=j.business_id AND g.id<>j.id) NULLS FIRST,
                     j.id"""
DRAWING = f"""SELECT p.* FROM posts p JOIN generation_jobs j ON j.id=p.job_id
              WHERE p.status='generating' AND p.creative ? 'needs_art' AND p.deleted_at IS NULL
                AND j.state='drawing' AND {ACTIVE} AND (%(all)s OR j.post_id IS NOT NULL)
              ORDER BY (j.mode='plan'),j.id,p.id"""
# Models loaded by the phase that ran last, released when the other phase starts so it gets the whole GPU.
loaded = {"phase":None,"configs":{}}


def switch(phase, cfg=None):
    """Free the other phase's model when the phase changes, so each phase has the whole GPU (a 4 GB card can't
    hold both). Also frees it for this client's settings, in case the worker restarted between phases."""
    if loaded["phase"] != phase:
        configs = {item.model_dump_json(): item for item in [*loaded["configs"].values(), *([cfg] if cfg else [])]}
        for item in configs.values():
            if phase == "draw" and item.text_engine == "ollama":
                Ollama(item).release()
            if (phase == "text" or (phase == "idle" and loaded["phase"] == "draw")) and item.image_mode == "comfyui":
                media.ComfyUI(item).release()
        loaded["configs"] = {}
    loaded["phase"] = phase
    if cfg is not None:
        loaded["configs"][cfg.model_dump_json()] = cfg


def run_text(job):
    cfg = None
    try:
        with core.db() as conn:
            brand = load_brand(conn,job["business_id"])
        cfg = AIConfig.model_validate(brand["settings"])
        switch("text",cfg)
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


def draw_next(everything):
    with core.db() as conn:
        post = conn.execute(DRAWING + " LIMIT 1 FOR UPDATE OF p SKIP LOCKED",{"all":everything}).fetchone()
        if not post:
            return False
        # Counted before drawing, so a picture that crashes the worker is not retried forever.
        attempts = (post["creative"].get("art_attempts") or 0) + 1
        conn.execute("UPDATE posts SET creative=jsonb_set(creative,'{art_attempts}',to_jsonb(%s::int)) WHERE id=%s",
                     (attempts,post["id"]))
        job = conn.execute("SELECT * FROM generation_jobs WHERE id=%s",(post["job_id"],)).fetchone()
        brand = load_brand(conn,job["business_id"])
    post["creative"]["art_attempts"] = attempts
    switch("draw",AIConfig.model_validate(brand["settings"]))
    try:
        draw(post,job)
    except ArtworkWaiting:
        log.warning("Image service unreachable; post %s waits for the next try",post["id"])
        return False
    return True


def generate_once():
    """One step of work: text for queued jobs first (all clients), then pictures (all clients).

    Within GPU windows only; in a quick window only regenerations run, so plans wait for the main window."""
    # The session-level lock spans both model calls and file composition across worker processes.
    with core.db() as guard:
        if not guard.execute("SELECT pg_try_advisory_lock(%s,hashtext(current_schema())) AS held",(GEN_LOCK,)).fetchone()["held"]:
            return False
        guard.commit()
        window, until = gpu.current()
        if window is None:
            gpu.stop("the GPU window ended")
            switch("idle")
            return False
        everything = window != "quick"
        with core.db() as conn:
            # A job still marked running was interrupted by a crash or restart. Retry it a few times, then give up,
            # so a job that crashes the worker can't block the queue forever.
            conn.execute("""UPDATE generation_jobs SET state='failed',error='Generation stopped repeatedly. Try again or contact support.'
                            WHERE state='running' AND attempts>=%s""",(MAX_ATTEMPTS,))
            conn.execute("UPDATE generation_jobs SET state='queued',started_at=NULL WHERE state='running'")
            # A job whose remaining drafts were all deleted has nothing left to draw.
            conn.execute("""UPDATE generation_jobs j SET state='done' WHERE state='drawing' AND NOT EXISTS
                            (SELECT 1 FROM posts p WHERE p.job_id=j.id AND p.status='generating' AND p.deleted_at IS NULL)""")
            writing = conn.execute(QUEUE + " LIMIT 1",{"all":everything}).fetchone()
            drawing = None if writing else conn.execute(DRAWING + " LIMIT 1",{"all":everything}).fetchone()
        if not writing and not drawing:
            switch("idle")
            gpu.idle()
            return False
        if not gpu.ensure_running(until):
            return False
        gpu.worked()
        if not writing:
            return draw_next(everything)
        with core.db() as conn:
            jobs = conn.execute(
                f"""UPDATE generation_jobs SET state='running',started_at=now(),attempts=attempts+1
                    WHERE id IN ({QUEUE} LIMIT %(limit)s FOR UPDATE SKIP LOCKED) RETURNING *""",
                {"all":everything,"limit":text_concurrency()}).fetchall()
        parallel(run_text,jobs)
        return True


def run_until_idle(limit=100):
    """Run generation steps until nothing is left (tests and one-off runs)."""
    worked = False
    for _ in range(limit):
        if not generate_once():
            break
        worked = True
    return worked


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
    gpu.windows()  # stop at start-up on an unreadable GPU_WINDOWS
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
