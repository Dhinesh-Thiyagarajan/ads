import json
import logging
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from datetime import timedelta
from html import escape
from string import Template
from typing import Literal
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb

from . import admin_api, ads, content_api, core, gpu, growth, growth_api, media, social, themes, totp, whatsapp, workflow
from .ai import Claude, GenerationError, engine, next_run
from .schemas import AIConfig, Choice, Decision, LinkToken, Login, Member, Plan, PostEdit, Profile, Regenerate, Register, Sections, Settings, SetupPassword, TwoFactorCode


log = logging.getLogger("postroom.http")


class JsonLines(logging.Formatter):
    """One JSON object per line, so logs can be searched and shipped to a log service."""
    def format(self, record):
        entry = {"time":self.formatTime(record,"%Y-%m-%dT%H:%M:%S"),"level":record.levelname,"logger":record.name,
                 "message":record.getMessage()}
        entry.update(getattr(record,"fields",{}))
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry,default=str)


@asynccontextmanager
async def lifespan(app):
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLines())
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False
    core.validate_runtime()
    core.MEDIA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    yield


app = FastAPI(title="Postroom", docs_url=None, redoc_url=None, openapi_url=None,lifespan=lifespan)
app.include_router(growth_api.router)
app.include_router(admin_api.router)
app.include_router(content_api.router)
DIST = core.ROOT / "frontend/dist"


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # Every response carries an id that also appears in the log line, so a client's error report can be traced.
    request_id = request.headers.get("x-request-id","")
    if not re.fullmatch(r"[A-Za-z0-9-]{8,64}",request_id):
        request_id = secrets.token_hex(8)
    started = time.perf_counter()
    response = await checked(request, call_next)
    response.headers["X-Request-ID"] = request_id
    if request.url.path.startswith("/api/") or response.status_code >= 500:
        log.info("request",extra={"fields":{"id":request_id,"method":request.method,"path":request.url.path,
                                            "status":response.status_code,"ms":round((time.perf_counter()-started)*1000)}})
    return response


async def checked(request, call_next):
    if request.method not in {"GET","HEAD","OPTIONS"} and not request.url.path.startswith("/api/webhooks/"):
        if request.headers.get("origin") != core.ORIGIN or request.headers.get("x-postroom") != "1":
            return JSONResponse({"detail":"Request origin could not be verified."},status_code=403)
    size = request.headers.get("content-length")
    max_length = media.LIMIT + 65_536 if request.headers.get("content-type","").startswith("multipart/form-data") else 96_000
    if size and (not size.isdigit() or len(size)>10 or int(size)>max_length):
        return JSONResponse({"detail":"Request body is too large."},status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if core.ORIGIN.startswith("https://"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    text = "; ".join(f"{item['loc'][-1]}: {item['msg']}" for item in exc.errors()[:4])
    return JSONResponse({"detail":text},status_code=422)


@app.get("/api/health")
def health():
    with core.db() as conn:
        migration = conn.execute("SELECT max(version) AS latest FROM migrations").fetchone()
    return {"status":"ok","database":"postgresql","migration":migration["latest"],"registration":core.self_serve()}


@app.get("/api/status")
def status():
    """For uptime monitors: 200 when everything runs, 503 with the problems otherwise."""
    try:
        problems = core.health_problems()
    except Exception:
        problems = ["database unavailable"]
    return JSONResponse({"status":"degraded" if problems else "ok","problems":problems},status_code=503 if problems else 200)


LEGAL_STYLE = ("body{font:16px/1.6 system-ui,sans-serif;color:#1d2b26;background:#fdf8ee;max-width:720px;margin:0 auto;padding:32px 20px 64px}"
               "h1{font-size:30px;margin:0 0 4px}h2{font-size:19px;margin-top:28px}.muted{color:#66716c}a{color:#17614a}"
               "nav{margin-bottom:28px;font-weight:600}")


@app.get("/privacy",response_class=HTMLResponse)
@app.get("/terms",response_class=HTMLResponse)
def legal(request: Request):
    """The privacy policy and terms; company details come from the environment."""
    name = request.url.path.strip("/")
    page = Template((core.ROOT / "backend/legal" / f"{name}.html").read_text(encoding="utf-8"))
    values = {"app":"TwoByte Ads","company":os.getenv("LEGAL_NAME") or "[company name]",
              "address":os.getenv("LEGAL_ADDRESS") or "[registered address]",
              "email":os.getenv("SUPPORT_EMAIL") or "[contact email]",
              "updated":os.getenv("LEGAL_UPDATED") or "[date]"}
    body = re.sub(r"<!--.*?-->","",page.safe_substitute({key:escape(value) for key,value in values.items()}),flags=re.S)
    title = "Privacy policy" if name == "privacy" else "Terms of service"
    return HTMLResponse(f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                        f"<title>{title} · TwoByte Ads</title><style>{LEGAL_STYLE}</style><body><nav><a href='/'>TwoByte Ads</a></nav>{body}")


LOOPBACK = {"127.0.0.1","::1","localhost"}


@app.get("/api/demo-logins")
def demo_logins(request: Request):
    """Demo accounts for the sign-in page, on a local machine only.

    Needs DEMO_LOGINS_FILE in the environment, and both the caller and the address in the browser must be this
    computer, so the list never appears through a tunnel or on a server."""
    path = os.getenv("DEMO_LOGINS_FILE","")
    host = (request.headers.get("host") or "").rsplit(":",1)[0].strip("[]")
    caller = request.client.host if request.client else ""
    if not path or caller not in LOOPBACK or host not in LOOPBACK:
        return []
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError,ValueError):
        return []
    return [{key:str(row.get(key,"")) for key in ("label","email","password")} for row in rows if isinstance(row,dict)][:10]


@app.post("/api/auth/register",status_code=201)
def register(body: Register,request: Request,response: Response):
    if not core.self_serve():
        raise HTTPException(403,"Registration is disabled. Ask your account manager for an invite.")
    core.rate_limit("registration:" + (request.client.host if request.client else "unknown"),10,900)
    with core.db() as conn:
        actor = conn.execute(
            """INSERT INTO users(name,email,password_hash) VALUES (%s,%s,%s)
               ON CONFLICT DO NOTHING RETURNING id,name,email""",
            (body.name,body.email,core.PASSWORDS.hash(body.password))
        ).fetchone()
        if not actor:
            raise HTTPException(409,"An account is already registered with this email.")
        core.new_session(conn,response,actor["id"])
        return actor


@app.post("/api/auth/login")
def login(body: Login,request: Request,response: Response):
    key = request.client.host if request.client else "unknown"
    core.rate_limit("auth-ip:" + key,30,900)
    core.rate_limit("auth-user:" + core.digest(body.email),8,900)
    with core.db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=%s",(body.email,)).fetchone()
        valid = core.matches_password(body.password,row["password_hash"] if row else core.DUMMY_HASH)
        if not row or not valid:
            raise HTTPException(401,"Email or password is incorrect.")
        if row["totp_enabled"]:
            if not body.code:
                return JSONResponse({"detail":"Enter the 6-digit code from your authenticator app.","needs_code":True},status_code=401)
            step = totp.verify(two_factor_secret(row),body.code,row["totp_last_step"])
            if step is None:
                return JSONResponse({"detail":"That code is not valid. Check the time on your phone and try the newest code.",
                                     "needs_code":True},status_code=401)
            conn.execute("UPDATE users SET totp_last_step=%s WHERE id=%s",(step,row["id"]))
        core.new_session(conn,response,row["id"])
        return {key:row[key] for key in ("id","name","email")}


def two_factor_secret(row):
    return core.cipher().decrypt(row["totp_secret"].encode()).decode()


@app.post("/api/auth/2fa/setup")
def two_factor_setup(request: Request):
    """A new secret to add to an authenticator app. It only takes effect once a code from it is confirmed."""
    with core.db() as conn:
        actor = core.user(conn,request)
        row = conn.execute("SELECT totp_enabled FROM users WHERE id=%s",(actor["id"],)).fetchone()
        if row["totp_enabled"]:
            raise HTTPException(409,"Two-factor sign-in is already on.")
        secret = totp.new_secret()
        conn.execute("UPDATE users SET totp_secret=%s WHERE id=%s",(core.cipher().encrypt(secret.encode()).decode(),actor["id"]))
        return {"secret":secret,"uri":totp.setup_uri(secret,actor["email"],"TwoByte Ads")}


@app.post("/api/auth/2fa/{action}")
def two_factor_toggle(action: str,body: TwoFactorCode,request: Request):
    if action not in {"enable","disable"}:
        raise HTTPException(404,"Unknown action.")
    with core.db() as conn:
        actor = core.user(conn,request)
        core.rate_limit(f"2fa:{actor['id']}",10,900)
        row = conn.execute("SELECT * FROM users WHERE id=%s FOR UPDATE",(actor["id"],)).fetchone()
        if not row["totp_secret"] or row["totp_enabled"] == (action == "enable"):
            raise HTTPException(409,"Start two-factor setup first." if action == "enable" else "Two-factor sign-in is already off.")
        step = totp.verify(two_factor_secret(row),body.code,row["totp_last_step"])
        if step is None:
            raise HTTPException(422,"That code is not valid. Try the newest code from your app.")
        conn.execute("UPDATE users SET totp_enabled=%s,totp_last_step=%s,totp_secret=CASE WHEN %s THEN totp_secret END WHERE id=%s",
                     (action == "enable",step,action == "enable",actor["id"]))
        if action == "enable":
            # Other signed-in devices must sign in again with a code.
            conn.execute("DELETE FROM sessions WHERE user_id=%s AND token_hash<>%s",(actor["id"],core.session_hash(request)))
    return {"ok":True}


@app.post("/api/auth/logout")
def logout(request: Request,response: Response):
    with core.db() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=%s",(core.session_hash(request),))
    response.delete_cookie(core.COOKIE)
    return {"ok":True}


@app.post("/api/auth/password")
def password(body: dict,request: Request):
    current,new = body.get("current"),body.get("password")
    if not isinstance(current,str) or not isinstance(new,str) or len(current)>256 or not 12<=len(new)<=256:
        raise HTTPException(422,"Enter the current password and a new password of 12–256 characters.")
    with core.db() as conn:
        actor = core.user(conn,request)
        core.rate_limit(f"password:{actor['id']}",8,900)
        row = conn.execute("SELECT password_hash FROM users WHERE id=%s FOR UPDATE",(actor["id"],)).fetchone()
        if not core.matches_password(current,row["password_hash"]):
            raise HTTPException(403,"Current password is incorrect.")
        conn.execute("UPDATE users SET password_hash=%s WHERE id=%s",(core.PASSWORDS.hash(new),actor["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id=%s AND token_hash<>%s",(actor["id"],core.session_hash(request)))
    return {"ok":True}


def valid_link(conn,token,lock=False):
    row = conn.execute(
        """SELECT l.*,u.email,u.name FROM access_links l JOIN users u ON u.id=l.user_id
           WHERE l.token_hash=%s AND l.used_at IS NULL AND l.expires_at>now()""" + (" FOR UPDATE OF l" if lock else ""),
        (core.digest(token),)
    ).fetchone()
    if not row:
        raise HTTPException(404,"This link has expired or was already used. Ask your account manager for a new one.")
    return row


@app.post("/api/auth/link")
def check_link(body: LinkToken,request: Request):
    core.rate_limit("link-ip:" + (request.client.host if request.client else "unknown"),30,900)
    with core.db() as conn:
        row = valid_link(conn,body.token)
        return {"email":row["email"],"name":row["name"],"purpose":row["purpose"]}


@app.post("/api/auth/setup")
def setup_password(body: SetupPassword,request: Request,response: Response):
    core.rate_limit("link-ip:" + (request.client.host if request.client else "unknown"),30,900)
    with core.db() as conn:
        row = valid_link(conn,body.token,lock=True)
        conn.execute("UPDATE access_links SET used_at=now() WHERE token_hash=%s",(row["token_hash"],))
        conn.execute("UPDATE users SET password_hash=%s,activated_at=COALESCE(activated_at,now()) WHERE id=%s",
                     (core.PASSWORDS.hash(body.password),row["user_id"]))
        # A new password signs out every other device.
        conn.execute("DELETE FROM sessions WHERE user_id=%s",(row["user_id"],))
        if conn.execute("SELECT totp_enabled FROM users WHERE id=%s",(row["user_id"],)).fetchone()["totp_enabled"]:
            return {"id":row["user_id"],"name":row["name"],"email":row["email"],"needs_login":True}  # sign in with a code
        core.new_session(conn,response,row["user_id"])
        return {"id":row["user_id"],"name":row["name"],"email":row["email"]}


@app.get("/api/me")
def me(request: Request):
    with core.db() as conn:
        actor = core.user(conn,request)
        if actor["is_admin"]:
            businesses = conn.execute(
                """SELECT b.*,COALESCE(m.role,'admin') AS role FROM businesses b
                   LEFT JOIN members m ON m.business_id=b.id AND m.user_id=%s ORDER BY b.name,b.id""",(actor["id"],)
            ).fetchall()
        else:
            businesses = conn.execute(
                """SELECT b.*,m.role FROM businesses b JOIN members m ON m.business_id=b.id
                   WHERE m.user_id=%s ORDER BY b.id""",(actor["id"],)
            ).fetchall()
        return {"user":actor,"businesses":businesses,"self_serve":core.self_serve(),"support":core.support_contact()}


@app.post("/api/businesses",status_code=201)
def create_business(body: Profile,request: Request,
                    frequency: Literal["off","daily","three_weekly","weekly","custom"]="weekly"):
    with core.db() as conn:
        actor = core.user(conn,request)
        if not (actor["is_admin"] or core.self_serve()):
            raise HTTPException(403,"New clients are added by your account manager.")
        cfg = AIConfig(frequency=frequency)
        zone = Settings(timezone=os.getenv("APP_TIMEZONE","Asia/Kolkata")).timezone
        row = conn.execute("INSERT INTO businesses(name,timezone) VALUES (%s,%s) RETURNING *",(body.name,zone)).fetchone()
        bid = row["id"]
        if not actor["is_admin"]:
            conn.execute("INSERT INTO members VALUES (%s,%s,'owner')",(bid,actor["id"]))
        conn.execute("INSERT INTO profiles(business_id,details) VALUES (%s,%s)",(bid,Jsonb(body.model_dump())))
        conn.execute("INSERT INTO ai_configs VALUES (%s,%s,%s)",(bid,Jsonb(cfg.model_dump()),next_run(cfg,zone)))
        conn.execute("INSERT INTO growth_state(business_id) VALUES (%s) ON CONFLICT DO NOTHING",(bid,))
        if frequency != "off":
            conn.execute(
                """INSERT INTO generation_jobs(business_id,mode,source,count,ready_at)
                   VALUES (%s,'plan','onboarding',%s,now()+interval '90 seconds')""",(bid,cfg.batch_size)
            )
        core.audit(conn,bid,"business.created",actor["id"])
        return dict(row,role="admin" if actor["is_admin"] else "owner")


def safe_accounts(conn,bid):
    return conn.execute(
        """SELECT id,platform,label,external_id,is_default,expires_at,scopes,import_requested_at,imported_at,import_result,
           CASE WHEN expires_at<=now() AND refresh_token IS NULL AND status='connected' THEN 'expired' ELSE status END AS status
           FROM accounts WHERE business_id=%s AND status<>'disconnected' ORDER BY platform,label""",(bid,)
    ).fetchall()


@app.get("/api/businesses/{bid}")
def business(bid: int,request: Request):
    with core.db() as conn:
        row,actor = core.tenant(conn,request,bid)
        profile = conn.execute("SELECT * FROM profiles WHERE business_id=%s",(bid,)).fetchone()
        ai = conn.execute("SELECT settings,next_run_at FROM ai_configs WHERE business_id=%s",(bid,)).fetchone()
        ai["settings"] = AIConfig.model_validate(ai["settings"]).model_dump()
        manages_ai = actor["is_admin"] or (core.self_serve() and row["role"] == "owner")
        if not manages_ai:
            # Clients see when drafts arrive, not which models or servers make them.
            ai["settings"] = {key: ai["settings"][key] for key in ("frequency","custom_days","run_hour","batch_size")}
        ai["editable"] = manages_ai
        states = conn.execute("SELECT status,count(*) FROM posts WHERE business_id=%s AND deleted_at IS NULL GROUP BY status",
                              (bid,)).fetchall()
        # Open work and the last 60 days; older posts load page by page from /posts.
        posts = conn.execute(
            """SELECT * FROM posts WHERE business_id=%s AND deleted_at IS NULL
               AND (status NOT IN ('published','rejected') OR COALESCE(published_at,created_at) > now()-interval '60 days')
               ORDER BY status IN ('published','rejected'),COALESCE(published_at,scheduled_at,created_at) DESC LIMIT 300""",(bid,)
        ).fetchall()
        notices = conn.execute(
            "SELECT * FROM notifications WHERE business_id=%s ORDER BY id DESC LIMIT 30",(bid,)
        ).fetchall()
        jobs = conn.execute(
            "SELECT id,state,mode,source,error,created_at FROM generation_jobs WHERE business_id=%s ORDER BY id DESC LIMIT 12",
            (bid,)
        ).fetchall()
        providers = {platform: all(social.credentials(platform)) for platform in core.ALL_PLATFORMS}
        badges = conn.execute(
            """SELECT (SELECT count(*) FROM comments WHERE business_id=%s AND status IN ('awaiting_approval','failed')) AS comments,
                      (SELECT count(*) FROM ad_campaigns WHERE business_id=%s AND status='awaiting_approval') AS ads""",
            (bid,bid)).fetchone()
        # Badges only count sections the client can see.
        for section in ("comments","ads"):
            if section in row["hidden_sections"] or (section not in core.PACK_FEATURES[row["pack"]] and not actor["is_admin"]):
                badges[section] = 0
        return {"badges":badges,"sandbox":ads.sandbox_enabled(),"business":row,"profile":profile,"ai":ai,"counts":{x["status"]:x["count"] for x in states},
                "posts":posts,"notifications":notices,"jobs":jobs,"accounts":safe_accounts(conn,bid),
                "providers":providers,"public_media_configured":bool(core.MEDIA_ORIGIN),
                "messaging":social.messaging_enabled(),"whatsapp_configured":whatsapp.configured(),"image_themes":themes.choices(conn),
                "gpu":{"plans_ready_by":gpu.ready_by("plan"),"rewrites_ready_by":gpu.ready_by("rewrite")}}


@app.put("/api/businesses/{bid}/profile")
def update_profile(bid: int,body: Profile,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid)
        conn.execute("UPDATE businesses SET name=%s WHERE id=%s",(body.name,bid))
        conn.execute("UPDATE profiles SET details=%s WHERE business_id=%s",(Jsonb(body.model_dump()),bid))
        core.audit(conn,bid,"business.profile_updated",actor["id"])
    return {"ok":True}


@app.put("/api/businesses/{bid}/settings")
def settings(bid: int,body: Settings,request: Request):
    with core.db() as conn:
        row,actor = core.tenant(conn,request,bid,owner=True)
        conn.execute("SELECT id FROM businesses WHERE id=%s FOR UPDATE",(bid,))
        if not core.manages(actor,row):
            body.timezone = row["timezone"]  # clients only choose notifications; the account manager sets the timezone
        conn.execute("UPDATE businesses SET timezone=%s,notifications=%s WHERE id=%s",(body.timezone,body.notifications,bid))
        cfg = conn.execute("SELECT settings FROM ai_configs WHERE business_id=%s FOR UPDATE",(bid,)).fetchone()
        conn.execute("UPDATE ai_configs SET next_run_at=%s WHERE business_id=%s",
                     (next_run(AIConfig.model_validate(cfg["settings"]),body.timezone),bid))
        core.audit(conn,bid,"business.settings_updated",actor["id"])
    return {"ok":True}


@app.get("/api/businesses/{bid}/members")
def list_members(bid: int,request: Request):
    with core.db() as conn:
        core.tenant(conn,request,bid)
        return conn.execute("SELECT u.id,u.email,u.name,m.role,u.activated_at IS NOT NULL AS active FROM members m JOIN users u ON u.id=m.user_id WHERE business_id=%s ORDER BY u.name",
                            (bid,)).fetchall()


@app.post("/api/businesses/{bid}/members")
def add_member(bid: int,body: Member,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,admin=True)
        core.rate_limit(f"invite:{actor['id']}",30,3600)
        row,link = core.invite_user(conn,body.email,body.name or body.email.split("@")[0],actor["id"])
        conn.execute("INSERT INTO members VALUES (%s,%s,'editor') ON CONFLICT DO NOTHING",(bid,row["id"]))
        core.audit(conn,bid,"team.member_added",actor["id"],member_id=row["id"])
    return {"ok":True,"link":link}


@app.put("/api/businesses/{bid}/sections")
def hide_sections(bid: int,body: Sections,request: Request):
    """Turns sections off for a client. Set by the account manager; hiding never stops safety work such as ad caps."""
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,admin=True)
        conn.execute("UPDATE businesses SET hidden_sections=%s WHERE id=%s",(body.hidden,bid))
        core.audit(conn,bid,"business.sections_updated",actor["id"],hidden=body.hidden)
    return {"ok":True}


@app.delete("/api/businesses/{bid}/members/{uid}")
def remove_member(bid: int,uid: int,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,admin=True)
        conn.execute("DELETE FROM members WHERE business_id=%s AND user_id=%s AND role='editor'",(bid,uid))
        core.audit(conn,bid,"team.member_removed",actor["id"],member_id=uid)
    return {"ok":True}


@app.put("/api/businesses/{bid}/ai")
def configure_ai(bid: int,body: AIConfig,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,admin=True)
        row = conn.execute("SELECT timezone FROM businesses WHERE id=%s FOR SHARE",(bid,)).fetchone()
        conn.execute("UPDATE ai_configs SET settings=%s,next_run_at=%s WHERE business_id=%s",
                     (Jsonb(body.model_dump()),next_run(body,row["timezone"]),bid))
        if body.frequency=="off":
            conn.execute(
                """UPDATE generation_jobs SET state='cancelled'
                   WHERE business_id=%s AND source IN ('onboarding','recurring') AND state='queued'""",(bid,)
            )
        core.audit(conn,bid,"ai.configured",actor["id"])
    return {"ok":True}


@app.get("/api/businesses/{bid}/ai/health")
def ai_health(bid: int,request: Request):
    """Checks the saved settings."""
    return check_ai(bid,request,None)


@app.post("/api/businesses/{bid}/ai/health")
def ai_health_draft(bid: int,body: AIConfig,request: Request):
    """Checks settings as they are on screen, before they are saved."""
    return check_ai(bid,request,body)


def check_ai(bid,request,draft):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,admin=True)
        row = conn.execute(
            """SELECT c.settings,p.reference_id FROM ai_configs c JOIN profiles p USING (business_id)
               WHERE business_id=%s""",(bid,)
        ).fetchone()
        cfg = draft or AIConfig.model_validate(row["settings"])
    core.rate_limit(f"ai-health:{actor['id']}",20,60)
    try:
        name = {"claude":cfg.claude_model,"server":cfg.server_model}.get(cfg.text_engine,cfg.model)
        models = engine(cfg).models()
        ready = {"claude":f"Claude ({name}) is signed in and ready.","server":f"The model server is serving {name}."}
        missing = "is not served by the model server." if cfg.text_engine == "server" else "is not installed."
        text = {"ok":name in models,"models":models,
                "message":ready.get(cfg.text_engine,f"{name} is ready.") if name in models else f"{name} {missing}"}
    except GenerationError as exc:
        text = {"ok":False,"models":[],"message":str(exc)}
    reference_ready = row["reference_id"] is not None
    image = {"ok":reference_ready,"message":"Uploaded reference artwork is ready." if reference_ready
             else "No artwork uploaded yet: add a reference image in Business profile, or choose another image engine.","models":[]}
    if cfg.image_mode == "claude":
        try:
            ready = cfg.claude_model in Claude(cfg).models()
            image = {"ok":ready,"models":[],"message":f"Claude ({cfg.claude_model}) will draw vector artwork."}
        except GenerationError as exc:
            image = {"ok":False,"models":[],"message":str(exc)}
    elif cfg.image_mode == "comfyui":
        try:
            models = media.ComfyUI(cfg).checkpoints()
            image = {"ok":cfg.image_model in models,"models":models,
                     "message":f"{cfg.image_model} is ready." if cfg.image_model in models
                     else f"{cfg.image_model} was not found in ComfyUI's {'checkpoints' if cfg.image_family == 'sdxl' else 'diffusion_models'} folder."}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            image = {"ok":False,"models":[],"message":"ComfyUI is unavailable."}
    return {"text":text,"image":image}


@app.post("/api/businesses/{bid}/plan",status_code=202)
def generate_plan(bid: int,body: Plan,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid)
        core.rate_limit(f"generate:{actor['id']}",20,3600)
        theme = themes.check(conn,body.theme)
        job = conn.execute(
            """INSERT INTO generation_jobs(business_id,mode,days,count,theme) VALUES (%s,'plan',%s,%s,%s)
               ON CONFLICT DO NOTHING RETURNING id,state""",(bid,body.days,body.count,theme)
        ).fetchone()
        if not job:
            job = conn.execute(
                """UPDATE generation_jobs SET ready_at=now(),days=%s,count=%s,theme=%s,source='manual'
                   WHERE business_id=%s AND mode='plan' AND state='queued' AND source='onboarding' RETURNING id,state""",
                (body.days,body.count,theme,bid)
            ).fetchone()
        if not job:
            raise HTTPException(409,"A content plan is already being generated.")
        core.audit(conn,bid,"generation.requested",actor["id"],job_id=job["id"],theme=theme)
        return job


@app.get("/api/businesses/{bid}/posts/{pid}")
def get_post(bid: int,pid: int,request: Request):
    with core.db() as conn:
        core.tenant(conn,request,bid)
        row = workflow.post_row(conn,bid,pid)
        history = conn.execute("""SELECT a.action,a.details,a.created_at,u.name AS actor FROM audit a LEFT JOIN users u ON u.id=a.user_id
                                  WHERE a.business_id=%s AND a.post_id=%s ORDER BY a.id DESC LIMIT 50""",(bid,pid)).fetchall()
        return {**row,"history":history}


@app.put("/api/businesses/{bid}/posts/{pid}")
def edit_post(bid: int,pid: int,body: PostEdit,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid)
        return workflow.edit(conn,workflow.post_row(conn,bid,pid,True),body,actor["id"])


@app.post("/api/businesses/{bid}/posts/{pid}/approve")
@app.post("/api/businesses/{bid}/posts/{pid}/reject")
def decide_post(bid: int,pid: int,body: Decision,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid)
        decision = "approve" if request.url.path.endswith("/approve") else "reject"
        return workflow.decide(conn,workflow.post_row(conn,bid,pid,True),body.revision,decision,actor["id"],body.reason)


@app.post("/api/businesses/{bid}/posts/{pid}/regenerate/{mode}",status_code=202)
def regenerate_post(bid: int,pid: int,mode: str,body: Regenerate,request: Request):
    if mode not in {"caption","image","carousel"}:
        raise HTTPException(404,"Generation mode does not exist.")
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid)
        core.rate_limit(f"generate:{actor['id']}",20,3600)
        row = workflow.post_row(conn,bid,pid,True)
        if mode == "carousel" and row["platform"] == "google_business":
            raise HTTPException(422,"Google Business Profile posts have one image.")
        if body.theme is not None and mode == "caption":
            raise HTTPException(422,"Choose an image theme when regenerating the image or making a carousel.")
        return workflow.queue_regeneration(conn,row,mode,body.revision,actor["id"],body.instructions,
                                           themes.check(conn,body.theme))


@app.delete("/api/businesses/{bid}/posts/{pid}")
def delete_post(bid: int,pid: int,revision: int,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid)
        row = workflow.post_row(conn,bid,pid,True)
        workflow.assert_revision(row,revision)
        if row["status"] not in {"draft","awaiting_approval","rejected"}:
            raise HTTPException(409,"Reject this post before deleting it.")
        workflow.cancel_publication(conn,pid)
        conn.execute("UPDATE posts SET deleted_at=now() WHERE id=%s",(pid,))
        core.audit(conn,bid,"post.deleted",actor["id"],pid)
    return {"ok":True}


@app.post("/api/businesses/{bid}/media/{kind}",status_code=201)
def upload_media(bid: int,kind: str,request: Request,file: UploadFile = File(...)):
    # A poster logo is stored like a logo (keeping its transparency) but doesn't replace the brand's.
    if kind not in {"creative","logo","reference","library","poster_logo","poster_image"}:
        raise HTTPException(404,"Unknown media type.")
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid)
        core.rate_limit(f"media:{actor['id']}",40,3600)
        try:
            image = media.decode_image(file.file.read(media.LIMIT+1))
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
        stored = "logo" if kind == "poster_logo" else kind
        if kind == "poster_image":  # an image added to one poster: a cut-out keeps its transparency, a photo is a JPEG
            image.thumbnail((2000,2000))
            stored = "logo" if image.getchannel("A").getextrema()[0] < 255 else "creative"
        item = media.write_media(conn,bid,stored,image,{"engine":"upload","name":(file.filename or "")[-120:]})
        if kind == "library":
            conn.execute("UPDATE media SET label=%s WHERE id=%s",(os.path.splitext(file.filename or "")[0][:120],item["id"]))
        if kind in {"logo","reference"}:
            field = "logo_id" if kind=="logo" else "reference_id"
            conn.execute(f"UPDATE profiles SET {field}=%s WHERE business_id=%s",(item["id"],bid))
        core.audit(conn,bid,"media.uploaded",actor["id"],media_id=item["id"],kind=kind)
        return item


@app.get("/api/businesses/{bid}/media/{mid}")
def private_media(bid: int,mid: int,request: Request):
    with core.db() as conn:
        core.tenant(conn,request,bid)
        return FileResponse(media.media_file(conn,bid,mid))


@app.get("/public/media/{bid}/{mid}")
def public_media(bid: int,mid: int,expires: int,sig: str):
    if not core.MEDIA_ORIGIN or not time.time() < expires <= time.time()+3601 or not secrets.compare_digest(sig,media.media_signature(bid,mid,expires)):
        raise HTTPException(404,"Image not found.")
    with core.db() as conn:
        return FileResponse(media.media_file(conn,bid,mid),media_type="image/jpeg",
                            headers={"Cache-Control":"private, max-age=300"})


@app.post("/api/businesses/{bid}/notifications/read")
def read_notifications(bid: int,request: Request):
    with core.db() as conn:
        core.tenant(conn,request,bid)
        conn.execute("UPDATE notifications SET read_at=now() WHERE business_id=%s AND read_at IS NULL",(bid,))
    return {"ok":True}


@app.post("/api/businesses/{bid}/oauth/{provider}")
def oauth_start(bid: int,provider: str,request: Request):
    if provider not in core.ALL_PLATFORMS and provider not in ads.PROVIDERS:
        raise HTTPException(404,"Unknown platform.")
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,owner=True)
        core.rate_limit(f"oauth:{actor['id']}",20,3600)
        state = secrets.token_urlsafe(32)
        try:
            url = (ads.authorization_url if provider in ads.PROVIDERS else social.authorization_url)(provider,state)
        except social.SocialError as exc:
            raise HTTPException(503,str(exc)) from exc
        conn.execute("INSERT INTO oauth_states VALUES (%s,%s,%s,%s,%s)",
                     (core.digest(state),core.session_hash(request),bid,provider,core.utcnow()+timedelta(minutes=10)))
        return {"url":url}


def redirect_accounts(bid, view="accounts", **params):
    return RedirectResponse(f"/?{urlencode({'view':view,'business':bid} | params)}",status_code=303)


@app.get("/api/oauth/{provider}/callback")
def oauth_end(provider: str,request: Request,state: str="",code: str="",error: str=""):
    with core.db() as conn:
        row = conn.execute(
            """DELETE FROM oauth_states WHERE state_hash=%s AND session_hash=%s AND provider=%s AND expires_at>now()
               RETURNING business_id""",(core.digest(state),core.session_hash(request),provider)
        ).fetchone()
        if not row:
            raise HTTPException(400,"OAuth state is invalid or expired.")
        bid = row["business_id"]
        _,actor = core.tenant(conn,request,bid,owner=True)
    view = "ads" if provider in ads.PROVIDERS else "accounts"
    if error or not code:
        return redirect_accounts(bid,view,error="Authorization was cancelled or declined.")
    try:
        choices = (ads.exchange if provider in ads.PROVIDERS else social.exchange)(provider,code)
        if not choices:
            return redirect_accounts(bid,view,error="No eligible accounts were returned. Check the platform permissions and account role.")
    except (social.SocialError,KeyError,TypeError,ValueError) as exc:
        message = str(exc) if isinstance(exc,social.SocialError) else "The platform returned an incomplete authorization response."
        return redirect_accounts(bid,view,error=message)
    with core.db() as conn:
        encrypted = core.cipher().encrypt(json.dumps([asdict(x) for x in choices]).encode()).decode()
        row = conn.execute(
            """INSERT INTO oauth_choices(session_hash,business_id,provider,encrypted,expires_at)
               VALUES (%s,%s,%s,%s,now()+interval '10 minutes') RETURNING id""",
            (core.session_hash(request),bid,provider,encrypted)
        ).fetchone()
        core.audit(conn,bid,"oauth.authorized",actor["id"],provider=provider)
    return redirect_accounts(bid,view,choice=row["id"])


def oauth_choices(conn,request,bid,choice,lock=False):
    row = conn.execute(
        """SELECT * FROM oauth_choices WHERE id=%s AND business_id=%s AND session_hash=%s AND expires_at>now()""" +
        (" FOR UPDATE" if lock else ""),(choice,bid,core.session_hash(request))
    ).fetchone()
    if not row:
        raise HTTPException(404,"The account selection expired. Reconnect to try again.")
    return row,json.loads(core.cipher().decrypt(row["encrypted"].encode()))


@app.get("/api/businesses/{bid}/oauth/choices/{choice}")
def get_choices(bid: int,choice: int,request: Request):
    with core.db() as conn:
        core.tenant(conn,request,bid,owner=True)
        row,choices = oauth_choices(conn,request,bid,choice)
        return [{"platform":row["provider"],"label":item["label"],"index":index} for index,item in enumerate(choices)]


@app.post("/api/businesses/{bid}/oauth/choices/{choice}")
def save_choice(bid: int,choice: int,body: Choice,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,owner=True)
        conn.execute("SELECT 1 FROM businesses WHERE id=%s FOR UPDATE",(bid,))
        row,choices = oauth_choices(conn,request,bid,choice,True)
        if body.choice>=len(choices):
            raise HTTPException(404,"Account choice not found.")
        item = choices[body.choice]
        provider = row["provider"]
        if provider in ads.PROVIDERS:
            cipher = core.cipher()
            account = conn.execute(
                """INSERT INTO ad_accounts(business_id,provider,external_id,label,currency,token,refresh_token,expires_at,details)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (business_id,provider,external_id) DO UPDATE SET label=excluded.label,token=excluded.token,
                     refresh_token=excluded.refresh_token,expires_at=excluded.expires_at,details=excluded.details,
                     currency=excluded.currency,status='connected' RETURNING id""",
                (bid,provider,item["external_id"],item["label"],item["currency"],cipher.encrypt(item["token"].encode()).decode(),
                 cipher.encrypt(item["refresh_token"].encode()).decode() if item["refresh_token"] else None,
                 item["expires_at"],Jsonb(item["details"]))).fetchone()
            conn.execute("DELETE FROM oauth_choices WHERE id=%s",(choice,))
            core.audit(conn,bid,"ads.account_connected",actor["id"],account_id=account["id"],provider=provider)
            return account
        is_default = not conn.execute("SELECT 1 FROM accounts WHERE business_id=%s AND platform=%s AND is_default",
                                      (bid,provider)).fetchone()
        cipher = core.cipher()
        access = cipher.encrypt(item["token"].encode()).decode()
        refresh = cipher.encrypt(item["refresh_token"].encode()).decode() if item["refresh_token"] else None
        account = conn.execute(
            """INSERT INTO accounts(business_id,platform,external_id,label,token,refresh_token,expires_at,scopes,is_default,meta_user_id)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (business_id,platform,external_id) DO UPDATE SET label=excluded.label,token=excluded.token,
                 refresh_token=excluded.refresh_token,expires_at=excluded.expires_at,scopes=excluded.scopes,
                 is_default=(accounts.is_default OR excluded.is_default),status='connected',
                 meta_user_id=excluded.meta_user_id RETURNING id""",
            (bid,provider,item["external_id"],item["label"],access,refresh,item["expires_at"],item["scopes"],is_default,
             item.get("owner_id",""))
        ).fetchone()
        conn.execute("DELETE FROM oauth_choices WHERE id=%s",(choice,))
        core.audit(conn,bid,"account.connected",actor["id"],account_id=account["id"],provider=provider)
        return account


@app.post("/api/businesses/{bid}/accounts/{aid}/{action}")
def manage_account(bid: int,aid: int,action: str,request: Request):
    if action not in {"default","disconnect"}:
        raise HTTPException(404,"Unknown account action.")
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,owner=True)
        conn.execute("SELECT 1 FROM businesses WHERE id=%s FOR UPDATE",(bid,))
        row = conn.execute("SELECT platform FROM accounts WHERE id=%s AND business_id=%s AND status<>'disconnected' FOR UPDATE",(aid,bid)).fetchone()
        if not row:
            raise HTTPException(404,"Account not found.")
        if action=="default":
            conn.execute("UPDATE accounts SET is_default=false WHERE business_id=%s AND platform=%s AND is_default",(bid,row["platform"]))
            conn.execute("UPDATE accounts SET is_default=true WHERE id=%s AND status='connected'",(aid,))
        else:
            if conn.execute("SELECT 1 FROM posts WHERE account_id=%s AND status='publishing'",(aid,)).fetchone():
                raise HTTPException(409,"A post is currently publishing to this account.")
            conn.execute("UPDATE accounts SET token=NULL,refresh_token=NULL,is_default=false,status='disconnected' WHERE id=%s",(aid,))
        core.audit(conn,bid,"account." + action,actor["id"],account_id=aid)
        return {"ok":True}


@app.get("/api/businesses/{bid}/analytics")
def analytics(bid: int,request: Request):
    with core.db() as conn:
        core.tenant(conn,request,bid,feature="analytics")
        return conn.execute(
            """SELECT p.id,p.platform,p.topic,p.published_at,p.external_id,m.values,m.collected_at
              FROM posts p LEFT JOIN metrics m ON m.post_id=p.id
              WHERE p.business_id=%s AND p.status='published' ORDER BY p.published_at DESC LIMIT 200""",(bid,)
        ).fetchall()


@app.get("/api/businesses/{bid}/analytics/overview")
def analytics_overview(bid: int,request: Request):
    """Account numbers from Meta over time, the followers' demographics and the best hours to post."""
    with core.db() as conn:
        core.tenant(conn,request,bid,feature="analytics")
        timezone = conn.execute("SELECT timezone FROM businesses WHERE id=%s",(bid,)).fetchone()["timezone"]
        accounts = conn.execute(
            """SELECT id,platform,label,scopes FROM accounts WHERE business_id=%s AND status='connected'
               AND platform IN ('facebook','instagram') ORDER BY id""",(bid,)).fetchall()
        history = conn.execute(
            """SELECT account_id,day,stats FROM account_stats WHERE business_id=%s AND day > current_date - 90
               ORDER BY day""",(bid,)).fetchall()
        found = growth.audience(conn,bid)
        hours,source = growth.best_hours(conn,bid,timezone)
    return {"accounts":[{"id":a["id"],"platform":a["platform"],"label":a["label"],"insights":social.has_insights(a),
                         "history":[{"day":h["day"].isoformat(),**h["stats"]} for h in history if h["account_id"]==a["id"]]}
                        for a in accounts],
            "audience":{dimension:growth.shares(values,8) for dimension,values in found.items()},
            "audience_summary":growth.audience_text(found),"best_hours":hours,"hours_source":source}


@app.post("/api/businesses/{bid}/analytics/{pid}")
def refresh_metrics(bid: int,pid: int,request: Request):
    with core.db() as conn:
        _,actor = core.tenant(conn,request,bid,feature="analytics")
        post = workflow.post_row(conn,bid,pid)
        if post["status"]!="published":
            raise HTTPException(409,"Metrics are available after publication.")
        account = conn.execute("SELECT * FROM accounts WHERE business_id=%s AND id=%s AND status='connected'",
                               (bid,post["account_id"])).fetchone()
        if not account:
            raise HTTPException(409,"Reconnect the publishing account to request metrics.")
    core.rate_limit(f"metrics:{actor['id']}",30,300)
    try:
        token,_ = social.refreshed(account)
        values = social.insights(post["platform"],post["external_id"],account,token)
    except social.SocialError as exc:
        if exc.expired:
            with core.db() as conn:
                updated = conn.execute("UPDATE accounts SET status='expired' WHERE id=%s AND token=%s AND status='connected'",
                                       (account["id"],account["token"])).rowcount
                if updated:
                    core.notify(conn,bid,"account_expired",f"Reconnect {account['label']} to request metrics.")
        raise HTTPException(502,str(exc)) from exc
    with core.db() as conn:
        conn.execute("""INSERT INTO metrics(business_id,post_id,values) VALUES (%s,%s,%s)
                        ON CONFLICT(post_id) DO UPDATE SET values=excluded.values,collected_at=now()""",
                     (bid,pid,Jsonb(values)))
    return values


if (DIST / "assets").is_dir():
    app.mount("/assets",StaticFiles(directory=DIST / "assets"),name="assets")


@app.get("/")
def homepage():
    return FileResponse(DIST / "index.html")
