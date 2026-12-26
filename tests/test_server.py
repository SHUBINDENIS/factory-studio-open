"""The local server answers only its own page, and the command line starts the whole product."""
import http.client
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import _path  # noqa: F401
from factory_studio import i18n
from factory_studio.server import Server
from factory_studio.studio import Studio, owner

ROOT = Path(__file__).resolve().parents[1]


class Http(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.server = Server(0, Studio(Path(temp.name) / "data", provider=lambda *a, **k: self.fail("model called")), notice="<b>x</b>")
        thread = threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=.05))
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def ask(self, method, path, body=None, **headers):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        link.request(method, path, json.dumps(body) if body is not None else None, {k.replace("_", "-"): v for k, v in headers.items()})
        reply = link.getresponse()
        text = reply.read().decode()
        link.close()
        return reply.status, text, reply.headers

    def test_page_is_escaped_and_restricted(self):
        status, text, headers = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("&lt;b&gt;x", text)
        self.assertNotRegex(text, r"__FACTORY_\w+__")
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        for asset in re.findall(r'(?:src|href)="(/assets/[^"]+)"', text):
            self.assertEqual(self.ask("GET", asset)[0], 200, asset)
        self.assertEqual(self.ask("GET", "/assets/ru.json")[0], 404)

    def test_first_page_follows_the_browser_and_a_choice_wins(self):
        self.addCleanup(i18n.use, "en")
        word = {"en": "New task", "ru": "Новая задача"}

        def page(wanted, language):
            text = self.ask("GET", "/", **(dict(Accept_Language=wanted) if wanted else {}))[1]
            self.assertIn(word[language], text, wanted)
            self.assertIn(f'lang="{language}"', text)
            self.assertNotIn("{{", text)
        page(None, "en")
        page("ru-RU,ru;q=0.9", "ru")
        self.assertIn("Открыть папку", self.ask("GET", "/assets/language.js")[1])
        # Later pages keep the language of the first one, or two open browsers would reload each other for ever.
        page("en-US", "ru")
        self.assertEqual(self.ask("POST", "/api", dict(action="language", language="en"), X_Factory_Token=self.server.token)[0], 200)
        page("ru", "en")
        self.assertEqual(self.ask("GET", "/assets/language.js")[1], 'const LANGUAGE={"code": "en", "table": {}};')

    def test_other_sites_and_missing_token_are_refused(self):
        good, own = {"X_Factory_Token": self.server.token}, f"http://127.0.0.1:{self.port}"
        self.assertEqual(self.ask("POST", "/api", {}, Origin=own, **good)[0], 200)
        for headers in ({}, {"X_Factory_Token": "missing".encode().decode("latin-1")}, dict(good, Origin="https://example.com"), dict(good, Host="example.com"),
                        dict(good, Origin=f"http://127.0.0.1:{self.port + 1}"), dict(good, Origin="null")):
            with self.subTest(headers=headers):
                self.assertEqual(self.ask("POST", "/api", {}, **headers)[0], 403)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)

    def test_bad_requests_do_not_break_the_server(self):
        good = {"X_Factory_Token": self.server.token}
        for path in ("/assets/../server.py", "/assets/%2e%2e/server.py", "/assets/studio.html", "/etc/passwd", "/assets/"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)
        for body in ([], "x", dict(action="__init__"), dict(action="missing"), dict(action=1), dict(action="detail"), dict(action="launch"), dict(action="profile_save", team=1)):
            with self.subTest(body=body):
                self.assertEqual(self.ask("POST", "/api", body, **good)[0], 400)
        self.assertEqual(self.ask("POST", "/api", {}, **good)[0], 200)


@unittest.skipIf(os.name == "nt", "signals")
class CommandLine(unittest.TestCase):
    def test_demo_starts_runs_the_sample_and_stops(self):
        with tempfile.TemporaryDirectory() as temp:
            child = subprocess.Popen([sys.executable, "-B", "-m", "factory_studio", "--demo", "--no-browser", "--data", temp, "--port", "18765"], cwd=ROOT, text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, FACTORY_DEMO_DELAY="0", PYTHONUTF8="1"))
            try:
                url = re.search(r"http://127\.0\.0\.1:(\d+)/", child.stdout.readline())
                link = http.client.HTTPConnection("127.0.0.1", int(url[1]), timeout=5)
                link.request("GET", "/")
                page = link.getresponse().read().decode()
                self.assertIn("models are off", page)
                token = re.search(r'factory-token" content="([^"]+)"', page)[1]

                def api(action, **fields):
                    link.request("POST", "/api", json.dumps(dict(fields, action=action)), {"X-Factory-Token": token})
                    return json.loads(link.getresponse().read())
                row = api("sample")
                profile = next(p for p in row["profiles"] if p["id"] == "sample")
                job = api("launch", profile_id="sample", profile_digest=profile["digest"], task=row["task"], confirmed=True)
                end = time.monotonic() + 30
                while job["status"] == "running" and time.monotonic() < end:
                    time.sleep(.1)
                    job = api("detail", id=job["id"])
                self.assertEqual((job["status"], job["round"]), ("done", 1), job["reason"])
                with self.assertRaises(RuntimeError), owner(Path(temp)):
                    pass
                link.close()
            finally:
                child.send_signal(signal.SIGINT)
                out = child.communicate(timeout=10)[0]
            self.assertEqual(child.returncode, 0, out)


if __name__ == "__main__":
    unittest.main()
