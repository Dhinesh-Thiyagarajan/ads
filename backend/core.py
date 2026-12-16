import hashlib
import logging
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet, MultiFernet
from dotenv import load_dotenv
from fastapi import HTTPException, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
# OAuth exchanges can place credential values in provider query parameters.
logging.getLogger("httpx").setLevel(logging.WARNING)
DATABASE_URL = os.getenv("DATABASE_URL", "")
ORIGIN = os.getenv("APP_ORIGIN", "http://127.0.0.1:4173").rstrip("/")
MEDIA_ORIGIN = os.getenv("PUBLIC_MEDIA_ORIGIN", "").rstrip("/")
SECRET = os.getenv("APP_SECRET_KEY", "")
FERNET_KEY = os.getenv("TOKEN_ENCRYPTION_KEY", "")
MEDIA_DIR = Path(os.getenv("MEDIA_DIR", str(ROOT / ".local/media"))).resolve()
COOKIE = "postroom_session"
PASSWORDS = PasswordHasher()
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(24))
PLATFORMS = ("linkedin", "instagram", "facebook")
# Google Business Profile is opt-in per client, so it is not in the default platform list.
ALL_PLATFORMS = PLATFORMS + ("google_business",)
# What each pack includes beyond the basics every client has (overview, calendar, approvals, profile,
# social accounts, settings). AI settings are for platform admins only.
PACK_FEATURES = {"basic": {"comments"}, "max": {"comments", "ads", "analytics", "insights"}}
SECTIONS = ("comments", "ads", "analytics", "insights")
# Routine alerts that belong to a section; skipped when the client hides it or their pack lacks it.
# Registration leads, complaints, ad failures and cap pauses always get through.
NOTICE_SECTIONS = {"question": "comments", "comment": "comments", "ad_ready": "ads", "ad_live": "ads",
                   "ad_done": "ads", "learning": "insights", "report": "analytics"}
INVITE_DAYS, RESET_HOURS = 7, 24
CATEGORIES = ("Educational", "Promotional", "Informational", "Engagement", "Industry",
              "Tips and tutorials", "Showcase", "Testimonials", "Announcements", "Lead generation")


def self_serve():
    """Self-serve mode lets anyone sign up and run their own workspace; otherwise admins create every client."""
    return os.getenv("ALLOW_REGISTRATION", "false").lower() == "true"


def utcnow():
    return datetime.now(timezone.utc)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def cipher():
    """Encrypts with the current key; also decrypts values made with keys listed in TOKEN_ENCRYPTION_OLD_KEYS,
    so a key can be replaced without reconnecting accounts (then run python -m backend.admin --rotate-keys)."""
    old = [key.strip() for key in os.getenv("TOKEN_ENCRYPTION_OLD_KEYS", "").split(",") if key.strip()]
    return MultiFernet([Fernet(FERNET_KEY.encode())] + [Fernet(key.encode()) for key in old])


def validate_runtime():
    if not DATABASE_URL or len(SECRET) < 32:
        raise RuntimeError("Set DATABASE_URL and an APP_SECRET_KEY of at least 32 characters.")
    cipher()
    for origin in filter(None, (ORIGIN, MEDIA_ORIGIN)):
        parsed = urlsplit(origin)
        loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if not parsed.hostname or parsed.username or parsed.path or parsed.query or parsed.fragment:
            raise RuntimeError("Origins must be scheme and host only.")
        if parsed.scheme != "https" and not (loopback and parsed.scheme == "http" and origin == ORIGIN):
            raise RuntimeError("Public origins require HTTPS.")


@contextmanager
def db():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=5,
                         options="-c timezone=UTC") as conn:
        yield conn


def migrate():
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(290111)")
        conn.execute("CREATE TABLE IF NOT EXISTS migrations (version text PRIMARY KEY, applied_at timestamptz DEFAULT now())")
        for path in sorted((ROOT / "backend/sql").glob("*.sql")):
            if conn.execute("SELECT 1 FROM migrations WHERE version=%s", (path.name,)).fetchone():
                continue
            conn.execute(path.read_text(), prepare=False)
            conn.execute("INSERT INTO migrations(version) VALUES (%s)", (path.name,))
            print(f"Applied {path.name}")


WORKERS = ("scheduler", "generation", "publication", "growth")


def heartbeat(name):
    with db() as conn:
        conn.execute("""INSERT INTO worker_heartbeats(name) VALUES (%s)
                        ON CONFLICT (name) DO UPDATE SET beat_at=now()""", (name,))


def health_problems():
    """What an uptime monitor should alert on: missing migrations, stopped workers, stuck publishing."""
    problems = []
    with db() as conn:
        applied = {row["version"] for row in conn.execute("SELECT version FROM migrations").fetchall()}
        if {path.name for path in (ROOT / "backend/sql").glob("*.sql")} - applied:
            problems.append("database migrations are not applied")
        beats = {row["name"]: row["age"] for row in conn.execute(
            "SELECT name,extract(epoch FROM now()-beat_at) AS age FROM worker_heartbeats").fetchall()}
        for name in WORKERS:
            if name not in beats or beats[name] > 300:
                problems.append(f"{name} worker not running")
        stuck = conn.execute("""SELECT count(*) AS n FROM publication_jobs
                                WHERE state='queued' AND run_at < now()-interval '15 minutes'""").fetchone()["n"]
        if stuck:
            problems.append("posts are overdue for publishing")
    return problems


def session_hash(request: Request):
    return digest(request.cookies.get(COOKIE, ""))


def user(conn, request):
    result = conn.execute(
        """SELECT u.id,u.email,u.name,u.is_admin,u.totp_enabled FROM users u JOIN sessions s ON s.user_id=u.id
           WHERE s.token_hash=%s AND s.expires_at>now()""", (session_hash(request),)
    ).fetchone()
    if not result:
        raise HTTPException(401, "Sign in to continue.")
    return result


_ROW_SECURITY = []


def scope(conn, business_id):
    """Limit the rest of this transaction to one business's rows (see sql/008_row_security.sql).

    A query that forgets its business filter then finds nothing instead of another client's data."""
    if not _ROW_SECURITY:
        _ROW_SECURITY.append(conn.execute(
            """SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='postroom_tenant')
                      AND pg_has_role(session_user,'postroom_tenant','MEMBER') AS ready""").fetchone()["ready"])
    if _ROW_SECURITY[0]:
        conn.execute("SELECT set_config('postroom.business_id',%s,true)", (str(business_id),))
        conn.execute("SET LOCAL ROLE postroom_tenant")


def tenant(conn, request, business_id, owner=False, admin=False, feature=None):
    """The business and the signed-in user, after checking membership, pack and status.

    Platform admins can open every business and act as its owner."""
    actor = user(conn, request)
    if actor["is_admin"]:
        row = conn.execute(
            """SELECT b.*,COALESCE(m.role,'admin') AS role FROM businesses b
               LEFT JOIN members m ON m.business_id=b.id AND m.user_id=%s WHERE b.id=%s""", (actor["id"], business_id)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Business not found.")
        scope(conn, business_id)
        return row, actor
    row = conn.execute(
        """SELECT b.*,m.role FROM businesses b JOIN members m ON m.business_id=b.id
           WHERE b.id=%s AND m.user_id=%s""", (business_id, actor["id"])
    ).fetchone()
    if not row:
        raise HTTPException(404, "Business not found.")
    if row["status"] != "active":
        raise HTTPException(403, "This workspace is paused. Contact your account manager.")
    if admin and not (self_serve() and row["role"] == "owner"):
        raise HTTPException(403, "Only your account manager can change this.")
    if owner and row["role"] != "owner":
        raise HTTPException(403, "This action requires the business owner.")
    if feature and feature not in PACK_FEATURES[row["pack"]]:
        raise HTTPException(403, "This feature isn't included in your plan.")
    scope(conn, business_id)
    return row, actor


def manages(actor, business):
    """Who controls features, AI, refinement and team: platform admins, or the owner in self-serve mode."""
    return bool(actor["is_admin"]) or (self_serve() and business["role"] == "owner")


def support_contact():
    """How clients reach their account manager, from the server settings."""
    return {key: os.getenv(f"SUPPORT_{key.upper()}", "").strip() for key in ("name", "phone", "email")}


def require_admin(conn, request):
    actor = user(conn, request)
    if not actor["is_admin"]:
        raise HTTPException(403, "This page is for account managers.")
    return actor


def access_link(conn, user_id, purpose, created_by=None):
    """A one-time link for setting a password. Earlier unused links for the same user stop working."""
    token = secrets.token_urlsafe(32)
    conn.execute("UPDATE access_links SET used_at=now() WHERE user_id=%s AND used_at IS NULL", (user_id,))
    lifetime = timedelta(days=INVITE_DAYS) if purpose == "invite" else timedelta(hours=RESET_HOURS)
    conn.execute("INSERT INTO access_links(token_hash,user_id,purpose,created_by,expires_at) VALUES (%s,%s,%s,%s,%s)",
                 (digest(token), user_id, purpose, created_by, utcnow() + lifetime))
    # The token sits in the fragment, so it never reaches server logs or Referer headers.
    return {"url": f"{ORIGIN}/#setup={token}", "expires_at": utcnow() + lifetime, "purpose": purpose}


def new_session(conn, response, user_id):
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions VALUES (%s,%s,%s)",
                 (digest(token), user_id, utcnow() + timedelta(days=7)))
    response.set_cookie(COOKIE, token, httponly=True, secure=ORIGIN.startswith("https://"),
                        samesite="lax", max_age=7 * 86400, path="/")


def invite_user(conn, email, name, created_by):
    """The existing user with this email, or a new one with a one-time link to set their password."""
    row = conn.execute("SELECT id,name,email,activated_at FROM users WHERE email=%s", (email,)).fetchone()
    if row:
        return row, None
    row = conn.execute(
        """INSERT INTO users(name,email,password_hash,activated_at) VALUES (%s,%s,%s,NULL)
           RETURNING id,name,email,activated_at""",
        (name, email, PASSWORDS.hash(secrets.token_urlsafe(32)))
    ).fetchone()
    return row, access_link(conn, row["id"], "invite", created_by)


def matches_password(password, encoded):
    try:
        return PASSWORDS.verify(encoded, password)
    except VerificationError:
        return False


def rate_limit(key, cap, seconds):
    with db() as conn:
        attempts = conn.execute(
            """INSERT INTO request_limits VALUES (%s,1,now()+make_interval(secs=>%s))
               ON CONFLICT(key) DO UPDATE SET
               attempts=CASE WHEN request_limits.until_at<=now() THEN 1 ELSE request_limits.attempts+1 END,
               until_at=CASE WHEN request_limits.until_at<=now() THEN excluded.until_at ELSE request_limits.until_at END
               RETURNING attempts""", (key, seconds)
        ).fetchone()["attempts"]
    if attempts > cap:
        raise HTTPException(429, "Too many requests. Try again shortly.")


def audit(conn, business_id, action, actor=None, post_id=None, **details):
    conn.execute("INSERT INTO audit(business_id,user_id,post_id,action,details) VALUES (%s,%s,%s,%s,%s)",
                 (business_id, actor, post_id, action, Jsonb(details)))


def notify(conn, business_id, kind, message):
    section = NOTICE_SECTIONS.get(kind)
    conn.execute(
        """INSERT INTO notifications(business_id,kind,message)
           SELECT id,%s,%s FROM businesses WHERE id=%s AND notifications
           AND (%s::text IS NULL OR (NOT %s::text = ANY(hidden_sections)
                AND (pack='max' OR %s::text = ANY(%s::text[]))))""",
        (kind, message, business_id, section, section, section, sorted(PACK_FEATURES["basic"]))
    )
    from . import whatsapp  # imported here: whatsapp imports core
    if kind in whatsapp.ALERT_KINDS:
        whatsapp.queue(conn, business_id, message)


if __name__ == "__main__":
    validate_runtime()
    migrate()
