"""Local HTTP server. Only this computer can reach it, and only its own page can change anything."""
from __future__ import annotations

from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import socket
from urllib.parse import urlsplit

from . import __version__, providers, runner, util
from .i18n import current, table, tr, use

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
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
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
            return self.reply(403, dict(error=tr("Factory Studio is available only at its local address")))
        if path == "/":
            wanted, studio = self.headers.get("Accept-Language", ""), self.server.studio
            if wanted and not studio.language_chosen:
                # The first page decides for this start. Two browsers must not switch the language back and forth.
                studio.language_chosen = True
                use("ru" if wanted.lower().startswith("ru") else "en")
            page = re.sub(r"\{\{(.+?)\}\}", lambda m: escape(tr(m[1])), (UI / "studio.html").read_text(encoding="utf-8"))
            for name, value in (("TOKEN", self.server.token), ("VERSION", __version__), ("NOTICE", tr(self.server.notice)), ("LANGUAGE", current())):
                page = page.replace(f"__FACTORY_{name}__", escape(value))
            return self.reply(200, page.encode(), "text/html")
        if path == "/api/check":
            return self.reply(200, dict(providers=providers.status()))
        if path == "/assets/language.js":
            return self.reply(200, f"const LANGUAGE={json.dumps(dict(code=current(), table=table()), ensure_ascii=False)};".encode(), "text/javascript")
        asset = UI / path.removeprefix("/assets/")
        if path.startswith("/assets/") and "/" not in path.removeprefix("/assets/") and asset.suffix in TYPES and asset.is_file():
            return self.reply(200, asset.read_bytes(), TYPES[asset.suffix])
        self.reply(404, dict(error=tr("There is no such page")))

    def do_POST(self):
        origin, token = self.headers.get("Origin"), self.headers.get("X-Factory-Token", "")
        if (not self.local(self.headers.get("Host", "")) or (origin is not None and not self.local(origin))
                or not token.isascii() or not secrets.compare_digest(token, self.server.token)):
            return self.reply(403, dict(error=tr("Refresh the page: Studio was restarted"), code="TOKEN"))
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if urlsplit(self.path).path != "/api" or not 0 < length <= MAX_BODY:
                return self.reply(400, dict(error=tr("Invalid request")))
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError(tr("Invalid request"))
            self.reply(200, self.server.studio.request(body))
        except runner.Duplicate as exc:
            self.reply(409, dict(error=str(exc), code="DUPLICATE", id=exc.job_id))
        except (ValueError, util.Blocked) as exc:
            self.reply(400, dict(error=str(exc), code=getattr(exc, "code", None)))
        except (KeyError, TypeError):
            self.reply(400, dict(error=tr("Invalid request")))
        except OSError:
            self.reply(500, dict(error=tr("A file could not be read or written")))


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
