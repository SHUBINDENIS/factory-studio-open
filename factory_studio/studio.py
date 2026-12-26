"""Job store and request dispatch: one process, one data folder, durable JSON files."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

from . import catalog, checks, places, profiles, providers, publish, runner, usage, util
from .i18n import LANGUAGES, current, tr, use

SAMPLE_TASK = "Fix the failing tests: find and correct the mistake in dates.py. Do not change the tests."
BUILTIN = {"default": "No folder", "sample": "Example"}
SAMPLE = {
    "dates.py": '''"""Dates for monthly reports."""
from datetime import date


def last_day(year, month):
    """The last day of the month."""
    days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return date(year, month, days[month - 1])


def next_report(day):
    """Date of the next report: the last day of the following month."""
    return last_day(day.year, day.month + 1)
''',
    "test_dates.py": '''from datetime import date
import unittest

from dates import last_day, next_report


class Dates(unittest.TestCase):
    def test_usual_month(self):
        self.assertEqual(last_day(2026, 4), date(2026, 4, 30))

    def test_leap_february(self):
        self.assertEqual(last_day(2028, 2), date(2028, 2, 29))

    def test_next_report(self):
        self.assertEqual(next_report(date(2026, 3, 31)), date(2026, 4, 30))

    def test_next_report_in_december(self):
        self.assertEqual(next_report(date(2026, 12, 31)), date(2027, 1, 31))
'''}


@contextmanager
def owner(root):
    """Only one process may recover or run a given history."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(root / ".owner", "a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(tr("Another Factory Studio already uses this data folder")) from exc
        yield


def sync_directory(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Studio:
    def __init__(self, root, provider=providers.invoke, worker=providers.work):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.provider, self.worker = provider, worker
        self.lock = threading.RLock()
        self.jobs, self.worker_threads, self.publishing = {}, set(), set()
        self.draining = self.history_damaged = False
        self.engine = runner.Engine(self)
        chosen = self.read("settings.json", {}).get("language")
        self.language_chosen = chosen in LANGUAGES
        if self.language_chosen:
            use(chosen)
        if "default" not in profiles.load(self.read):
            self.first_profile()
        for path in sorted(self.root.glob("job-*.json")):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
                self.jobs[job["id"]] = job
                self.engine.recover(job)
            except (ValueError, KeyError, TypeError, OSError):
                # The run is not shown, and no repeated launch key is assumed to be new.
                self.history_damaged = True

    # ---------- storage ----------

    def read(self, name, default):
        path = self.root / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    def save(self, job):
        job.update(updated=util.now_iso(), revision=job.get("revision", 0) + 1)
        util.atomic_write_json(self.root / f"job-{job['id']}.json", job)
        self.jobs[job["id"]] = job

    # ---------- idempotent launch ----------

    def receipt(self, key):
        path = self.root / "receipts" / (key + ".json")
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            if re.fullmatch(r"[a-f0-9]{16}", row["job_id"]) and re.fullmatch(r"[a-f0-9]{64}", row["digest"]):
                return row
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            pass
        raise ValueError(tr("The launch receipt is damaged. The request was not repeated"))

    def reserve_start(self, key, job_id, digest):
        """The receipt reaches the disk before any model is called."""
        folder = self.root / "receipts"
        folder.mkdir(mode=0o700, exist_ok=True)
        with open(folder / (key + ".json"), "x", encoding="utf-8") as stream:
            json.dump(dict(job_id=job_id, digest=digest), stream)
            stream.flush()
            os.fsync(stream.fileno())
        sync_directory(folder)

    def claim_start(self, body):
        """(key, digest, job already created by this key)."""
        key = body.get("request_id")
        if key is None:
            return None, None, None
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
            raise ValueError(tr("Invalid launch key"))
        digest = util.sha256_text(json.dumps({k: v for k, v in body.items() if k != "request_id"}, ensure_ascii=True, sort_keys=True))
        row = self.receipt(key)
        if row is None:
            if self.history_damaged:
                raise ValueError(tr("Part of the history cannot be read, so a safe launch is not possible yet. Check the job-*.json files in the data folder"))
            return key, digest, None
        if row["digest"] != digest:
            raise ValueError(tr("The launch key was already used for another request"))
        if row["job_id"] not in self.jobs:
            raise ValueError(tr("The receipt exists, but the task is not available. The request was not repeated"))
        return key, digest, self.jobs[row["job_id"]]

    # ---------- settings ----------

    def catalog(self):
        return catalog.load(self.read)

    def folders(self):
        return {k: v["name"] for k, v in places.load(self.read).items() if Path(v["path"]).is_dir()}

    def place(self, key):
        """Resolve a project folder by its key. The browser never sends a path to work in."""
        row = places.load(self.read).get(key)
        if not row:
            raise ValueError(tr("The project folder is not connected"))
        return places.check(row["path"])

    def add_folder(self, path):
        path = places.check(path)
        scan = places.scan(path)
        key, items = places.add(places.load(self.read), path)
        util.atomic_write_json(self.root / places.FILE, items)
        return dict(self.setup(), folder=key, scan=scan)

    def store_profile(self, key, row):
        util.atomic_write_json(self.root / profiles.FILE, dict(profiles.load(self.read), **{key: row}))

    def first_profile(self):
        """Usable before any setup: answers without a folder, checked by another model when there is one."""
        ready = {a for a in catalog.ADAPTERS if catalog.cli_present(a)}
        team = "codex-claude" if {"codex", "claude"} <= ready or not ready & {"codex", "claude"} else "claude" if "claude" in ready else "codex"
        self.store_profile("default", profiles.normalize(dict(name=BUILTIN["default"], team=profiles.TEAMS[team], share="text"), self.catalog(), {}))

    def sample(self):
        """A tiny broken project for the first real run: two of its four tests fail."""
        folder = self.root / "sample" / tr("Example")
        if not folder.is_dir():
            folder.mkdir(parents=True)
            for name, text in SAMPLE.items():
                (folder / name).write_text(tr(text), encoding="utf-8")
        util.atomic_write_json(self.root / places.FILE, dict(places.load(self.read), sample=dict(name=tr("Example"), path=str(folder))))
        team = profiles.load(self.read)["default"]["team"]
        if self.catalog()[team["product"]]["edits"] == "planned":
            team = profiles.TEAMS["codex-claude"]
        self.store_profile("sample", profiles.normalize(dict(name=BUILTIN["sample"], folder="sample", team=team, share="files", files=["*"], write=True,
                                                             checks=["syntax", "unittest"]), self.catalog(), self.folders()))
        return dict(self.setup(), saved="sample", task=tr(SAMPLE_TASK))

    def setup(self):
        """Everything the launch screen needs. Agent marks come from history, not from promises."""
        models, folders = self.catalog(), self.folders()
        rows = profiles.listing(profiles.load(self.read), models, folders)
        for row in rows:
            row["name"] = tr(BUILTIN[row["id"]]) if row["name"] == BUILTIN.get(row["id"]) else row["name"]
        return dict(profiles=rows, agents=catalog.listing(models, self.jobs.values()), folders=folders,
                    check_kinds={k: tr(v) for k, v in checks.KINDS.items()}, language=current(), languages=LANGUAGES, limits={k: dict(min=a, max=b, default=c) for k, (a, b, c) in profiles.LIMITS.items()})

    # ---------- views ----------

    def row(self, job):
        code = runner.outcome(job)
        label, tone, symbol = runner.OUTCOMES[code]
        return dict({k: job[k] for k in ("id", "title", "updated", "status", "revision", "mode")}, folder=job["workspace_name"],
                    outcome=dict(code=code, label=tr(label), tone=tone, symbol=symbol))

    def detail(self, job):
        view = {k: v for k, v in deepcopy(job).items() if not k.startswith("_") and k not in ("active", "good")}
        view["view"] = self.engine.view(job)
        for step in view["steps"]:
            step["model_confirmed"] = usage.confirmed_model(step.get("usage"))
        view["money"] = usage.money([s for s in job["steps"] if s.get("started") and s["model"] not in runner.LOCAL])
        return view

    def report(self, job):
        if not job.get("report"):
            raise ValueError(tr("This task has no report"))
        folder = self.engine.reports / job["id"]
        text = (folder / "report.md").read_text(encoding="utf-8")
        return dict(text=text, folder=str(folder), files=job["report"]["files"], unchanged=util.sha256_text(text) == job["report"]["sha256"])

    @staticmethod
    def reveal(folder):
        opener = {"darwin": "/usr/bin/open", "linux": "xdg-open"}.get(sys.platform)
        try:
            shown = opener and subprocess.run([opener, str(folder)], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            shown = False
        if not shown:
            raise ValueError(tr("Open the folder yourself: {0}", folder))
        return dict(opened=str(folder))

    # ---------- shutdown ----------

    def close(self):
        """Stop the running CLIs too, otherwise they would continue unattended."""
        with self.lock:
            self.draining = True
            self.engine.cancel_all()
            threads = tuple(self.worker_threads)
        for thread in threads:
            thread.join()

    # ---------- requests ----------

    def push(self, body):
        """The only action that sends a file outside. Runs without the lock, once per job at a time."""
        with self.lock:
            job = self.job(body)
            if body.get("confirmed") is not True:
                raise ValueError(tr("Confirm sending to GitHub"))
            if self.draining or job["id"] in self.publishing:
                raise ValueError(tr("Sending is already in progress"))
            self.publishing.add(job["id"])
            frozen = deepcopy(job)
        try:
            row = publish.push(frozen, self.engine.reports, body.get("ticket"))
        finally:
            with self.lock:
                self.publishing.discard(job["id"])
        with self.lock:
            job.setdefault("published", []).append(row)
            self.save(job)
            return self.detail(job)

    def job(self, body):
        job = self.jobs.get(body.get("id"))
        if not job:
            raise ValueError(tr("The task was not found"))
        return job

    def request(self, body):
        action = body.get("action", "list")
        if action == "github_push":
            return self.push(body)
        if action == "folder_pick":
            # The dialog stays open as long as the user needs, so it must not hold the lock.
            path = places.pick()
            body, action = dict(path=path), "folder_path"
            if path is None:
                return dict(cancelled=True)
        with self.lock:
            if self.draining and action in ("launch", "approve", "apply_edit", "follow", "resume"):
                raise ValueError(tr("Factory Studio is shutting down. No new task was started"))
            handler = getattr(self, "do_" + action, None) if isinstance(action, str) and re.fullmatch(r"[a-z_]{2,20}", action) else None
            if handler:
                return handler(body)
            job = self.job(body)
            job = self.engine.act(action, job, body) or job
            return self.detail(job)

    def do_language(self, body):
        if body.get("language") not in LANGUAGES:
            raise ValueError(tr("Invalid request"))
        util.atomic_write_json(self.root / "settings.json", dict(language=body["language"]))
        self.language_chosen = True
        use(body["language"])
        return self.setup()

    def do_list(self, body):
        return dict(jobs=[self.row(j) for j in sorted(self.jobs.values(), key=lambda j: j["updated"], reverse=True)], **self.setup())

    def do_launch(self, body):
        return self.engine.launch(body)

    def do_sample(self, body):
        return self.sample()

    def do_folder_path(self, body):
        return self.add_folder(str(body.get("path") or ""))

    def do_folder_scan(self, body):
        return dict(scan=places.scan(self.place(body.get("folder"))))

    def do_profile_save(self, body):
        builtin = BUILTIN.get(body.get("id"))
        if builtin and body.get("name") == tr(builtin):
            body = dict(body, name=builtin)  # Stays translatable when the language changes.
        key, items = profiles.save(profiles.load(self.read), body, self.catalog(), self.folders())
        util.atomic_write_json(self.root / profiles.FILE, items)
        return dict(self.setup(), saved=key)

    def do_profile_delete(self, body):
        items = profiles.load(self.read)
        if body.get("id") == "default" or items.pop(body.get("id"), None) is None:
            raise ValueError(tr("This project cannot be removed"))
        util.atomic_write_json(self.root / profiles.FILE, items)
        return self.setup()

    def do_catalog_save(self, body):
        util.atomic_write_json(self.root / catalog.FILE, catalog.update(self.read, body))
        return self.setup()

    def do_detail(self, body):
        return self.detail(self.job(body))

    def do_changes(self, body):
        return dict(files=self.engine.patch(self.job(body)))

    def do_rename(self, body):
        job, name = self.job(body), " ".join(str(body.get("title") or "").split())
        if not 1 <= len(name) <= 90:
            raise ValueError(tr("Name: up to 90 characters"))
        job["title"] = name
        self.save(job)
        return self.detail(job)

    def do_report(self, body):
        return self.report(self.job(body))

    def do_open_report(self, body):
        return self.reveal(self.report(self.job(body))["folder"])

    def do_open_place(self, body):
        return self.reveal(self.place(self.job(body)["workspace_key"]))

    def do_github_plan(self, body):
        return publish.plan(self.job(body), self.engine.reports)
