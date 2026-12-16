"""When the AI models are available, and starting or stopping the RunPod pod that serves them.

Three ways to run, chosen by the environment:
- Local or always-on GPU (no GPU_WINDOWS, no RunPod): generate whenever work is queued.
- RunPod on demand (RUNPOD_* set, no GPU_WINDOWS): start the pod when work is queued, stop it once idle.
- RunPod in windows (GPU_WINDOWS set): one main window for everything (e.g. at night) and optional short
  GPU_QUICK_WINDOWS that only handle rewrites and redraws, so the GPU is paid for a fixed time each day.

The server keeps all state (the job queue, results, ids); the pod only runs the models and can be stopped
or lost at any time. Unfinished work waits for the next window.
"""

import logging
import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx

from . import core

log = logging.getLogger("postroom.gpu")
API = "https://api.runpod.io/v2"
RUNNING = {"RUNNING"}
BOOTING = {"PROVISIONING", "STARTING"}


def zone():
    return ZoneInfo(os.getenv("APP_TIMEZONE", "Asia/Kolkata"))


def parse(spec):
    """'01:00-03:00, 13:00-13:30' -> [(time(1), time(3)), (time(13), time(13,30))]. A window may cross midnight."""
    windows = []
    for part in filter(None, (piece.strip() for piece in (spec or "").split(","))):
        start, _, end = part.partition("-")
        try:
            windows.append((time.fromisoformat(start.strip()), time.fromisoformat(end.strip())))
        except ValueError:
            raise RuntimeError(f"Unreadable GPU window {part!r}; use HH:MM-HH:MM.")
    return windows


def windows():
    return {"main": parse(os.getenv("GPU_WINDOWS", "")), "quick": parse(os.getenv("GPU_QUICK_WINDOWS", ""))}


def scheduled():
    return bool(windows()["main"])


def occurrences(window, now):
    """The start and end of this window today and on the days around it, as aware datetimes."""
    start, end = window
    local = now.astimezone(zone())
    for days in (-1, 0, 1):
        day = local.date() + timedelta(days=days)
        begins = datetime.combine(day, start, zone())
        ends = datetime.combine(day + timedelta(days=1) if end <= start else day, end, zone())
        yield begins, ends


def current(now=None):
    """('main' or 'quick', end of the window) when the GPU may run now; ('always', None) without windows;
    (None, None) between windows."""
    if not scheduled():
        return "always", None
    now = now or core.utcnow()
    for kind in ("main", "quick"):
        for window in windows()[kind]:
            for begins, ends in occurrences(window, now):
                if begins <= now < ends:
                    return kind, ends
    return None, None


def ready_by(kind, now=None):
    """When queued work of this kind ('plan' or 'rewrite') will be done: the end of the window that will run it.
    None when the GPU isn't on a schedule."""
    if not scheduled():
        return None
    now = now or core.utcnow()
    allowed = ["main"] + (["quick"] if kind == "rewrite" else [])
    ends = [ends for name in allowed for window in windows()[name]
            for _, ends in occurrences(window, now) if ends > now]
    return min(ends) if ends else None


# ---------- the RunPod pod ----------

def pod_configured():
    return bool(os.getenv("RUNPOD_API_KEY") and os.getenv("RUNPOD_POD_ID"))


def request(method, path="", **kwargs):
    url = f"{API}/pods/{os.environ['RUNPOD_POD_ID']}{path}"
    with httpx.Client(timeout=30, trust_env=False) as client:
        response = client.request(method, url, headers={"Authorization": "Bearer " + os.environ["RUNPOD_API_KEY"]}, **kwargs)
    response.raise_for_status()
    return response.json() if response.content else {}


def pod_status():
    return request("GET").get("status", "")


def models_ready():
    """Every URL in GPU_READY_URLS answers (for example the model server's /v1/models and ComfyUI's
    /system_stats). A pod reported as RUNNING can still be loading its models."""
    urls = [url.strip() for url in os.getenv("GPU_READY_URLS", "").split(",") if url.strip()]
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            return all(client.get(url).status_code == 200 for url in urls)
    except httpx.HTTPError:
        return False


def state(conn):
    conn.execute("INSERT INTO gpu_state(id) VALUES (1) ON CONFLICT DO NOTHING")
    return conn.execute("SELECT * FROM gpu_state WHERE id=1 FOR UPDATE").fetchone()


def ensure_running(until=None):
    """True when the models can take work now. Otherwise starts the pod (once) and returns False until it is ready.

    The pod is started with RunPod's own automatic stop time as a safety net, so it shuts down even if this
    server goes away: the end of the window, or two hours for on-demand use."""
    if not pod_configured():
        return True
    try:
        status = pod_status()
        if status in RUNNING:
            ready = models_ready()
            with core.db() as conn:
                state(conn)
                conn.execute("UPDATE gpu_state SET last_work_at=now(),status=%s WHERE id=1", ("ready" if ready else "loading",))
            return ready
        if status in BOOTING:
            return False
        stop_at = (until or core.utcnow() + timedelta(hours=2)) + timedelta(minutes=15)
        request("POST", "/action", json={"action": "start", "stopAt": stop_at.isoformat()})
        with core.db() as conn:
            state(conn)
            conn.execute("UPDATE gpu_state SET started_at=now(),last_work_at=now(),status='starting',ours=true WHERE id=1")
        log.info("Started the GPU pod (automatic stop at %s)", stop_at.isoformat())
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("Could not start the GPU pod: %s", exc)
    return False


def stop(reason):
    """Stop the pod if this server started it."""
    if not pod_configured():
        return False
    with core.db() as conn:
        row = state(conn)
        if not row["ours"]:
            return False
    try:
        if pod_status() in RUNNING | BOOTING:
            request("POST", "/action", json={"action": "stop"})
            log.info("Stopped the GPU pod: %s", reason)
    except httpx.HTTPError as exc:
        log.warning("Could not stop the GPU pod: %s", exc)
        return False
    with core.db() as conn:
        state(conn)
        conn.execute("UPDATE gpu_state SET ours=false,status='stopped',stopped_at=now() WHERE id=1")
    return True


def idle():
    """Called when there is no work: stop a pod we started once it has been idle for GPU_IDLE_MINUTES."""
    if not pod_configured():
        return
    with core.db() as conn:
        row = state(conn)
    minutes = float(os.getenv("GPU_IDLE_MINUTES", "5"))
    if row["ours"] and (row["last_work_at"] is None or row["last_work_at"] < core.utcnow() - timedelta(minutes=minutes)):
        stop("idle")


def worked():
    if pod_configured():
        with core.db() as conn:
            state(conn)
            conn.execute("UPDATE gpu_state SET last_work_at=now() WHERE id=1")
