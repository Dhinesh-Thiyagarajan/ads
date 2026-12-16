"""Time-based one-time codes (RFC 6238), as used by Google Authenticator, Microsoft Authenticator and others."""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP = 30


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret, step):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def verify(secret, value, last_step=0, now=None):
    """The time step the code belongs to, or None. One step of clock drift either way is accepted,
    and a step already used (last_step) is refused so a code can't be replayed."""
    value = (value or "").strip().replace(" ", "")
    if len(value) != 6 or not value.isdigit():
        return None
    current = int((now if now is not None else time.time()) // STEP)
    for step in (current - 1, current, current + 1):
        if step > last_step and hmac.compare_digest(code_at(secret, step), value):
            return step
    return None


def setup_uri(secret, account, issuer):
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?" + urlencode({"secret": secret, "issuer": issuer, "digits": 6, "period": STEP})
