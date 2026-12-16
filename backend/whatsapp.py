"""WhatsApp alerts and one-tap review links.

Messages go into the outbox table and the publication worker sends them through the WhatsApp Cloud API.
Without WHATSAPP_TOKEN and WHATSAPP_PHONE_ID the outbox runs as a sandbox: messages are marked "sandbox"
and shown to the admin instead of being sent.

Business-initiated WhatsApp messages must use a template approved in Meta's WhatsApp Manager. Create one
utility template with a single body parameter, for example:
    "{{1}}"   (name it in WHATSAPP_TEMPLATE, language in WHATSAPP_TEMPLATE_LANGUAGE)
Without a template name, plain text is sent, which WhatsApp only delivers within 24 hours of the owner's last message.
"""

import logging
import os
import secrets

import httpx

from . import core

log = logging.getLogger("postroom.whatsapp")
REVIEW_HOURS = 72
MAX_ATTEMPTS = 5
# Alerts worth a WhatsApp message; everything else stays in the in-app notifications.
ALERT_KINDS = {"lead", "complaint", "account_expired", "account_expiring", "failed"}


def configured():
    return bool(os.getenv("WHATSAPP_TOKEN") and os.getenv("WHATSAPP_PHONE_ID"))


def queue(conn, business_id, body):
    """Queue a message to the client's WhatsApp number, if they turned WhatsApp alerts on."""
    row = conn.execute("SELECT whatsapp,whatsapp_alerts,status FROM businesses WHERE id=%s", (business_id,)).fetchone()
    if not row or not row["whatsapp"] or not row["whatsapp_alerts"] or row["status"] != "active":
        return None
    return conn.execute("INSERT INTO outbox(business_id,channel,recipient,body) VALUES (%s,'whatsapp',%s,%s) RETURNING id",
                        (business_id, row["whatsapp"], body[:1000])).fetchone()["id"]


def review_link(conn, business_id, post_ids=None):
    """A link that opens the drafts waiting for approval, without signing in. It covers only the drafts
    waiting now, and expires after three days. Decisions are recorded as the business owner."""
    owner = conn.execute(
        """SELECT u.id FROM members m JOIN users u ON u.id=m.user_id WHERE m.business_id=%s AND m.role='owner'
           ORDER BY u.activated_at NULLS LAST,u.id LIMIT 1""", (business_id,)).fetchone()
    if not owner:
        return None
    if post_ids is None:
        post_ids = [row["id"] for row in conn.execute(
            """SELECT id FROM posts WHERE business_id=%s AND status='awaiting_approval' AND deleted_at IS NULL
               ORDER BY scheduled_at NULLS LAST,id LIMIT 30""", (business_id,)).fetchall()]
    if not post_ids:
        return None
    token = secrets.token_urlsafe(32)
    conn.execute("""INSERT INTO review_links(token_hash,business_id,user_id,post_ids,expires_at)
                    VALUES (%s,%s,%s,%s,now()+make_interval(hours=>%s))""",
                 (core.digest(token), business_id, owner["id"], post_ids, REVIEW_HOURS))
    return f"{core.ORIGIN}/#review={token}"


def drafts_ready(conn, business_id, count):
    row = conn.execute("SELECT name,whatsapp,whatsapp_alerts FROM businesses WHERE id=%s", (business_id,)).fetchone()
    if not row or not row["whatsapp"] or not row["whatsapp_alerts"]:
        return None
    link = review_link(conn, business_id)
    if not link:
        return None
    plural = "post is" if count == 1 else "posts are"
    return queue(conn, business_id, f"{count} new {plural} ready for {row['name']}. Tap to approve, reject or ask "
                                    f"for changes (no sign-in needed, link works for 3 days): {link}")


def send(recipient, body):
    """Send one message through the WhatsApp Cloud API and return its message id."""
    version = os.getenv("META_GRAPH_VERSION", "v26.0")
    template = os.getenv("WHATSAPP_TEMPLATE", "")
    message = ({"type": "template", "template": {
        "name": template, "language": {"code": os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "en")},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": body}]}]}}
        if template else {"type": "text", "text": {"body": body, "preview_url": True}})
    response = httpx.post(f"https://graph.facebook.com/{version}/{os.getenv('WHATSAPP_PHONE_ID')}/messages",
                          headers={"Authorization": "Bearer " + os.getenv("WHATSAPP_TOKEN", "")}, timeout=20,
                          json={"messaging_product": "whatsapp", "to": recipient.lstrip("+"), **message})
    if response.status_code >= 400:
        raise RuntimeError(f"WhatsApp returned HTTP {response.status_code}.")
    return response.json()["messages"][0]["id"]


def send_once():
    """Send the next due message. Failed sends retry with growing waits, then stay failed for the admin to see."""
    with core.db() as conn:
        row = conn.execute(
            """UPDATE outbox SET state='sending',attempts=attempts+1 WHERE id=(
                 SELECT id FROM outbox WHERE state='queued' AND run_at<=now() ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
               RETURNING *""").fetchone()
    if not row:
        return False
    if not configured():
        log.info("WhatsApp sandbox message %s to business %s", row["id"], row["business_id"])
        with core.db() as conn:
            conn.execute("UPDATE outbox SET state='sandbox',sent_at=now() WHERE id=%s", (row["id"],))
        return True
    try:
        external = send(row["recipient"], row["body"])
    except (httpx.HTTPError, RuntimeError, KeyError, IndexError, ValueError) as exc:
        final = row["attempts"] >= MAX_ATTEMPTS
        with core.db() as conn:
            conn.execute("""UPDATE outbox SET state=%s,error=%s,run_at=now()+make_interval(secs=>%s) WHERE id=%s""",
                         ("failed" if final else "queued", str(exc)[:300], 60 * 2 ** row["attempts"], row["id"]))
        return True
    with core.db() as conn:
        conn.execute("UPDATE outbox SET state='sent',sent_at=now(),external_id=%s,error=NULL WHERE id=%s",
                     (external, row["id"]))
    return True


def recover():
    """A message left 'sending' by a crash may or may not have gone out; mark it failed rather than send twice."""
    with core.db() as conn:
        conn.execute("UPDATE outbox SET state='failed',error='Sending was interrupted.' WHERE state='sending'")


def valid_review(conn, token, post_id=None):
    row = conn.execute(
        """SELECT r.*,b.name,b.status FROM review_links r JOIN businesses b ON b.id=r.business_id
           WHERE r.token_hash=%s AND r.expires_at>now()""", (core.digest(token),)).fetchone()
    if not row or row["status"] != "active" or (post_id is not None and post_id not in row["post_ids"]):
        return None
    return row

