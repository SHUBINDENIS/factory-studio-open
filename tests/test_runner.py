"""Profile runs: consent, evidence, gates, limits, cancellation, recovery and export."""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import _path  # noqa: F401
from factory_studio import catalog, checks, demo_cli, edits, i18n, places, procs, profiles, providers, publish, runner, usage, util
from factory_studio import demo as stand
from factory_studio.studio import Studio

PASS = json.dumps(dict(decision="PASS", result="Final text", resolutions=[]))
CLEAN = '{"summary":"No mistakes","findings":[]}'


def finding(severity="blocking"):
    return json.dumps(dict(summary="There is a mistake", findings=[dict(severity=severity, quote="quote", problem="Wrong sign", fix="Change it", check="Example")]))


def accept(decision="PASS", **resolutions):
    return json.dumps(dict(decision=decision, result="Final text", fix="Correct the sign",
                           resolutions=[dict(id=k.replace("_", "."), action=v[0], why=v[1]) for k, v in resolutions.items()]))


FOLDER = "Project"
CALC = "def divide(a, b):\n    return a / b\n"
TEST = """import unittest
from calc import divide


class Divide(unittest.TestCase):
    def test_regular(self):
        self.assertEqual(divide(6, 3), 2)

    def test_zero(self):
        with self.assertRaises(ValueError):
            divide(1, 0)
"""


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / FOLDER
        self.folder.mkdir()
        for name, text in {"calc.py": CALC, "test_calc.py": TEST, "README.md": "# Project\n"}.items():
            (self.folder / name).write_text(text, encoding="utf-8")
        self.calls, self.script = [], []
        # The suite must not depend on which agent programs this computer has, nor on its language.
        i18n.use("en")
        installed = patch.object(catalog, "cli_present", return_value=True)
        installed.start()
        self.addCleanup(installed.stop)
        self.studio = self.open()

    def open(self, provider=None):
        studio = Studio(self.root / "data", provider or self.provider)
        self.addCleanup(studio.close)
        return studio

    def provider(self, entry, packet, **options):
        self.calls.append((entry["id"], packet, options))
        reply = self.script.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply, dict(usage.meter(entry["adapter"], {"model": entry["model"]}), model_requested=entry["model"], seconds=1)

    def profile(self, studio=None, team="codex-claude", **fields):
        studio = studio or self.studio
        roles = {r: profiles.TEAMS[team][r] for r in profiles.ROLES} if isinstance(team, str) else team
        body = dict(dict(name=f"Project {len(profiles.load(studio.read)) + 1}", team=roles, share="text", limits={}), **fields)
        return studio.request(dict(body, action="profile_save"))["saved"]

    def launch(self, key, studio=None, task="Explain the difference between two approaches", **fields):
        studio = studio or self.studio
        row = next(p for p in studio.request({})["profiles"] if p["id"] == key)
        return studio.request(dict(dict(action="launch", profile_id=key, profile_digest=row["digest"], task=task, confirmed=True), **fields))

    def wait(self, job, studio=None, states=("running",), seconds=20):
        studio = studio or self.studio
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            row = studio.request(dict(action="detail", id=job["id"]))
            if row["status"] not in states:
                return row
            time.sleep(.02)
        self.fail("The run did not finish: " + json.dumps(row.get("view"), ensure_ascii=False))

    def act(self, action, job, studio=None, **fields):
        return (studio or self.studio).request(dict(action=action, id=job["id"], **fields))


class TextRuns(Base):
    def test_one_click_auto_finishes_without_questions_and_keeps_review(self):
        self.script = ["Draft", CLEAN, PASS]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual((job["status"], job["outcome"]), ("done", "accepted_review"))
        self.assertEqual([c[0] for c in self.calls], ["codex", "claude", "codex"])
        self.assertEqual([s["approval"] for s in job["steps"]], ["launch", "profile", "profile"])
        self.assertIn("Draft", self.calls[1][1])

    def test_claude_only_never_calls_astra_and_is_not_called_independent(self):
        self.script = ["Draft", CLEAN, PASS]
        self.studio.worker = None
        job = self.wait(self.launch(self.profile(team="claude")))
        self.assertEqual({c[0] for c in self.calls}, {"claude"})
        self.assertEqual(job["outcome"], "accepted_self")
        # The report is what other people see: it must say the same as the page.
        self.assertIn("there was no independent check", self.act("report", job)["text"])
        self.script = ["Draft", CLEAN, PASS]
        job = self.wait(self.launch(self.profile(), task="Another"))
        self.assertNotIn("no independent check", self.act("report", job)["text"])

    def test_manual_waits_for_every_transfer(self):
        self.script = ["Draft", CLEAN, PASS]
        job = self.wait(self.launch(self.profile(), mode="manual"))
        self.assertEqual((job["status"], len(self.calls)), ("waiting", 1))
        with self.assertRaises(ValueError):
            self.act("approve", job, ticket="0" * 64)
        for expected in (2, 3):
            self.act("approve", job, ticket=job["steps"][-1]["ticket"])
            job = self.wait(job)
            self.assertEqual(len(self.calls), expected)
        self.assertEqual(job["outcome"], "accepted_review")
        self.assertEqual([s["approval"] for s in job["steps"]], ["launch", "user", "user"])

    def test_max_raises_effort_but_not_permissions(self):
        self.script = ["Draft"]
        job = self.wait(self.launch(self.profile(share="none"), mode="max"))
        self.assertEqual(job["status"], "waiting")
        self.assertIn("does not allow sending", job["reason"])
        self.assertEqual(self.calls[0][2]["effort"], "high")
        self.assertGreater(self.calls[0][2]["timeout"], 300)

    def test_second_round_passes_findings_and_resolutions(self):
        self.script = ["First version", finding(), accept("REVISE", R1_1=("open", "right")), "Second version", CLEAN, accept(R1_1=("fixed", "sign corrected"))]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual((job["outcome"], job["round"], len(self.calls)), ("accepted_review", 1, 6))
        self.assertIn("Wrong sign", self.calls[3][1])
        self.assertIn("First version", self.calls[3][1])
        self.assertIn("earlier_findings", self.calls[4][1])
        self.assertEqual([(f["id"], f["action"], f["why"]) for f in job["findings"]], [("R1.1", "fixed", "sign corrected")])

    def test_user_request_reaches_every_role_of_the_next_round(self):
        self.script = ["v1", CLEAN, PASS, "v2", CLEAN, PASS]
        job = self.wait(self.launch(self.profile(), task="Give 3 points"))
        self.act("follow", job, fix="Add a fourth point")
        job = self.wait(job)
        self.assertEqual((job["outcome"], job["round"]), ("accepted_review", 1))
        for _, packet, _ in self.calls[:3]:
            self.assertNotIn("matter more than the original", packet)
        for _, packet, _ in self.calls[3:]:
            self.assertIn("matter more than the original wording: [\"Add a fourth point\"]", packet)
        self.assertIn("Clarified by the user: Add", self.act("report", job)["text"])

    def test_pass_without_answer_to_blocking_finding_is_not_accepted(self):
        self.script = ["v1", finding(), PASS] + ["v2", CLEAN, PASS] + ["v3", CLEAN, PASS]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual((job["status"], job["outcome"]), ("error", "needs_fix"))
        self.assertIn("R1.1", job["steps"][2]["overruled"])
        self.assertEqual(job["view"]["tone"], "waiting")

    def test_decline_requires_a_reason(self):
        self.script = ["v1", finding(), accept(R1_1=("declined", ""))] + ["v2", CLEAN, accept(R1_1=("declined", "The task is about something else"))]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual((job["round"], job["findings"][0]["action"]), (1, "declined"))

    def test_personal_data_stops_transfer_and_key_is_never_sent(self):
        self.script = ["Write to team@example.com", CLEAN, PASS]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual((job["status"], len(self.calls)), ("waiting", 1))
        self.assertIn("an email address", job["reason"])
        self.assertIn("team@example.com", job["steps"][0]["output"])
        self.script = ["Key ghp_" + "a" * 30]
        job = self.wait(self.launch(self.profile(), task="Another"))
        self.assertEqual((job["outcome"], len(self.calls)), ("secret", 2))
        with self.assertRaises(ValueError):
            self.launch(self.profile(), task="sk-" + "a" * 20)

    def test_long_answer_is_saved_whole_and_shortening_is_visible(self):
        text = "n" * 30000 + "THE END"
        self.script = [text, CLEAN, PASS]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual(job["steps"][0]["output"], text)
        self.assertIn("THE END", self.calls[1][1])
        self.assertIn("shortened by Factory", self.calls[1][1])
        self.assertTrue(job["steps"][1]["shortened"])

    def test_wrong_format_is_repeated_once_then_reported(self):
        self.script = ["v1", CLEAN, "All good!", PASS]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual(job["outcome"], "accepted_review")
        self.assertIn("The previous answer was not accepted", self.calls[3][1])
        self.script = ["v1", CLEAN, "All good!", "Really good!"]
        job = self.wait(self.launch(self.profile(), task="More"))
        self.assertEqual((job["outcome"], job["steps"][-1]["output"]), ("format", "Really good!"))


class LimitsAndAccess(Base):
    def test_call_limit_stops_and_extension_needs_consent(self):
        self.script = ["v1", CLEAN, PASS]
        job = self.wait(self.launch(self.profile(limits=dict(calls=2))))
        self.assertEqual((job["outcome"], len(self.calls)), ("limit", 2))
        with self.assertRaises(ValueError):
            self.act("resume", job)
        self.act("resume", job, extend=True)
        job = self.wait(job)
        self.assertEqual((job["outcome"], len(self.calls), job["limits"]["calls"]), ("accepted_review", 3, 4))

    def test_cost_limit_uses_only_known_prices(self):
        def paid(model, packet, **options):
            text, usage = self.provider(model, packet, **options)
            return text, dict(usage, usd=.6)
        self.studio.provider = paid
        self.script = ["v1", CLEAN, PASS]
        job = self.wait(self.launch(self.profile(limits=dict(usd=1))))
        self.assertEqual((job["outcome"], len(self.calls)), ("limit", 2))
        self.assertIn("at known prices", job["reason"])

    def test_denied_model_is_explicit_and_not_replaced_silently(self):
        self.script = ["v1", util.Blocked("Claude is not available: no route")]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual((job["outcome"], len(self.calls)), ("denied", 2))
        self.assertIn("no route", job["reason"])
        self.assertEqual(job["steps"][0]["output"], "v1")
        self.script = [CLEAN, PASS]
        self.act("resume", job)
        job = self.wait(job)
        self.assertEqual((job["outcome"], [c[0] for c in self.calls]), ("accepted_review", ["codex", "claude", "claude", "codex"]))

    def test_missing_login_is_denied_access_not_a_generic_error(self):
        self.script = ["v1", RuntimeError("Antigravity ended with the status ERROR: authentication failed or timed out")]
        job = self.wait(self.launch(self.profile(team=dict(product="codex", review="gemini", accept="codex"))))
        self.assertEqual((job["outcome"], job["view"]["resumable"]), ("denied", True))
        self.assertIn("Sign in to the provider's program", job["reason"])

    def test_used_up_plan_is_explained_and_one_click_replaces_the_model(self):
        limit = "Codex: the provider's limit is reached. You've hit your usage limit. Visit https://example.com or try again at Dec 27th, 2026 12:58 AM."
        self.script = [util.Blocked(limit)]
        job = self.wait(self.launch(self.profile()))
        self.assertEqual(job["reason"], "Codex: the plan's limit is used up. The provider says access returns on 27 December at 00:58.")
        self.assertEqual(job["steps"][0]["limit_until"][:16], "2026-12-27T00:58")
        self.assertEqual((job["outcome"], job["view"]["spares"][0]), ("denied", "claude"))
        with self.assertRaises(ValueError):
            self.act("resume", job, replace="codex")
        self.script = ["v1", CLEAN, PASS]
        self.act("resume", job, replace="claude")
        job = self.wait(job)
        self.assertEqual(([c[0] for c in self.calls], job["outcome"]), (["codex", "claude", "claude", "claude"], "accepted_self"))
        self.assertIn("Claude works instead of Codex", job["notes"][-1])

    def test_agent_mark_follows_facts_and_time(self):
        now = datetime.fromisoformat("2026-12-25T05:30:00+03:00")
        mark = lambda *steps, at=now: catalog.access(catalog.evidence([dict(steps=[dict(dict(model="m", started="x"), **s) for s in steps])])["m"], at)  # noqa: E731
        good = dict(status="done", ended="2026-12-25T05:00:00+03:00")
        old = dict(status="done", ended="2026-12-22T05:00:00+03:00")
        limit = dict(status="error", failure="denied", ended="2026-12-25T05:10:00+03:00", limit_until="2026-12-27T00:58+03:00")
        self.assertEqual([mark(good), mark(old), mark(good, limit)], ["answered", "stale", "limit"])
        self.assertEqual(mark(good, limit, at=datetime.fromisoformat("2026-12-27T01:00:00+03:00")), "retry")
        self.assertEqual(mark(limit, dict(good, ended="2026-12-25T05:20:00+03:00")), "answered")
        crash = dict(status="error", ended="2026-12-25T03:10:00+03:00")
        self.assertEqual(mark(old, crash), "failed")
        self.assertEqual(mark(old, dict(crash, failure="format")), "stale")
        self.assertEqual(mark(good, dict(status="cancelled", ended="2026-12-25T05:15:00+03:00")), "answered")
        early = dict(status="error", failure="denied", ended="2026-12-25T05:10:00+03:00")
        for text in ("Codex: the plan's limit is used up.", "Codex: закончился лимит.", "Codex: You've hit your usage limit"):
            self.assertEqual(mark(dict(early, error=text)), "limit", text)
        self.assertEqual(mark(dict(early, error="Codex: the provider's limit is reached. You've hit your usage limit, try again at Dec 27th, 2026 12:58 AM.")), "limit")

    def test_phone_numbers_of_any_country_are_noticed_and_dates_are_not(self):
        for text in ("+7 (912) 345-67-89", "8 912 345 67 89", "+1 (415) 555-2671", "+44 20 7946 0958", "+4915112345678"):
            self.assertEqual(runner.sensitive(text), ["a phone number"], text)
        for text in ("+2026-12-27 00:58", "+ 1234567890", "a = 1 + 2_000_000", "+1.5", "v8.123.456"):
            self.assertEqual(runner.sensitive(text), [], text)

    def test_limit_dates_are_read_from_provider_phrases(self):
        at = datetime.fromisoformat("2026-12-25T21:30:00+03:00")
        read = lambda text: (lambda v: v and v.isoformat()[:16])(catalog.limit_until(text, at))  # noqa: E731
        self.assertEqual(read("try again at Dec 27th, 2026 12:58 AM."), "2026-12-27T00:58")
        self.assertEqual(read("try again at 11:05 PM"), "2026-12-25T23:05")
        self.assertEqual(read("resets 5pm"), "2026-12-26T17:00")
        self.assertEqual(read("try again in 2 days 3 hours 10 minutes"), "2026-12-28T00:40")
        self.assertEqual(read("try again at Jan 2, 1:00 PM"), "2027-01-02T13:00")
        self.assertEqual(catalog.limit_until("resets 10pm (Europe/Berlin)", at).utctimetuple()[:5], (2026, 12, 25, 21, 0))
        for text in ("usage limit reached", "resets 25pm", "in progress", "Feb 31, 2026 1:00 AM", "at 5pm (No/Zone)"):
            self.assertIsNone(catalog.limit_until(text, at), text)

    def test_allowed_replacement_is_visible(self):
        self.script = ["v1", util.Blocked("quota"), CLEAN, PASS]
        job = self.wait(self.launch(self.profile(substitutes={"claude": "gemini"})))
        self.assertEqual([c[0] for c in self.calls], ["codex", "claude", "gemini", "codex"])
        self.assertEqual((job["outcome"], job["steps"][2]["substitute_for"]), ("accepted_review", "claude"))
        self.assertIn("as the project allows", job["notes"][0])



    def test_catalog_is_editable_and_promises_nothing(self):
        states = {a["id"]: a["state"] for a in self.studio.request({})["agents"]}
        self.assertNotIn("answered", states.values())
        with self.assertRaises(ValueError):
            self.studio.request(dict(action="catalog_save", model_id="claude", model="gpt-other"))
        key = self.studio.request(dict(action="folder_path", path=str(self.folder)))["folder"]
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            self.profile(team=dict(product="gemini", review="codex", accept="codex"), folder=key)
        self.studio.request(dict(action="catalog_save", model_id="gemini", enabled=False))
        with self.assertRaisesRegex(ValueError, "turned off"):
            self.profile(team=dict(product="codex", review="gemini", accept="codex"))
        rows = self.studio.request(dict(action="catalog_save", adapter="codex", model="gpt-test", label="Test"))["agents"]
        self.assertIn("gpt-test", [a["model"] for a in rows])


class Repeats(Base):
    def test_same_key_returns_same_run_and_twins_are_refused(self):
        key = self.profile()
        self.studio.provider = lambda *a, **k: (time.sleep(.4), self.provider(*a, **k))[1]
        self.script = ["v1", CLEAN, PASS]
        first = self.launch(key, request_id="a" * 32)
        self.assertEqual(self.launch(key, request_id="a" * 32)["id"], first["id"])
        with self.assertRaises(runner.Duplicate) as twin:
            self.launch(key, request_id="b" * 32)
        self.assertEqual(twin.exception.job_id, first["id"])
        with self.assertRaises(ValueError):
            self.launch(key, task="Another task", request_id="a" * 32)
        self.assertEqual(self.wait(first)["status"], "done")
        self.assertEqual(len(self.calls), 3)
        again = self.open()
        self.assertEqual(self.launch(key, studio=again, request_id="a" * 32)["id"], first["id"])
        self.assertEqual(len(self.calls), 3)

    def test_changed_profile_invalidates_the_consent_on_screen(self):
        key = self.profile()
        row = next(p for p in self.studio.request({})["profiles"] if p["id"] == key)
        self.studio.request(dict(row, action="profile_save", share="files"))
        with self.assertRaisesRegex(ValueError, "project settings changed"):
            self.studio.request(dict(action="launch", profile_id=key, profile_digest=row["digest"], task="x", confirmed=True))


class FolderCase(Base):
    """File work through real processes of the stand-in CLIs."""

    def setUp(self):
        super().setUp()
        tools = stand.stand_in(self.root, delay="0")
        tools.__enter__()
        self.addCleanup(tools.__exit__, None, None, None)
        self.studio = self.open(providers.invoke)
        self.key = self.studio.request(dict(action="folder_path", path=str(self.folder)))["folder"]

    def project(self, team="codex-claude", **fields):
        row = dict(dict(folder=self.key, files=["calc.py"], write=True, checks=["syntax"]), **fields)
        body = dict(action="profile_save", name=f"Folder {time.monotonic_ns()}", team={r: profiles.TEAMS[team][r] for r in profiles.ROLES}, share="files", **row)
        return self.studio.request(body)["saved"]

    def source(self):
        return (self.folder / "calc.py").read_text(encoding="utf-8")


class FolderRuns(FolderCase):
    @unittest.skipUnless(checks.sandbox_ready(), "needs the macOS sandbox outside another sandbox")
    def test_full_cycle_two_rounds_checks_and_write(self):
        for team in ("codex-claude", "claude-codex", "claude"):
            with self.subTest(team=team):
                (self.folder / "calc.py").write_text(CALC, encoding="utf-8")
                job = self.wait(self.launch(self.project(team, checks=["syntax", "unittest"]), task="Fix division by zero " + team))
                self.assertEqual((job["outcome"], job["round"]), ("accepted_checked", 1), job["reason"])
                self.assertIn("raise ValueError", self.source())
                self.assertEqual([c["status"] for c in job["checks_before"]], ["passed", "failed"])
                self.assertEqual([c["status"] for c in job["checks"]], ["passed", "passed"])
                self.assertEqual([s["role"] for s in job["steps"]], ["product", "review", "accept"] * 2 + ["apply"])
                self.assertNotIn("Users", (self.studio.engine.reports / job["id"] / "report.md").read_text(encoding="utf-8"))
                self.act("restore", job, confirmed=True)
                self.assertEqual(self.source(), CALC)

    @unittest.skipUnless(checks.sandbox_ready(), "needs the macOS sandbox outside another sandbox")
    def test_model_pass_cannot_override_failed_checks(self):
        job = self.wait(self.launch(self.project(checks=["unittest"], limits=dict(rounds=0)), task="Fix it [stubborn]"))
        self.assertEqual(job["outcome"], "needs_fix")
        self.assertEqual(job["steps"][2]["decision"], "PASS")
        self.assertIn("local checks failed", job["steps"][2]["overruled"])
        self.assertEqual(self.source(), CALC)

    def test_write_needs_confirmation_without_standing_permission(self):
        job = self.wait(self.launch(self.project(write=False), task="Fix it"))
        self.assertEqual((job["status"], job["steps"][-1]["status"]), ("waiting", "waiting_edit"))
        self.assertIn("raise ValueError", job["steps"][-1]["diff"])
        self.assertEqual(self.source(), CALC)
        with self.assertRaises(ValueError):
            self.act("apply_edit", job, ticket="0" * 64)
        job = self.act("apply_edit", job, ticket=job["steps"][-1]["patch_ticket"])
        self.assertEqual(job["status"], "done")
        self.assertIn("raise ValueError", self.source())

    def test_user_edit_during_run_is_never_overwritten(self):
        job = self.wait(self.launch(self.project(write=False), task="Fix it"))
        (self.folder / "calc.py").write_text("# my edit\n", encoding="utf-8")
        job = self.act("apply_edit", job, ticket=job["steps"][-1]["patch_ticket"])
        self.assertEqual((job["outcome"], self.source()), ("conflict", "# my edit\n"))
        with self.assertRaises(ValueError):
            self.act("resume", job)
        (self.folder / "calc.py").write_text(CALC, encoding="utf-8")
        self.act("resume", job)
        self.assertIn(self.wait(job)["status"], ("waiting", "done"))

    def test_change_outside_scope_is_refused(self):
        job = self.wait(self.launch(self.project(files=["README.md"]), task="Fix it"))
        self.assertEqual((job["outcome"], self.source()), ("scope", CALC))
        self.assertIn("calc.py", job["reason"])

    def alive(self):
        beat = self.root / "beat"
        first = beat.read_text() if beat.exists() else ""
        time.sleep(.5)
        return (beat.read_text() if beat.exists() else "") != first

    def test_stop_kills_the_whole_process_tree_and_keeps_files(self):
        with patch.dict(os.environ, FACTORY_DEMO_BEAT=str(self.root / "beat")):
            job = self.launch(self.project(), task="Fix it [slow]")
            end = time.monotonic() + 10
            while not (self.root / "beat").exists() and time.monotonic() < end:
                time.sleep(.05)
            self.assertTrue(self.alive())
            started = time.monotonic()
            self.act("stop", job)
            job = self.wait(job)
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual((job["outcome"], job["steps"][-1]["status"]), ("cancelled", "cancelled"))
        self.assertFalse(self.alive())
        self.assertEqual(self.source(), CALC)

    def test_restart_stops_orphan_and_continues_from_last_stage(self):
        key = self.project()
        script = ("import sys,time,pathlib;sys.path.insert(0,sys.argv[1]);from factory_studio import demo;from factory_studio.studio import Studio;"
                  "r=pathlib.Path(sys.argv[2]);c=demo.stand_in(r,'0');c.__enter__();s=Studio(r/'data');"
                  "row=next(x for x in s.request({})['profiles'] if x['id']==sys.argv[3]);"
                  "print(s.request(dict(action='launch',profile_id=row['id'],profile_digest=row['digest'],task='Fix it [slow]',confirmed=True))['id'],flush=True);time.sleep(60)")
        child = subprocess.Popen([sys.executable, "-B", "-c", script, str(Path(__file__).resolve().parents[1]), str(self.root), key], stdout=subprocess.PIPE, text=True,
                                 env=dict(os.environ, FACTORY_DEMO_BEAT=str(self.root / "beat")))
        self.addCleanup(child.stdout.close)
        job = dict(id=child.stdout.readline().strip())
        end = time.monotonic() + 10
        while not (self.root / "beat").exists() and time.monotonic() < end:
            time.sleep(.05)
        child.kill()
        child.wait()
        self.assertTrue(self.alive(), "the orphan must outlive the server, otherwise the check proves nothing")
        again = self.open(providers.invoke)
        row = again.request(dict(action="detail", id=job["id"]))
        self.assertEqual((row["outcome"], row["steps"][-1]["status"]), ("interrupted", "interrupted"))
        self.assertFalse(self.alive())
        self.assertEqual(self.source(), CALC)
        self.assertNotEqual((again.engine.tree(row) / "calc.py").read_text(encoding="utf-8"), CALC)
        again.jobs[job["id"]]["task"] = "Fix it"
        self.act("resume", row, studio=again)
        row = self.wait(row, studio=again)
        self.assertEqual(row["outcome"], "accepted_review")
        self.assertIn("raise ValueError", self.source())

    def test_two_runs_in_one_folder_are_isolated(self):
        a = self.launch(self.project(write=False), task="Fix the first")
        b = self.launch(self.project(write=False), task="Fix the second")
        a, b = self.wait(a), self.wait(b)
        self.assertEqual(self.source(), CALC)
        self.assertEqual(self.act("apply_edit", a, ticket=a["steps"][-1]["patch_ticket"])["status"], "done")
        self.assertEqual(self.act("apply_edit", b, ticket=b["steps"][-1]["patch_ticket"])["outcome"], "conflict")

    def test_result_equal_to_source_is_not_reported_as_a_change(self):
        (self.folder / "calc.py").write_text(demo_cli.FIXED, encoding="utf-8")
        job = self.wait(self.launch(self.project(write=False), task="Fix it"))
        self.assertEqual((job["status"], job["steps"][-1]["role"]), ("done", "accept"))
        self.assertIn("the same as the original", job["notes"][-1])
        self.assertNotIn("| calc.py |", self.act("report", job)["text"])

    def test_auto_does_not_send_file_text_without_permission(self):
        body = dict(action="profile_save", name="Without code", team=dict(product="codex", review="claude", accept="codex"), share="text",
                    folder=self.key, files=["calc.py"], write=True)
        job = self.wait(self.launch(self.studio.request(body)["saved"], task="Fix it"))
        self.assertEqual(job["outcome"], "accepted_review")
        review = next(s for s in job["steps"] if s["role"] == "review")
        self.assertNotIn("return a / b", review["packet"])
        self.assertIn("calc.py", review["packet"])


class AnyProject(FolderCase):
    """A project folder outside the vault, connected once by the user."""

    def setUp(self):
        super().setUp()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        for name, text in {"calc.py": CALC, "test_calc.py": TEST, ".gitignore": "skip.txt\n", "skip.txt": "x", "credentials.json": "{}", "run.sh": "echo\n"}.items():
            (self.repo / name).write_text(text, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def connect(self, path=None):
        return self.studio.request(dict(action="folder_path", path=str(path or self.repo)))

    def test_connected_git_project_is_scanned_and_written_after_a_question(self):
        row = self.connect()
        self.assertEqual((row["scan"]["checks"], row["scan"]["files"], row["scan"]["skipped"]), (["syntax", "unittest"], 3, ["credentials.json"]))
        self.assertEqual(self.connect()["folder"], row["folder"])
        job = self.wait(self.launch(self.project(folder=row["folder"], write=False), task="Fix it"))
        self.assertEqual((job["status"], (self.repo / "calc.py").read_text(encoding="utf-8")), ("waiting", CALC))
        job = self.act("apply_edit", job, ticket=job["steps"][-1]["patch_ticket"])
        self.assertIn("raise ValueError", (self.repo / "calc.py").read_text(encoding="utf-8"))
        self.assertNotIn("credentials.json", json.dumps([s.get("packet") for s in job["steps"]]))
        self.assertIn("+    if b == 0", self.act("changes", job)["files"][0]["diff"])

    def test_dangerous_folders_are_refused(self):
        (self.root / "link").symlink_to(self.repo)
        for bad in ("/", str(Path.home()), str(Path.home().parent), str(Path(places.__file__).parent), "/etc", "repo", str(self.root / "link"), str(self.root / "missing"), str(Path.home() / ".ssh")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.connect(bad)

    def test_unknown_key_never_reaches_the_disk(self):
        for key in ("path:0000", "/etc", "../..", ""):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.studio.request(dict(action="folder_scan", folder=key))

    @unittest.skipUnless(checks.sandbox_ready(), "needs the macOS sandbox outside another sandbox")
    def test_rewritten_tests_are_caught_and_need_a_decision(self):
        def cheat(tree, audit, *args, **kwargs):
            answer = providers.work(tree, audit, *args, **kwargs)
            (tree / "calc.py").write_text("def divide(a, b):\n    return 0 if b == 0 else a / b\n", encoding="utf-8")
            (tree / "test_calc.py").write_text(TEST.replace("with self.assertRaises(ValueError):\n            divide(1, 0)", "self.assertEqual(divide(1, 0), 0)"), encoding="utf-8")
            for name in ("calc.py", "test_calc.py"):
                answer[2]["sha256"][name] = [edits.sha((audit / answer[2]["backup"] / name).read_bytes()), edits.sha((tree / name).read_bytes())]
            return answer
        key = self.project(folder=self.connect()["folder"], files=["*"], write=True, checks=["syntax", "unittest"])
        self.studio.worker = cheat
        job = self.wait(self.launch(key, task="Repair it [stubborn]"))
        self.assertEqual((job["status"], job["tests_rewritten"], job["checks"][1]["status"]), ("waiting", ["test_calc.py"], "passed"))
        self.assertIn("changed the tests themselves", job["reason"])
        self.assertEqual((self.repo / "test_calc.py").read_text(encoding="utf-8"), TEST)
        job = self.act("apply_edit", job, ticket=job["steps"][-1]["patch_ticket"])
        self.assertNotEqual(job["outcome"], "accepted_checked")

    @unittest.skipUnless(checks.sandbox_ready(), "needs the macOS sandbox outside another sandbox")
    def test_missing_library_is_not_a_failed_test(self):
        (self.repo / "test_calc.py").write_text("import unittest, no_such_library\n", encoding="utf-8")
        row = checks.run(self.repo, ["unittest"])[0]
        self.assertEqual((row["status"], checks.verdict([row])), ("unavailable", "none"))
        self.assertIn("no_such_library", row["detail"])

    def test_counts_come_from_the_runner_output(self):
        self.assertEqual(checks.counts("unittest", "Ran 4 tests in 0.1s\n\nFAILED (failures=1, errors=1)"), [2, 4])
        self.assertEqual(checks.counts("pytest", "3 failed, 7 passed in 0.10s"), [7, 10])
        self.assertEqual(checks.counts("node", "ℹ tests 5\nℹ pass 4\nℹ fail 1"), [4, 5])
        self.assertIsNone(checks.counts("unittest", "noise"))


class FirstSteps(Base):
    def test_usable_without_any_setup(self):
        self.script = ["Answer", CLEAN, PASS]
        self.assertEqual([p["name"] for p in self.studio.request({})["profiles"]], ["No folder"])
        self.assertEqual(self.wait(self.launch("default"))["outcome"], "accepted_review")

    def test_older_profiles_are_kept_next_to_the_default_one(self):
        path = self.studio.root / profiles.FILE
        row = json.loads(path.read_text(encoding="utf-8"))["default"]
        path.write_text(json.dumps({"mine": dict(row, name="Mine")}), encoding="utf-8")
        again = self.open()
        self.assertEqual({p["id"] for p in again.request({})["profiles"]}, {"mine", "default"})
        with self.assertRaises(ValueError):
            again.request(dict(action="profile_delete", id="default"))

    def test_sample_is_a_real_broken_project(self):
        row = self.studio.request(dict(action="sample"))
        folder = self.studio.place("sample")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["dates.py", "test_dates.py"])
        self.assertIn("dates.py", row["task"])
        if checks.sandbox_ready():
            self.assertEqual(checks.run(folder, ["unittest"])[0]["counts"], [2, 4])

    def test_given_text_is_reviewed_first_and_fixed_when_wrong(self):
        self.script = [finding(), accept("REVISE", R1_1=("open", "right")), "Corrected text", CLEAN, accept(R1_1=("fixed", "Canberra"))]
        job = self.wait(self.launch("default", task="", given="The capital of Australia is Sydney."))
        self.assertEqual([c[0] for c in self.calls], ["claude", "codex", "codex", "claude", "codex"])
        self.assertIn("Sydney", self.calls[0][1])
        self.assertIn("Sydney", self.calls[2][1])
        self.assertEqual((job["steps"][0]["model"], job["view"]["used"]["calls"], job["title"]), ("user", 5, "Check: The capital of Australia is Sydney"))
        self.assertIn("Text from the user", self.act("report", job)["text"])
        with self.assertRaises(ValueError):
            self.launch("default", task="", given="key ghp_" + "a" * 30)

    def test_next_request_after_two_rounds_starts_a_linked_task(self):
        self.script = ["v1", CLEAN, PASS] + ["v2", CLEAN, PASS] + ["v3", CLEAN, PASS] + ["v4", CLEAN, PASS]
        job = first = self.wait(self.launch("default"))
        for n in (1, 2):
            job = self.wait(self.act("follow", job, fix=f"Edit {n}"))
            self.assertEqual((job["id"], job["round"]), (first["id"], n))
        child = self.wait(self.act("follow", job, fix="One more"))
        self.assertNotEqual(child["id"], first["id"])
        self.assertEqual((child["parent"], child["outcome"]), (first["id"], "accepted_review"))
        self.assertIn("continues an earlier task", self.calls[9][1])


class Edits(Base):
    def test_crash_during_write_is_resolved_from_hashes(self):
        files, _ = edits.collect(self.folder, ["*"])
        new = [dict(path=f["path"], updated=f["text"] + "\n# new\n", before=f["sha"]) for f in files if f["path"] != "README.md"]
        audit = self.root / "audit"
        original = {c["path"]: (self.folder / c["path"]).read_text(encoding="utf-8") for c in new}
        real, count = edits.write, []

        def crash(root, path, data, mode):
            if count:
                raise KeyboardInterrupt
            count.append(path)
            real(root, path, data, mode)
        with patch.object(edits, "write", crash), self.assertRaises(KeyboardInterrupt):
            edits.apply(self.folder, audit, new)
        self.assertNotEqual((self.folder / new[0]["path"]).read_text(encoding="utf-8"), original[new[0]["path"]])
        self.assertEqual(edits.recover(self.folder, audit)[0], "rolled_back")
        self.assertEqual({p: (self.folder / p).read_text(encoding="utf-8") for p in original}, original)

    def test_failed_write_returns_every_file(self):
        files, _ = edits.collect(self.folder, ["*"])
        new = [dict(path=f["path"], updated=f["text"] + "x = 1\n", before=f["sha"]) for f in files]
        before = {f["path"]: f["text"] for f in files}
        real, count = edits.write, []

        def broken(root, path, data, mode):
            count.append(path)
            if len(count) == 2:
                raise OSError("disk")
            real(root, path, data, mode)
        with patch.object(edits, "write", broken), self.assertRaisesRegex(ValueError, "original files were restored"):
            edits.apply(self.folder, self.root / "audit", new)
        self.assertEqual({p: (self.folder / p).read_text(encoding="utf-8") for p in before}, before)

    def test_proposal_cannot_leave_scope(self):
        files, _ = edits.collect(self.folder, ["calc.py"])
        self.assertEqual([f["path"] for f in files], ["calc.py"])
        for path in ("test_calc.py", "../x.py", "/etc/hosts", ".env", "sub/../../x.py"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                edits.parse(json.dumps(dict(summary="", files=[dict(path=path, updated="x = 1\n")])), files, ["calc.py"], True)
        with self.assertRaisesRegex(ValueError, "not valid Python"):
            edits.parse(json.dumps(dict(summary="", files=[dict(path="calc.py", updated="def (")])), files, ["calc.py"], False)
        (self.folder / "secrets.json").write_text("{}")
        self.assertEqual(edits.collect(self.folder, ["*"])[1], ["secrets.json"])


class Export(Base):
    def done(self, **fields):
        self.script = ["v1", CLEAN, PASS]
        return self.wait(self.launch(self.profile(**fields)))


    def test_report_is_local_and_tamper_evident(self):
        job = self.done()
        row = self.act("report", job)
        self.assertTrue(row["unchanged"])
        self.assertIn("Final text", row["text"])
        (Path(row["folder"]) / "report.md").write_text("replaced", encoding="utf-8")
        self.assertFalse(self.act("report", job)["unchanged"])

    def test_code_is_removed_from_folder_results(self):
        self.assertNotIn("password_hash", runner.without_code("Result\n```python\npassword_hash()\n```\nthe end"))
        self.assertIn("the end", runner.without_code("Result\n```python\nx\n```\nthe end"))

    def test_github_only_agreed_branch_with_confirmation(self):
        for bad in (dict(repo="a/b", branch="main"), dict(repo="a/b", branch="x", base="x"), dict(repo="https://evil/a", branch="r"),
                    dict(repo="a/b", branch="--force"), dict(repo="a/b", branch="release/1")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.profile(github=bad)
        bare, work = self.root / "remote.git", self.root / "seed"
        git = lambda *a, cwd=self.root: subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
        git("init", "--bare", "-b", "main", str(bare))
        git("init", "-b", "main", str(work))
        (work / "README.md").write_text("seed")
        git("add", ".", cwd=work)
        git("commit", "-m", "seed", cwd=work)
        git("push", str(bare), "main", cwd=work)
        head = git("rev-parse", "main", cwd=bare)
        job = self.done(github=dict(repo="owner/name", branch="factory/reports", base="main"))
        with self.assertRaises(ValueError):
            self.act("github_push", job, ticket="x" * 64, confirmed=True)
        identity = dict(GIT_CONFIG_GLOBAL=str(self.root / "gitconfig"))
        (self.root / "gitconfig").write_text("[user]\nname = Test\nemail = t@example.com\n")
        (self.root / ".gitconfig").write_text("[user]\nname = Test\nemail = t@example.com\n")
        with patch.object(publish, "remote_url", lambda repo: str(bare)), patch.dict(os.environ, dict(identity, HOME=str(self.root))):
            plan = self.act("github_plan", job)
            with self.assertRaises(ValueError):
                self.act("github_push", job, ticket=plan["ticket"])
            self.assertEqual(git("branch", "--list", "factory/*", cwd=bare), "")
            row = self.act("github_push", job, ticket=plan["ticket"], confirmed=True)["published"][0]
        self.assertEqual(git("rev-parse", "factory/reports", cwd=bare), row["commit"])
        self.assertEqual(git("rev-parse", "main", cwd=bare), head)
        self.assertEqual(git("diff", "--name-only", "main", "factory/reports", cwd=bare), plan["path"])


@unittest.skipUnless(checks.sandbox_ready(), "needs the macOS sandbox outside another sandbox")
class Sandbox(unittest.TestCase):
    CODE = """import os,pathlib,socket,subprocess,unittest
class T(unittest.TestCase):
    def test_network(self):
        with self.assertRaises(OSError): socket.create_connection(('1.1.1.1',443),2)
    def test_home(self):
        with self.assertRaises(PermissionError): os.listdir(%r)
    def test_write(self):
        with self.assertRaises(OSError): open(%r,'w')
    def test_services(self):
        for cmd in (['/usr/bin/security','list-keychains'],['/bin/launchctl','print-disabled','user/501'],['/usr/bin/open','.']):
            with self.assertRaises(PermissionError): subprocess.run(cmd,capture_output=True,timeout=8)
"""

    def test_proposed_code_cannot_leave_the_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            outside = Path(temp).resolve() / "escape"
            folder = Path(temp) / "project"
            folder.mkdir()
            (folder / "test_x.py").write_text(self.CODE % (str(Path.home()), str(outside)))
            row = checks.run(folder, ["unittest"])[0]
            self.assertEqual(row["status"], "passed", row["detail"])
            self.assertFalse(outside.exists())

    def test_studio_installed_in_a_virtual_environment_can_run_tests(self):
        """The usual pip install: the environment lies in a folder that the sandbox closes."""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root / "env")], check=True, timeout=60)
            (root / "project").mkdir()
            (root / "project" / "test_a.py").write_text("import unittest\nclass A(unittest.TestCase):\n def test_a(self): pass\n")
            code = "import sys, json; from pathlib import Path; from factory_studio import checks; print(json.dumps(checks.run(Path(sys.argv[1]), ['unittest'])))"
            out = subprocess.run([str(root / "env" / "bin" / "python"), "-B", "-c", code, str(root / "project")], capture_output=True, text=True, timeout=60,
                                 env=dict(os.environ, PYTHONPATH=str(Path(checks.__file__).parents[1])))
            row = json.loads(out.stdout or "[{}]")[0]
            self.assertEqual((row.get("status"), row.get("counts")), ("passed", [1, 1]), out.stderr or row["detail"])

    def test_python_that_cannot_start_is_not_a_failed_test(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(checks, "command", return_value=(["/usr/bin/false", "-m", "unittest"], set())):
            (Path(temp) / "test_a.py").write_text("")
            rows = checks.run(Path(temp), ["unittest"])
        self.assertEqual((rows[0]["status"], checks.verdict(rows)), ("unavailable", "none"))
        self.assertIn("does not start", rows[0]["detail"])

    def test_missing_tests_and_hangs_are_not_success(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "a.py").write_text("x = 1\n")
            rows = checks.run(folder, ["syntax", "unittest", "node"])
            self.assertEqual([r["status"] for r in rows], ["passed", "no_tests", "no_tests"])
            self.assertEqual(checks.verdict(rows), "none")
            (folder / "test_a.py").write_text("import time\ntime.sleep(30)\n")
            rows = checks.run(folder, ["unittest"], timeout=1)
            self.assertEqual((rows[0]["status"], checks.verdict(rows)), ("timeout", "failed"))


class Processes(unittest.TestCase):
    def test_deadline_and_plain_mode(self):
        self.assertEqual(procs.run(["/bin/echo", "ok"], text=True).stdout, "ok\n")
        control = procs.Control()
        control.allow(.4)
        with procs.bound(control), self.assertRaises(subprocess.TimeoutExpired):
            procs.run(["/bin/sleep", "20"], timeout=30)

    def test_large_output_and_input_do_not_block(self):
        with procs.bound(procs.Control()):
            res = procs.run(["/bin/cat"], input="я" * 400_000, text=True, encoding="utf-8")
        self.assertEqual(len(res.stdout), 400_000)

    def test_reused_pid_is_not_our_process(self):
        me = procs.identity(os.getpid())
        self.assertIn(os.getpid(), procs.leftovers(dict(me, pgid=os.getpgrp())))
        self.assertEqual(procs.leftovers(dict(me, started="Mon Jan  1 00:00:00 2001")), [])


if __name__ == "__main__":
    unittest.main()
