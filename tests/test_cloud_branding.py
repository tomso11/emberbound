"""Check public hosted icons and the privacy of all other hosted content."""

import mimetypes
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from emberbound import cloud_api
from test_branding import ICONS, Metadata

ROOT = Path(__file__).resolve().parent.parent
ORIGIN = "https://emberbound.example.com"


class Headers(dict):
    def set(self, name, value):
        self[name] = value


class JSResponse:
    def __init__(self, body=None, **options):
        self.body = body
        self.status = options.get("status", 200)
        self.statusText = ""
        self.headers = Headers(options.get("headers") or {})
        self.js_object = self

    @classmethod
    def new(cls, body, **options):
        return cls(body, **options)


class Response(JSResponse):
    def __init__(self, body=None, **options):
        super().__init__(body, **options)
        if isinstance(body, JSResponse):
            self.js_object = body
            self.body = body.body
            self.status = body.status
            self.headers = body.headers


class HostedBrandingTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name) / "worker"
        sys.path.insert(0, str(ROOT / "cloud"))
        try:
            import stage
            stage.stage(cls.directory)
        finally:
            sys.path.pop(0)

    async def request(self, path, method="GET", mode="password", origin=ORIGIN):
        public = self.directory / "public"

        async def fetch(request):
            name = urlsplit(request.url).path
            if name == "/":
                name = "/index.html"
            file = public / name.lstrip("/")
            if not file.is_file():
                return JSResponse(b"", status=404)
            return JSResponse(b"" if method == "HEAD" else file.read_bytes(),
                            headers={"Content-Type": mimetypes.guess_type(file.name)[0]},
                            status=200)

        env = SimpleNamespace(APP_ORIGIN=ORIGIN, AUTH_MODE=mode,
                              EMBERBOUND_PASSWORD="synthetic-test-password-" * 2,
                              ASSETS=SimpleNamespace(fetch=fetch))
        request = SimpleNamespace(url=origin + path, method=method, headers={})
        with patch.dict(sys.modules, {
            "workers": SimpleNamespace(Response=Response),
            "js": SimpleNamespace(Response=JSResponse),
        }):
            return await cloud_api.serve(request, env)

    async def test_login_pages_have_title_and_icons(self):
        for path in ("/", "/login"):
            response = await self.request(path)
            self.assertEqual(response.status, 200)
            page = Metadata()
            page.feed(response.body)
            self.assertEqual(page.title, "Emberbound")
            self.assertEqual(set(page.icons), {
                "/favicon.ico", "/assets/favicon-32.png",
                "/assets/favicon.svg", "/assets/apple-touch-icon.png",
            })
            for icon in page.icons:
                self.assertEqual((await self.request(icon)).status, 200)

    async def test_icons_are_public_read_only(self):
        icons = {**ICONS, "/assets/crest.svg": ("assets/crest.svg", "image/svg+xml")}
        for mode in ("password", "access"):
            for path, (name, mime) in icons.items():
                with self.subTest(mode=mode, path=path):
                    response = await self.request(path, mode=mode)
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers["Content-Type"], mime)
                    self.assertEqual(response.body, (ROOT / "web" / name).read_bytes())
                    self.assertEqual((await self.request(path, "HEAD", mode)).status, 200)
        for path in icons:
            self.assertNotEqual((await self.request(path, "POST")).status, 200)
            self.assertEqual((await self.request(path, origin="https://other.example.com")).status, 403)

    async def test_other_content_remains_private(self):
        for path in ("/index.html", "/app.js", "/styles.css", "/assets/frame.svg",
                     "/assets/concept.png", "/api/state", "/api/export",
                     "/assets/../index.html"):
            with self.subTest(path=path):
                self.assertEqual((await self.request(path)).status, 403)
        self.assertEqual((await self.request("/", mode="access")).status, 503)
