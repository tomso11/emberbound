"""Test the hosted authorization gate without a Cloudflare account."""

import base64
import json
import unittest
from unittest.mock import AsyncMock

from emberbound.cloud_access import (AccessDenied, SESSION_COOKIE, SESSION_SECONDS,
                                     password_matches, password_session, valid_password_session, verify_access)
from emberbound.cloud_api import HTTPError, SECURITY_HEADERS, _request_path


ISSUER = "https://emberbound-test.cloudflareaccess.com"
ORIGIN = "https://emberbound.example.com"
EMAIL = "owner@example.com"
AUDIENCE = "emberbound-example-audience"


def token(claims=None, header=None):
    header = {"alg": "RS256", "kid": "signing-key", **(header or {})}
    body = {"iss": ISSUER, "email": EMAIL, "aud": [AUDIENCE], "exp": 100, "nbf": 10,
            "type": "app", **(claims or {})}
    pieces = [json.dumps(header).encode(), json.dumps(body).encode(), b"test-signature"]
    return ".".join(base64.urlsafe_b64encode(part).decode().rstrip("=") for part in pieces)


class HostedAccessTest(unittest.IsolatedAsyncioTestCase):
    def test_login_form_preserves_same_origin_header(self):
        self.assertEqual(SECURITY_HEADERS["Referrer-Policy"], "same-origin")
        self.assertEqual(_request_path(ORIGIN + "/login", ORIGIN, "POST", {
            "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin",
        }), "/login")
        with self.assertRaises(HTTPError):
            _request_path(ORIGIN + "/login", ORIGIN, "POST", {
                "Origin": "null", "Sec-Fetch-Site": "cross-site",
            })

    def test_private_password_sessions(self):
        password = "test-password-" * 4
        session = password_session(password, now=20)
        header = f"{SESSION_COOKIE}={session}"
        self.assertTrue(password_matches(password, password))
        self.assertFalse(password_matches(password, "wrong"))
        self.assertTrue(valid_password_session(password, header, now=21))
        self.assertFalse(valid_password_session(password, header, now=20 + SESSION_SECONDS))
        self.assertFalse(valid_password_session("replacement-" * 4, header, now=21))
        self.assertFalse(valid_password_session(password, header + "x", now=21))
        self.assertFalse(valid_password_session(password, None, now=21))

    async def test_valid_claims_require_signature(self):
        assertion = token({"email": EMAIL.upper()})
        verifier = AsyncMock(return_value=True)
        await verify_access(assertion, ISSUER, AUDIENCE, EMAIL, verifier, now=20)
        verifier.assert_awaited_once_with("signing-key", assertion.rsplit(".", 1)[0].encode(), b"test-signature")
        verifier.return_value = False
        with self.assertRaises(AccessDenied):
            await verify_access(assertion, ISSUER, AUDIENCE, EMAIL, verifier, now=20)

    async def test_wrong_claims_rejected_even_if_signature_would_verify(self):
        verifier = AsyncMock(return_value=True)
        denied = [None, "bad.jwt", token(header={"alg": "none"}), token({"type": "org"}),
                  token({"exp": 20}), token({"nbf": 21}), token({"email": "else@example.com"}),
                  token({"iss": "https://other.cloudflareaccess.com"}), token({"aud": "audience"}),
                  token({"aud": ["wrong"]})]
        for assertion in denied:
            with self.subTest(assertion=assertion), self.assertRaises(AccessDenied):
                await verify_access(assertion, ISSUER, AUDIENCE, EMAIL, verifier, now=20)
        verifier.assert_not_awaited()

    def test_only_canonical_https_and_same_origin_mutations(self):
        path = "/api/command"
        self.assertEqual(path, _request_path(ORIGIN + path, ORIGIN, "POST", {"Origin": ORIGIN}))
        for url, headers in (
            (ORIGIN.replace("https:", "http:") + path, {"Origin": ORIGIN}),
            ("https://preview.workers.dev" + path, {"Origin": ORIGIN}),
            (ORIGIN + path, {}),
            (ORIGIN + path, {"Origin": "https://untrusted.example.com"}),
            (ORIGIN + path, {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"}),
        ):
            with self.subTest(url=url, headers=headers), self.assertRaises(HTTPError) as context:
                _request_path(url, ORIGIN, "POST", headers)
            self.assertEqual(context.exception.status, 403)
