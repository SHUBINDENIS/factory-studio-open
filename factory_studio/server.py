"""Local HTTP server. Only this computer can reach it, and only its own page can change anything."""
from __future__ import annotations

from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
from urllib.parse import urlsplit

from . import __version__, providers, runner, util

UI = Path(__file__).with_name("ui")
TYPES = {".js": "text/javascript", ".css": "text/css"}
MAX_BODY = 262_144
POLICY = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src data:; connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"


class Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port, studio, notice=""):
        self.studio, self.notice, self.token = studio, notice, secrets.token_urlsafe(24)
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 60

    def log_message(self, *args):
        pass

    def reply(self, status, body, kind="application/json"):
        data = json.dumps(body, ensure_ascii=False).encode() if kind == "application/json" else body
        self.send_response(status)
        for name, value in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                            ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", POLICY)):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def local(self, value):
        """Host and Origin must name this very server, which stops DNS rebinding and other sites."""
        try:
            part = urlsplit(value if "//" in value else "//" + value)
            return part.hostname in ("127.0.0.1", "localhost") and (part.port or 80) == self.server.server_address[1] and part.username is None
        except ValueError:
            return False

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.local(self.headers.get("Host", "")):
            return self.reply(403, dict(error="Factory Studio доступна только на локальном адресе"))
        if path == "/":
            page = (UI / "studio.html").read_text(encoding="utf-8")
            for name, value in (("TOKEN", self.server.token), ("VERSION", __version__), ("NOTICE", self.server.notice)):
                page = page.replace(f"__FACTORY_{name}__", escape(value))
            return self.reply(200, page.encode(), "text/html")
        if path == "/api/check":
            return self.reply(200, dict(providers=providers.status()))
        asset = UI / path.removeprefix("/assets/")
        if path.startswith("/assets/") and "/" not in path.removeprefix("/assets/") and asset.suffix in TYPES and asset.is_file():
            return self.reply(200, asset.read_bytes(), TYPES[asset.suffix])
        self.reply(404, dict(error="Нет такой страницы"))

    def do_POST(self):
        origin, token = self.headers.get("Origin"), self.headers.get("X-Factory-Token", "")
        if (not self.local(self.headers.get("Host", "")) or (origin is not None and not self.local(origin))
                or not token.isascii() or not secrets.compare_digest(token, self.server.token)):
            return self.reply(403, dict(error="Обнови страницу: Studio перезапускалась", code="TOKEN"))
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if urlsplit(self.path).path != "/api" or not 0 < length <= MAX_BODY:
                return self.reply(400, dict(error="Некорректный запрос"))
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Некорректный запрос")
            self.reply(200, self.server.studio.request(body))
        except runner.Duplicate as exc:
            self.reply(409, dict(error=str(exc), code="DUPLICATE", id=exc.job_id))
        except (ValueError, util.Blocked) as exc:
            self.reply(400, dict(error=str(exc)))
        except (KeyError, TypeError):
            self.reply(400, dict(error="Некорректный запрос"))
        except OSError:
            self.reply(500, dict(error="Не удалось прочитать или записать файл"))


def free_port(preferred):
    for port in range(preferred, preferred + 20):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0
