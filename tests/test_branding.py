"""Check the title and icons served by the local Emberbound UI."""

from html.parser import HTMLParser
from http.client import HTTPConnection
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from emberbound.server import EmberboundServer, WEB_DIR
from emberbound.storage import Storage


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.in_title = False
        self.icons = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "link" and attrs.get("rel") in ("icon", "apple-touch-icon"):
            self.icons.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


ICONS = {
    "/favicon.ico": ("assets/favicon.ico", "image/x-icon"),
    "/apple-touch-icon.png": ("assets/apple-touch-icon.png", "image/png"),
    "/assets/favicon.ico": ("assets/favicon.ico", "image/x-icon"),
    "/assets/favicon-32.png": ("assets/favicon-32.png", "image/png"),
    "/assets/favicon.svg": ("assets/favicon.svg", "image/svg+xml"),
    "/assets/apple-touch-icon.png": ("assets/apple-touch-icon.png", "image/png"),
}


class BrandingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.server = EmberboundServer(Storage(Path(cls.temp.name)), port=0)
        thread = Thread(target=lambda: cls.server.serve_forever(poll_interval=0.01), daemon=True)
        thread.start()

        def stop():
            cls.server.shutdown()
            thread.join(3)
            cls.server.server_close()

        cls.addClassCleanup(stop)

    def request(self, method, path):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request(method, path)
            response = connection.getresponse()
            return response.status, response.getheader("Content-Type"), response.read()
        finally:
            connection.close()

    def test_page_title_and_icon_links(self):
        for path in ("/", "/index.html"):
            status, _, body = self.request("GET", path)
            self.assertEqual(status, 200)
            page = Metadata()
            page.feed(body.decode())
            self.assertEqual(page.title, "Emberbound")
            self.assertEqual(set(page.icons), {
                "/favicon.ico", "/assets/favicon-32.png",
                "/assets/favicon.svg", "/assets/apple-touch-icon.png",
            })
        script = (WEB_DIR / "app.js").read_text()
        titles = [line.strip() for line in script.splitlines() if "document.title" in line]
        self.assertEqual(titles, ["document.title = 'Emberbound';"])

    def test_icons_are_served(self):
        for path, (name, mime) in ICONS.items():
            with self.subTest(path=path):
                expected = (WEB_DIR / name).read_bytes()
                self.assertEqual(self.request("GET", path), (200, mime, expected))
                self.assertEqual(self.request("HEAD", path), (200, mime, b""))

    def test_raster_icon_dimensions(self):
        for name, size in (("favicon-32.png", 32), ("apple-touch-icon.png", 180)):
            data = (WEB_DIR / "assets" / name).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))
        ico = (WEB_DIR / "assets/favicon.ico").read_bytes()
        self.assertEqual(struct.unpack("<HHH", ico[:6]), (0, 1, 3))
