"""Account-manager console: create client companies, set their pack, pause them and send login links."""

import os

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb

from . import core, growth, themes
from .ai import next_run
from .schemas import AIConfig, ClientCreate, ClientUpdate, ImageTheme, Settings

router = APIRouter()

# A new client starts with an empty profile that they (or you) fill in before the first plan.
BLANK_PROFILE = {"description": "", "industry": "", "website": "", "offerings": "", "audience": "", "location": "",
                 "contact": "", "voice": "Professional and friendly", "language": "English", "primary": "#a1432c",
                 "secondary": "#f6e7db", "goals": "", "verified_claims": "", "platforms": list(core.PLATFORMS)}


def client_rows(conn, bid=None):
    return conn.execute(
        """SELECT b.id,b.name,b.pack,b.status,b.hidden_sections,b.created_at,b.timezone,
                  g.learned_at,g.learned_posts,COALESCE((g.settings->>'learning_every_posts')::int,10) AS learning_every_posts,
                  (SELECT count(*) FROM posts p WHERE p.business_id=b.id AND p.deleted_at IS NULL
                     AND p.status='awaiting_approval') AS awaiting_approval,
                  (SELECT min(p.created_at) FROM posts p WHERE p.business_id=b.id AND p.deleted_at IS NULL
                     AND p.status='awaiting_approval') AS oldest_waiting,
                  (SELECT count(*) FROM posts p WHERE p.business_id=b.id AND p.deleted_at IS NULL
                     AND p.status='scheduled') AS scheduled,
                  (SELECT count(*) FROM posts p WHERE p.business_id=b.id AND p.deleted_at IS NULL
                     AND p.status='failed') AS failed,
                  (SELECT count(*) FROM posts p WHERE p.business_id=b.id AND p.status='published'
                     AND p.published_at>now()-interval '30 days') AS published_30d,
                  (SELECT count(*) FROM comments c WHERE c.business_id=b.id
                     AND c.status IN ('awaiting_approval','failed')) AS comments_waiting,
                  (SELECT j.state FROM generation_jobs j WHERE j.business_id=b.id ORDER BY j.id DESC LIMIT 1) AS last_job,
                  (SELECT j.error FROM generation_jobs j WHERE j.business_id=b.id ORDER BY j.id DESC LIMIT 1) AS last_job_error,
                  COALESCE((SELECT json_agg(json_build_object('id',u.id,'name',u.name,'email',u.email,'role',m.role,
                                                              'active',u.activated_at IS NOT NULL) ORDER BY m.role DESC,u.name)
                            FROM members m JOIN users u ON u.id=m.user_id WHERE m.business_id=b.id),'[]') AS members
           FROM businesses b LEFT JOIN growth_state g ON g.business_id=b.id
           WHERE %s::bigint IS NULL OR b.id=%s ORDER BY b.name,b.id""", (bid, bid)).fetchall()


@router.get("/api/admin/clients")
def list_clients(request: Request):
    with core.db() as conn:
        core.require_admin(conn, request)
        return {"clients": client_rows(conn), "self_serve": core.self_serve()}


@router.post("/api/admin/clients", status_code=201)
def create_client(body: ClientCreate, request: Request):
    with core.db() as conn:
        actor = core.require_admin(conn, request)
        core.rate_limit(f"clients:{actor['id']}", 60, 3600)
        zone = Settings(timezone=os.getenv("APP_TIMEZONE", "Asia/Kolkata")).timezone
        cfg = AIConfig(frequency="off")  # nothing generates until you finish the profile and set a schedule
        business = conn.execute("INSERT INTO businesses(name,timezone,pack) VALUES (%s,%s,%s) RETURNING id",
                                (body.company, zone, body.pack)).fetchone()
        bid = business["id"]
        conn.execute("INSERT INTO profiles(business_id,details) VALUES (%s,%s)",
                     (bid, Jsonb(BLANK_PROFILE | {"name": body.company})))
        conn.execute("INSERT INTO ai_configs VALUES (%s,%s,%s)", (bid, Jsonb(cfg.model_dump()), next_run(cfg, zone)))
        conn.execute("INSERT INTO growth_state(business_id) VALUES (%s) ON CONFLICT DO NOTHING", (bid,))
        owner, link = core.invite_user(conn, body.owner_email, body.owner_name, actor["id"])
        conn.execute("INSERT INTO members VALUES (%s,%s,'owner') ON CONFLICT DO NOTHING", (bid, owner["id"]))
        core.audit(conn, bid, "client.created", actor["id"], pack=body.pack, owner_id=owner["id"])
        return {"client": client_rows(conn, bid)[0], "link": link}


@router.put("/api/admin/clients/{bid}")
def update_client(bid: int, body: ClientUpdate, request: Request):
    with core.db() as conn:
        actor = core.require_admin(conn, request)
        row = conn.execute("SELECT * FROM businesses WHERE id=%s FOR UPDATE", (bid,)).fetchone()
        if not row:
            raise HTTPException(404, "Client not found.")
        changes = body.model_dump(exclude_none=True)
        if "pack" in changes or "status" in changes:
            conn.execute("UPDATE businesses SET pack=%s,status=%s WHERE id=%s",
                         (changes.get("pack", row["pack"]), changes.get("status", row["status"]), bid))
        if "learning_every_posts" in changes:
            conn.execute("INSERT INTO growth_state(business_id) VALUES (%s) ON CONFLICT DO NOTHING", (bid,))
            current = growth.growth_settings(
                conn.execute("SELECT settings FROM growth_state WHERE business_id=%s", (bid,)).fetchone()["settings"])
            conn.execute("UPDATE growth_state SET settings=%s WHERE business_id=%s",
                         (Jsonb(current.model_copy(update={"learning_every_posts": changes["learning_every_posts"]}).model_dump()), bid))
        core.audit(conn, bid, "client.updated", actor["id"], **changes)
        return client_rows(conn, bid)[0]


@router.post("/api/admin/clients/{bid}/members/{uid}/link")
def login_link(bid: int, uid: int, request: Request):
    """A fresh one-time link: an invite for someone who never set a password, otherwise a password reset."""
    with core.db() as conn:
        actor = core.require_admin(conn, request)
        core.rate_limit(f"links:{actor['id']}", 60, 3600)
        member = conn.execute(
            """SELECT u.id,u.activated_at FROM members m JOIN users u ON u.id=m.user_id
               WHERE m.business_id=%s AND m.user_id=%s""", (bid, uid)).fetchone()
        if not member:
            raise HTTPException(404, "This person isn't on that client's team.")
        link = core.access_link(conn, uid, "reset" if member["activated_at"] else "invite", actor["id"])
        core.audit(conn, bid, "client.link_created", actor["id"], member_id=uid, purpose=link["purpose"])
        return link


# ---------- Image themes ----------
# Shared by every client: the built-in themes (backend/themes.py) and any you add. Clients pick one when they
# generate content or regenerate an image; only you see or change the prompts.

@router.get("/api/admin/themes")
def list_themes(request: Request):
    with core.db() as conn:
        core.require_admin(conn, request)
        return {"themes": themes.all_themes(conn)}


@router.post("/api/admin/themes", status_code=201)
def create_theme(body: ImageTheme, request: Request):
    with core.db() as conn:
        actor = core.require_admin(conn, request)
        base, taken = themes.slug(body.label), {theme["key"] for theme in themes.all_themes(conn)}
        key = next(candidate for candidate in (base if len(base) > 1 else "theme",
                                               *(f"{base}-{n}" for n in range(2, 1000))) if candidate not in taken)
        conn.execute("""INSERT INTO image_themes(key,label,description,prompt,negative,writer_hint,archived,created_by)
                        VALUES (%(key)s,%(label)s,%(description)s,%(prompt)s,%(negative)s,%(writer_hint)s,%(archived)s,%(by)s)""",
                     body.model_dump() | {"key": key, "by": actor["id"]})
        return themes.get(conn, key)


@router.put("/api/admin/themes/{key}")
def update_theme(key: str, body: ImageTheme, request: Request):
    """Edit an added theme, or give a built-in one new prompts (or archive it) without changing code."""
    with core.db() as conn:
        actor = core.require_admin(conn, request)
        if not themes.get(conn, key):
            raise HTTPException(404, "Theme not found.")
        conn.execute("""INSERT INTO image_themes(key,label,description,prompt,negative,writer_hint,archived,created_by)
                        VALUES (%(key)s,%(label)s,%(description)s,%(prompt)s,%(negative)s,%(writer_hint)s,%(archived)s,%(by)s)
                        ON CONFLICT (key) DO UPDATE SET label=EXCLUDED.label,description=EXCLUDED.description,
                          prompt=EXCLUDED.prompt,negative=EXCLUDED.negative,writer_hint=EXCLUDED.writer_hint,
                          archived=EXCLUDED.archived,updated_at=now()""",
                     body.model_dump() | {"key": key, "by": actor["id"]})
        return themes.get(conn, key)


@router.delete("/api/admin/themes/{key}")
def delete_theme(key: str, request: Request):
    """An added theme is deleted (its posts draw without a theme); a built-in one goes back to its own prompts."""
    with core.db() as conn:
        core.require_admin(conn, request)
        if not conn.execute("DELETE FROM image_themes WHERE key=%s RETURNING key", (key,)).fetchone():
            raise HTTPException(404, "Nothing to delete or reset for this theme.")
        return {"ok": True, "theme": themes.get(conn, key)}
