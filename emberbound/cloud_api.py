"""Private, same-origin Cloudflare Worker request handler."""

import json
import re
import sqlite3
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from . import classifier, engine
from .cloud_access import (AccessDenied, SESSION_COOKIE, SESSION_SECONDS, password_matches,
                           password_session, valid_password_session, verify_access)
from .cloud_save import CloudSave, CloudUnavailable, D1Save
from .commitments import preview_commitment
from .http_input import BODY_LIMITS, parse_json
from .storage import Conflict, encode

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # Same-origin HTML form submissions need their real Origin header to
    # satisfy the server's CSRF check. Cross-origin referrers remain withheld.
    "Referrer-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'self'"
    ),
}
_POST_LIMITS = {**BODY_LIMITS, "/api/restore": 8 * 1024 * 1024}
_PROVIDER_ENV = ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "JEV_API_KEY", "JEV_MODEL",
                 "TYPESAFE_API_KEY", "TYPESAFE_AI_API_KEY")
_PUBLIC_ICONS = frozenset({
    "/favicon.ico",
    "/apple-touch-icon.png",
    "/assets/favicon.ico",
    "/assets/favicon-32.png",
    "/assets/favicon.svg",
    "/assets/apple-touch-icon.png",
    "/assets/crest.svg",
})
_jwks = {}


class HTTPError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _setting(env, name):
    value = getattr(env, name, None)
    return value if isinstance(value, str) else ""


def _request_path(url, canonical, method, headers):
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if parts.scheme != "https" or not canonical or origin != canonical:
        raise HTTPError(403, "Use the authorized HTTPS address for Emberbound.")
    if method == "POST" and (headers.get("Origin") != origin or
                             headers.get("Sec-Fetch-Site") not in (None, "same-origin")):
        raise HTTPError(403, "Submit changes from the Emberbound page.")
    return parts.path


async def _read_body(body, limit):
    if not body:
        return b""
    reader = body.getReader()
    result = bytearray()
    try:
        while True:
            chunk = await reader.read()
            if chunk.done:
                return bytes(result)
            if len(result) + int(chunk.value.byteLength) > limit:
                await reader.cancel()
                raise HTTPError(413, "Request body exceeds the size limit.")
            result.extend(chunk.value.to_py())
    finally:
        reader.releaseLock()


async def _payload(request, limit):
    content_type = request.headers.get("Content-Type") or ""
    if content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPError(400, "Set Content-Type to application/json.")
    try:
        payload = parse_json(await _read_body(request.js_object.body, limit))
    except (ValueError, RecursionError) as error:
        if isinstance(error, HTTPError):
            raise
        raise HTTPError(400, "Send valid UTF-8 JSON with unique object keys.") from None
    if not isinstance(payload, dict):
        raise HTTPError(400, "JSON request body must be an object.")
    return payload


async def _keys(issuer):
    from js import AbortSignal, Object, fetch
    from pyodide.ffi import to_js

    options = to_js({"redirect": "manual", "signal": AbortSignal.timeout(4000)},
                    dict_converter=Object.fromEntries)
    response = await fetch(issuer + "/cdn-cgi/access/certs", options)
    if not response.ok:
        raise RuntimeError("Access keys unavailable.")
    keys = parse_json(await _read_body(response.body, 64 * 1024))["keys"]
    return {key["kid"]: key for key in keys if key.get("kty") == "RSA"}


async def _signature(issuer, kid, signed, signature):
    from js import Object, Uint8Array, crypto
    from pyodide.ffi import to_js

    cached_until, keys = _jwks.get(issuer, (0, {}))
    if monotonic() >= cached_until:
        keys = await _keys(issuer)
        _jwks[issuer] = (monotonic() + 60, keys)
    key = keys.get(kid)
    if not key:
        return False
    algorithm = {"name": "RSASSA-PKCS1-v1_5", "hash": "SHA-256"}
    public_key = await crypto.subtle.importKey(
        "jwk", to_js(key, dict_converter=Object.fromEntries),
        to_js(algorithm, dict_converter=Object.fromEntries), False, to_js(["verify"]),
    )
    return await crypto.subtle.verify("RSASSA-PKCS1-v1_5", public_key,
                                      Uint8Array.new(to_js(signature)), Uint8Array.new(to_js(signed)))


async def _authorize(request, env):
    if _setting(env, "AUTH_MODE") == "password":
        if not valid_password_session(_setting(env, "EMBERBOUND_PASSWORD"), request.headers.get("Cookie")):
            raise AccessDenied("Sign in to continue.")
        return
    issuer = _setting(env, "ACCESS_ISSUER")
    if not re.fullmatch(r"https://[a-z0-9-]+\.cloudflareaccess\.com", issuer):
        raise HTTPError(503, "Emberbound sign-in setup is incomplete.")
    await verify_access(request.headers.get("Cf-Access-Jwt-Assertion"), issuer,
                        _setting(env, "ACCESS_AUDIENCE"), _setting(env, "ACCESS_EMAIL"),
                        lambda kid, signed, sig: _signature(issuer, kid, signed, sig))


async def _limit(binding):
    from js import Object
    from pyodide.ffi import to_js

    result = await binding.limit(to_js({"key": "emberbound-owner"}, dict_converter=Object.fromEntries))
    if not result.success:
        raise HTTPError(429, "Emberbound is receiving too many requests. Wait a minute and retry.")


def _login_page(method, message="", status=200):
    from workers import Response

    page = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Emberbound</title>
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/assets/favicon-32.png" type="image/png" sizes="32x32">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png" sizes="180x180"><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#161a16;color:#ede3cb;font:17px system-ui}
main{width:min(90%,350px);padding:24px;box-sizing:border-box}
label,input,button{display:block;width:100%;box-sizing:border-box}input,button{font:inherit;padding:12px;margin:12px 0;border-radius:6px}
input{background:#262820;color:inherit;border:1px solid #7c7058}button{background:#dfb876;color:#181a16;border:0;cursor:pointer}
</style><main><h1>Emberbound</h1><p>Enter your private game password.</p>
<form method="post" action="/login"><label for="password">Password</label>
<input id="password" name="password" type="password" autocomplete="current-password" required maxlength="256">
<button>Sign in</button></form><p role="status">""" + message + "</p></main></html>"
    return Response(None if method == "HEAD" else page, status=status,
                    headers={**SECURITY_HEADERS, "Content-Type": "text/html; charset=utf-8"})


async def _password_login(request, env):
    from workers import Response

    password = _setting(env, "EMBERBOUND_PASSWORD")
    if len(password) < 32:
        raise HTTPError(503, "Emberbound sign-in setup is incomplete.")
    if request.method in ("GET", "HEAD"):
        return _login_page(request.method)
    if request.method != "POST":
        raise HTTPError(405, "Method unavailable.")
    await _limit(env.LOGIN_LIMIT)
    if (request.headers.get("Content-Type") or "").split(";", 1)[0] != "application/x-www-form-urlencoded":
        raise HTTPError(400, "Submit the password form.")
    fields = parse_qs((await _read_body(request.js_object.body, 1024)).decode("utf-8"), max_num_fields=1)
    candidate = fields.get("password", [""])[0]
    if not password_matches(password, candidate):
        return _login_page("POST", "Incorrect password. Try again.", 401)
    session = password_session(password)
    cookie = f"{SESSION_COOKIE}={session}; Path=/; Max-Age={SESSION_SECONDS}; HttpOnly; Secure; SameSite=Strict"
    return Response(None, status=303, headers={**SECURITY_HEADERS, "Location": "/", "Set-Cookie": cookie})


async def _classify(payload, state, environ, limit):
    from js import AbortSignal, Headers, Object, fetch
    from pyodide.ffi import to_js

    plan = classifier.prepare_batch(payload, state, environ=environ)
    if not plan.request:
        return classifier.complete_batch(plan)
    await _limit(limit)
    req = plan.request
    phase = "request"
    try:
        headers = Headers.new()
        for name, value in req.headers.items():
            headers.set(name, value)
        options = to_js({"method": "POST", "headers": headers,
                         "body": req.body.decode("utf-8"), "redirect": "manual",
                         "signal": AbortSignal.timeout(35000)},
                        dict_converter=Object.fromEntries)
        response = await fetch(req.url, options)
        if not response.ok:
            if response.status >= 500:
                raise classifier.ProviderError(f"The provider returned HTTP {response.status}. Retry or choose Local rules.")
            raise classifier.provider_error(plan.provider, response.status)
        phase = "response"
        reply = parse_json(await _read_body(response.body, 256 * 1024))
    except classifier.ProviderError:
        raise
    except Exception as error:
        raise classifier.ProviderError(
            f"Provider {phase} failed ({type(error).__name__}). Retry or choose Local rules."
        ) from None
    return classifier.complete_batch(plan, reply)


async def _route(request, env, path):
    from workers import Response

    method = request.method
    if method not in ("GET", "HEAD", "POST"):
        raise HTTPError(405, "Method unavailable.")
    if not path.startswith("/api/"):
        if method == "POST":
            raise HTTPError(404, "Endpoint not found.")
        from js import Response as JSResponse

        asset = (await env.ASSETS.fetch(request)).js_object
        wrapped = Response(JSResponse.new(asset.body, status=asset.status,
                                          statusText=asset.statusText, headers=asset.headers))
        for name, value in SECURITY_HEADERS.items():
            wrapped.js_object.headers.set(name, value)
        if path in _PUBLIC_ICONS and asset.status == 200:
            icon_type = {
                ".ico": "image/x-icon",
                ".png": "image/png",
                ".svg": "image/svg+xml",
            }[path[path.rfind("."):]]
            wrapped.js_object.headers.set("Content-Type", icon_type)
        return wrapped

    await _limit(env.API_LIMIT)
    store = CloudSave(D1Save(env.DB))
    environ = {key: _setting(env, key) for key in _PROVIDER_ENV}
    if method in ("GET", "HEAD"):
        if path == "/api/state":
            result = {**await store.get_state(), "providers": classifier.providers(environ=environ), "hosted": True}
        elif path == "/api/health":
            result = await store.health()
        elif path == "/api/export":
            result = await store.export()
            attachment = f'attachment; filename="emberbound-{result["exported_at"][:10]}.json"'
            return _json(result, method, extra={"Content-Disposition": attachment})
        elif path == "/api/ruling-log":
            result = await store.export_ruling_log()
            attachment = f'attachment; filename="emberbound-ruling-log-{result["exported_at"][:10]}.json"'
            return _json(result, method, extra={"Content-Disposition": attachment})
        elif path == "/api/ruling-log.csv":
            document = await store.export_ruling_log()
            body = await store.export_ruling_log(fmt="csv")
            attachment = f'attachment; filename="emberbound-ruling-log-{document["exported_at"][:10]}.csv"'
            return _csv(body, method, extra={"Content-Disposition": attachment})
        else:
            raise HTTPError(404, "Endpoint not found.")
        return _json(result, method)
    if path not in _POST_LIMITS:
        raise HTTPError(404, "Endpoint not found.")
    payload = await _payload(request, _POST_LIMITS[path])
    if path == "/api/command":
        result = await store.command(payload)
    elif path == "/api/import":
        result = await store.import_reports(payload)
    elif path == "/api/restore":
        backup = payload.get("backup")
        if "backup_json" in payload:
            if "backup" in payload or not isinstance(payload["backup_json"], str):
                raise HTTPError(400, "Choose one backup file.")
            backup = parse_json(payload["backup_json"])
        result = await store.restore(backup, payload.get("expected_revision"))
    else:
        state = (await store.get_state())["state"]
        if path == "/api/classify":
            result = await _classify(payload, state, environ, env.AI_LIMIT)
        elif path == "/api/commitment-preview":
            result = {"preview": preview_commitment(payload.get("text"), timezone=state["settings"]["timezone"])}
        else:
            result = {"preview": engine.preview_activity(payload.get("text"), payload.get("template_id"),
                                                         payload.get("tier"), state=state)}
    return _json(result, method)


def _json(value, method, status=200, extra=None):
    from workers import Response

    return Response(None if method == "HEAD" else encode(value), status=status,
                    headers={**SECURITY_HEADERS, "Content-Type": "application/json; charset=utf-8", **(extra or {})})


def _csv(value, method, extra=None):
    from workers import Response

    return Response(None if method == "HEAD" else value, status=200,
                    headers={**SECURITY_HEADERS, "Content-Type": "text/csv; charset=utf-8", **(extra or {})})


async def serve(request, env):
    """Authenticate before accessing assets, storage, provider keys or request data."""
    try:
        path = _request_path(request.url, _setting(env, "APP_ORIGIN"), request.method, request.headers)
        password_mode = _setting(env, "AUTH_MODE") == "password"
        if request.method in ("GET", "HEAD") and path in _PUBLIC_ICONS:
            return await _route(request, env, path)
        if password_mode and path == "/login":
            return await _password_login(request, env)
        if (password_mode and request.method in ("GET", "HEAD") and path == "/" and
                not valid_password_session(_setting(env, "EMBERBOUND_PASSWORD"), request.headers.get("Cookie"))):
            return _login_page(request.method)
        await _authorize(request, env)
        return await _route(request, env, path)
    except HTTPError as error:
        status, message = error.status, str(error)
    except AccessDenied as error:
        status, message = 403, str(error)
    except Conflict as error:
        status, message = 409, str(error)
    except CloudUnavailable as error:
        status, message = 503, str(error)
    except classifier.ProviderError as error:
        status, message = 502, str(error)
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        status, message = 400, "Send valid UTF-8 JSON with unique object keys."
    except ValueError as error:
        status, message = 400, str(error)
    except (OSError, sqlite3.Error):
        status, message = 503, "The hosted save is temporarily unavailable. Retry the request."
    except Exception:
        status, message = 503, "Emberbound is temporarily unavailable. Retry the request."
    return _json({"error": message}, request.method, status)
