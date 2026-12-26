"""Adapters speak the real CLI formats; replies here are recorded shapes, no model is called."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import _path  # noqa: F401
from factory_studio import catalog, demo, places, providers, usage, util
from factory_studio.studio import Studio

ENTRY = {k: dict(v, id=k) for k, v in catalog.BUILTIN.items()}


def lines(*events):
    return "\n".join(json.dumps(e) for e in events)


def codex(text="ready", **turn):
    return lines(dict(type="item.completed", item=dict(type="agent_message", text=text)), dict(type="turn.completed", usage=dict(input_tokens=10, output_tokens=5), **turn))


class Replies(unittest.TestCase):
    def call(self, entry, stdout, code=0, stderr="", **options):
        def fake(cmd, **kwargs):
            self.cmd, self.sent, self.cwd = cmd, kwargs["input"], kwargs["cwd"]
            return subprocess.CompletedProcess(cmd, code, stdout, stderr)
        with patch.object(providers.procs, "run", fake), patch.object(providers, "executable", lambda a: a):
            return providers.invoke(ENTRY[entry], "packet", **options)

    def test_codex_text_and_unnamed_model(self):
        text, row = self.call("codex", codex())
        self.assertEqual((text, row["tokens"], row["model"], row["model_requested"]), ("ready", 15, None, "gpt-6.3-astra"))
        self.assertIsNone(usage.confirmed_model(row))
        self.assertEqual(self.cmd[self.cmd.index("--sandbox") + 1], "read-only")
        self.assertIn("shell_tool", self.cmd)
        self.assertEqual(self.cmd[self.cmd.index("--web-search") + 1], "disabled")

    def test_claude_model_price_and_no_tools(self):
        reply = json.dumps(dict(is_error=False, result=" answer ", total_cost_usd=.01, usage=dict(input_tokens=3, output_tokens=2, cache_read_input_tokens=7),
                                modelUsage={"claude-opus-5-6-20261101": {}}))
        text, row = self.call("claude", reply, effort="high")
        self.assertEqual((text, row["model"], row["usd"], row["input"]), ("answer", "claude-opus-5-6-20261101", .01, 10))
        self.assertEqual(self.cmd[self.cmd.index("--tools") + 1], "")
        self.assertEqual(self.cmd[self.cmd.index("--effort") + 1], "high")
        self.assertEqual(self.sent, "packet")

    def test_antigravity_result(self):
        text, row = self.call("gemini", lines(dict(event="start"), dict(event="result", result=dict(status="SUCCESS", response="yes", usage=dict(totalTokenCount=9)))))
        self.assertEqual((text, row["tokens"]), ("yes", 9))
        self.assertEqual(json.loads(self.sent)["message"]["content"], "packet")

    def test_another_model_is_refused(self):
        with self.assertRaises(util.ModelMismatch):
            self.call("codex", codex(model="gpt-5-mini"))
        self.assertTrue(providers.same_model("gemini-4-neon-high", "gemini-4-neon"))

    def test_access_problems_are_told_from_failures(self):
        denied = lines(dict(type="turn.failed", error=dict(message='{"detail":"The model is not supported"}')))
        for entry, stdout, stderr in (("codex", denied, ""), ("claude", json.dumps(dict(is_error=True, result="usage limit reached")), ""),
                                      ("claude", "", "Please log in"), ("gemini", "", "authentication failed")):
            with self.subTest(entry=entry, text=stdout or stderr), self.assertRaises(util.Blocked):
                self.call(entry, stdout, 1, stderr)
        with self.assertRaises(RuntimeError) as broken:
            self.call("claude", "not JSON", 1, "segmentation fault")
        self.assertNotIsInstance(broken.exception, util.Blocked)

    def test_warnings_do_not_hide_the_reason(self):
        with self.assertRaises(util.Blocked) as denied:
            self.call("codex", "", 1, "Warning: an option is deprecated.\nError: Not logged in. Run `codex login`.")
        self.assertEqual(str(denied.exception), "Codex: Not logged in. Run `codex login`.")

    def test_web_search_needs_evidence(self):
        with self.assertRaisesRegex(RuntimeError, "not confirmed"):
            self.call("codex", codex(), web=True)
        found = lines(dict(type="item.completed", item=dict(type="web_search"))) + "\n" + codex()
        self.assertEqual(self.call("codex", found, web=True)[1]["web_searches"], 1)
        with self.assertRaises(ValueError):
            self.call("claude", "{}", web=True)

    def test_secrets_never_reach_the_error(self):
        with self.assertRaises(RuntimeError) as failed:
            self.call("codex", "", 1, "crash sk-" + "a" * 24)
        self.assertNotIn("sk-a", str(failed.exception))


class Lookup(unittest.TestCase):
    def test_missing_program_is_named(self):
        with patch.dict(os.environ, {"PATH": "/nonexistent"}, clear=True), patch.object(providers, "CODEX_APP", Path("/nonexistent")):
            self.assertEqual({k: v["ok"] for k, v in providers.status().items()}, dict(codex=False, claude=False, antigravity=False))
            with self.assertRaisesRegex(util.Blocked, "Claude Code is not installed"):
                providers.executable("claude")
            with patch.dict(os.environ, FACTORY_CLAUDE="/nonexistent/claude"), self.assertRaises(util.Blocked):
                providers.executable("claude")

    def test_first_project_uses_only_installed_agents(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(catalog, "cli_present", lambda a: a == "claude"):
            row = Studio(Path(temp) / "data").request({})["profiles"][0]
        self.assertEqual(set(row["team"].values()) - {row["team"].get("label")}, {"claude"})


class NativeWork(unittest.TestCase):
    def test_changes_are_found_by_hash_and_the_original_is_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            folder = root / "copy"
            folder.mkdir()
            (folder / "calc.py").write_text("before\n", encoding="utf-8")
            with demo.stand_in(root, delay="0"):
                text, row, meta = providers.work(folder, root / "audit", 0, "Fix it", entry=ENTRY["codex"])
            self.assertEqual(list(meta["sha256"]), ["calc.py"])
            self.assertEqual((root / "audit" / "before-0" / "calc.py").read_text(encoding="utf-8"), "before\n")
            self.assertTrue(row["ok"] and text)
            self.assertEqual(places.snapshot(folder)["calc.py"]["sha256"], meta["sha256"]["calc.py"][1])


if __name__ == "__main__":
    unittest.main()
