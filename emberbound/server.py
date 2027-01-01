"""Serve the Emberbound UI and JSON API on IPv4 loopback."""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import sqlite3
from urllib.parse import unquote, urlsplit

from . import classifier, engine
from .commitments import preview_commitment
from .http_input import BODY_LIMITS, parse_json
from .storage import Conflict, Storage, encode

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
ASSET_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".ico", ".svg", ".woff", ".woff2"}


class RequestError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class EmberboundServer(ThreadingHTTPServer):
    def __init__(self, storage, port=DEFAULT_PORT, web_dir=WEB_DIR):
        self.storage = storage
        self.web_dir = Path(web_dir).resolve()
        super().__init__((HOST, port), RequestHandler)

    def handle_error(self, request, client_address):
        # Avoid printing request data or game state in HTTP tracebacks.
        print("Emberbound could not complete a local HTTP request.", flush=True)


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "Emberbound"
    sys_version = ""

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def log_message(self, format, *args):
        pass

    def _headers(self, status, content_type, length, attachment=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'",
        )
        if attachment is not None:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()

    def _send(self, status, body, content_type="application/json; charset=utf-8", attachment=None):
        self._headers(status, content_type, len(body), attachment)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, value, attachment=None):
        self._send(status, encode(value).encode(), attachment=attachment)

    def send_error(self, code, message=None, explain=None):
        self._json(code, {"error": HTTPStatus(code).phrase})

    def _path(self):
        port = self.server.server_port
        hosts = {f"{host}:{port}" for host in (HOST, "localhost")}
        if port == 80:
            hosts.update((HOST, "localhost"))
        host_values = self.headers.get_all("Host", [])
        if len(host_values) != 1 or host_values[0].lower() not in hosts:
            raise RequestError(403, "Use the local Emberbound address.")
        origin_values = self.headers.get_all("Origin", [])
        if origin_values and origin_values != [f"http://{host_values[0].lower()}"]:
            raise RequestError(403, "Use Emberbound from its local page.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise RequestError(403, "Use Emberbound from its local page.")
        try:
            request_url = urlsplit(self.path)
            path = unquote(request_url.path, errors="strict")
        except ValueError:
            raise RequestError(400, "Invalid request path.") from None
        if request_url.scheme or request_url.netloc or not path.startswith("/"):
            raise RequestError(400, "Invalid request path.")
        return path

    def _payload(self, limit):
        if self.headers.get_content_type() != "application/json":
            raise RequestError(400, "Set Content-Type to application/json.")
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get_all("Transfer-Encoding") or len(lengths) != 1:
            raise RequestError(400, "Use a single Content-Length header.")
        length = lengths[0]
        if not length.isascii() or not length.isdecimal():
            raise RequestError(400, "Invalid Content-Length header.")
        if len(length) > 10 or (size := int(length)) > limit:
            raise RequestError(413, "Request body exceeds the size limit.")
        data = self.rfile.read(size)
        if len(data) != size:
            raise RequestError(400, "Incomplete request body.")
        try:
            payload = parse_json(data)
        except (ValueError, RecursionError):
            raise RequestError(400, "Send valid UTF-8 JSON with unique object keys.") from None
        if not isinstance(payload, dict):
            raise RequestError(400, "JSON request body must be an object.")
        return payload

    def _static(self, path):
        if path in ("/favicon.ico", "/apple-touch-icon.png"):
            name = "assets" + path
        elif path in ("/", "/index.html", "/app.js", "/styles.css"):
            name = "index.html" if path == "/" else path[1:]
        elif path.startswith("/assets/"):
            parts = path[1:].split("/")
            if any(not part or part.startswith(".") or "\\" in part or "\0" in part for part in parts):
                raise RequestError(404, "Asset not found.")
            name = path[1:]
            if Path(name).suffix.lower() not in ASSET_SUFFIXES:
                raise RequestError(404, "Asset not found.")
        else:
            raise RequestError(404, "Page not found.")
        file_path = (self.server.web_dir / name).resolve()
        if not file_path.is_relative_to(self.server.web_dir) or not file_path.is_file():
            raise RequestError(404, "Page not found.")
        icon_types = {".ico": "image/x-icon", ".png": "image/png", ".svg": "image/svg+xml"}
        mime_type = icon_types.get(file_path.suffix.lower()) or mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        if mime_type.startswith("text/"):
            mime_type += "; charset=utf-8"
        self._send(200, file_path.read_bytes(), mime_type)

    def _get(self, path):
        storage = self.server.storage
        if path == "/api/state":
            self._json(200, {**storage.get_state(), "providers": classifier.providers()})
        elif path == "/api/health":
            health = storage.health()
            self._json(200 if health["ok"] else 503, health)
        elif path == "/api/export":
            backup = storage.export()
            self._json(200, backup, attachment=f"emberbound-{backup['exported_at'][:10]}.json")
        elif path == "/api/ruling-log":
            document = storage.export_ruling_log()
            self._json(200, document, attachment=f"emberbound-ruling-log-{document['exported_at'][:10]}.json")
        elif path == "/api/ruling-log.csv":
            exported_at = storage.export_ruling_log()["exported_at"]
            body = storage.export_ruling_log(fmt="csv").encode("utf-8")
            self._send(200, body, "text/csv; charset=utf-8",
                       attachment=f"emberbound-ruling-log-{exported_at[:10]}.csv")
        else:
            self._static(path)

    def _post(self, path):
        if path not in BODY_LIMITS:
            raise RequestError(404, "Endpoint not found.")
        payload = self._payload(BODY_LIMITS[path])
        storage = self.server.storage
        if path == "/api/preview":
            text = payload.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                raise ValueError("Activity text must contain 1 to 2,000 characters.")
            template_id, tier = payload.get("template_id"), payload.get("tier")
            if any(value is not None and not isinstance(value, str) for value in (template_id, tier)):
                raise ValueError("Template and tier must be text.")
            result = {"preview": engine.preview_activity(text, template_id, tier)}
        elif path == "/api/classify":
            result = classifier.preview_batch(payload, storage.get_state()["state"])
        elif path == "/api/commitment-preview":
            timezone = storage.get_state()["state"]["settings"]["timezone"]
            result = {"preview": preview_commitment(payload.get("text"), timezone=timezone)}
        elif path == "/api/command":
            result = storage.command(payload)
        elif path == "/api/import":
            result = storage.import_reports(payload)
        else:
            # Preserve exact integers and integral floats across a browser restore.
            backup = payload.get("backup")
            if "backup_json" in payload:
                if not isinstance(payload["backup_json"], str) or "backup" in payload:
                    raise ValueError("Choose one backup file.")
                backup = parse_json(payload["backup_json"])
            result = storage.restore(backup)
        self._json(200, result)

    def _handle(self, handler):
        try:
            handler(self._path())
        except RequestError as error:
            self._json(error.status, {"error": str(error)})
        except Conflict as error:
            self._json(409, {"error": str(error)})
        except classifier.ProviderError as error:
            self._json(502, {"error": str(error)})
        except (ValueError, RecursionError) as error:
            self._json(400, {"error": str(error) if isinstance(error, ValueError) else "Request nesting is too deep."})
        except sqlite3.Error:
            self._json(503, {"error": "The local save is unavailable. Retry the request."})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except TimeoutError:
            self.close_connection = True

    def do_GET(self):
        self._handle(self._get)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        self._handle(self._post)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    try:
        storage = Storage(args.data_dir)
        with EmberboundServer(storage, args.port) as server:
            print(f"Emberbound is ready at http://{HOST}:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Emberbound could not start: {error}\n")


if __name__ == "__main__":
    main()
