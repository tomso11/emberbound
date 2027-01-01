"""Verify Cloudflare Access assertions against the configured application's keys."""

import base64
import binascii
import json
import re
import hashlib
import hmac
from http.cookies import SimpleCookie, CookieError
from secrets import token_hex
from time import time


class AccessDenied(ValueError):
    pass


SESSION_COOKIE = "__Host-emberbound"
SESSION_SECONDS = 7 * 24 * 60 * 60


def password_matches(password, candidate):
    return len(password) >= 32 and hmac.compare_digest(
        password.encode("utf-8"), candidate.encode("utf-8")
    )


def password_session(password, now=None):
    expires = int(time() if now is None else now) + SESSION_SECONDS
    claims = f"{expires}.{token_hex(16)}"
    signature = hmac.new(password.encode(), claims.encode(), hashlib.sha256).hexdigest()
    return f"{claims}.{signature}"


def valid_password_session(password, header, now=None):
    if len(password) < 32 or not header or len(header) > 8192:
        return False
    try:
        cookie = SimpleCookie(header).get(SESSION_COOKIE)
        if not cookie:
            return False
        expires, nonce, signature = cookie.value.split(".")
        if not re.fullmatch(r"\d{1,12}", expires) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
            return False
        current = time() if now is None else now
        if not current < int(expires) <= current + SESSION_SECONDS:
            return False
        expected = hmac.new(password.encode(), f"{expires}.{nonce}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)
    except (ValueError, CookieError, TypeError):
        return False


def _decode(segment):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", segment):
        raise ValueError("Invalid token encoding.")
    return base64.b64decode(segment + "=" * (-len(segment) % 4), altchars=b"-_", validate=True)


async def verify_access(token, issuer, audience, email, verify_signature, now=None):
    """Accept one signed, unexpired application token for the allowed account."""
    try:
        if not token or len(token) > 8192 or not issuer or not audience or not email:
            raise ValueError
        encoded_header, encoded_claims, signature = token.split(".")
        header = json.loads(_decode(encoded_header))
        claims = json.loads(_decode(encoded_claims))
        now = time() if now is None else now
        if (header.get("alg") != "RS256" or
                not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", header.get("kid", ""))):
            raise ValueError
        audiences = claims.get("aud")
        expires, active = claims.get("exp"), claims.get("nbf", 0)
        if (claims.get("iss") != issuer or claims.get("type") != "app" or
                not isinstance(audiences, list) or audience not in audiences or
                type(expires) is not int or expires <= now or
                type(active) is not int or active > now or
                claims.get("email", "").casefold() != email.casefold()):
            raise ValueError
        signed = f"{encoded_header}.{encoded_claims}".encode("ascii")
        if not await verify_signature(header["kid"], signed, _decode(signature)):
            raise ValueError
    except (ValueError, TypeError, AttributeError, binascii.Error, RecursionError):
        raise AccessDenied("Sign in with the account allowed to access Emberbound.") from None
