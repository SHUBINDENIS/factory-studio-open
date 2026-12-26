"""Adapters for the locally installed agent CLIs.

Studio never asks for API keys: every CLI uses the sign-in the user already has. Text calls run
in an empty temporary folder without tools. File work by Codex runs in an isolated project copy
inside the CLI's own write sandbox with the network disabled.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import places, procs, usage
from .util import Blocked, ModelMismatch, ProviderTimeout, atomic_write_json, is_limit_message, redact_secrets
from .i18n import tr

CODEX_APP = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex")
STAGE_TIMEOUT = 3600


def executable(adapter):
    """Path of the CLI: FACTORY_CODEX, FACTORY_CLAUDE or FACTORY_ANTIGRAVITY, then PATH."""
    chosen = os.environ.get("FACTORY_" + adapter.upper())
    if chosen:
        if not os.access(chosen, os.X_OK):
            raise Blocked(tr("The program from FACTORY_{0} was not found", adapter.upper()))
        return chosen
    found = shutil.which({"antigravity": "agy"}.get(adapter, adapter))
    if not found and adapter == "codex" and sys.platform == "darwin" and os.access(CODEX_APP, os.X_OK):
        found = str(CODEX_APP)
    if not found:
        raise Blocked({"codex": tr("Codex CLI is not installed"), "claude": tr("Claude Code is not installed"), "antigravity": tr("Antigravity CLI is not installed")}[adapter])
    return found


def command(adapter, model, effort, web=False):
    program = executable(adapter)
    if adapter == "codex":
        return [program, "exec", "--model", model, "--effort", effort, "--web-search", "live" if web else "disabled", "--json", "--ephemeral",
                "--ignore-user-config", "--skip-git-repo-check", "--sandbox", "read-only", "--disable", "shell_tool", "--disable", "unified_exec", "-"]
    if adapter == "claude":
        return [program, "-p", "--model", model, "--effort", effort, "--restricted", "--safe-mode", "--strict-mcp-config", "--disable-slash-commands",
                "--permission-prompts", "none", "--no-session-persistence", "--tools", "", "--output-format", "json"]
    settings = json.dumps({"agentMode": "", "toolPermission": "strict", "allowNonWorkspaceAccess": False, "useG1Credits": False})
    return [program, "--sandbox", "--disable-slash-commands", "--settings", settings, "--input-format", "stream-json", "--output-format", "stream-json", "--model", model]


def refuse(label, detail):
    # Warnings about the program's own options would hide the reason.
    told = [line.strip().removeprefix("Error: ") for line in str(detail).splitlines() if not line.lower().lstrip().startswith("warning")]
    detail = redact_secrets(" ".join(" ".join(told).split()))[:300] or tr("the program gave no reason")
    if is_limit_message(detail) or usage.ACCESS.search(detail):
        raise Blocked(f"{label}: {detail}")
    raise RuntimeError(f"{label}: {detail}")


def read_codex(res, web):
    row, text = usage.codex_events(res.stdout)
    if res.returncode or not text:
        refuse("Codex", usage.codex_error(res.stdout) or res.stderr)
    if web:
        row["web_searches"] = sum(e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "web_search" for e in usage.events(res.stdout))
        if not row["web_searches"]:
            raise RuntimeError(tr("Web search is not confirmed: the log has no completed queries"))
    return text, row


def read_claude(res, web):
    try:
        report = json.loads(res.stdout)
        text = report.get("result")
    except (ValueError, AttributeError):
        refuse("Claude", res.stderr or res.stdout)
    if res.returncode or report.get("is_error") is not False or not isinstance(text, str) or not text.strip():
        refuse("Claude", text or res.stderr)
    row = usage.meter("claude", report)
    used = report.get("modelUsage")
    if not row["model"] and isinstance(used, dict) and len(used) == 1:
        row["model"] = usage.meter("claude", {"model": next(iter(used))})["model"]
    return text.strip(), row


def read_antigravity(res, web):
    results = [e["result"] for e in usage.events(res.stdout) if e.get("event") == "result" and isinstance(e.get("result"), dict)]
    if len(results) != 1:
        refuse("Antigravity", res.stderr)
    report, text = results[0], str(results[0].get("response") or "").strip()
    if report.get("status") != "SUCCESS" or not text:
        refuse("Antigravity", report.get("error") or res.stderr)
    return text, usage.meter("antigravity", report)


READERS = {"codex": read_codex, "claude": read_claude, "antigravity": read_antigravity}


def same_model(requested, reported):
    """A provider may add a date or drop the effort suffix, but not answer with another model."""
    if not requested or not reported:
        return True
    a, b = requested.lower(), reported.lower()
    return a == b or a.startswith(b + "-") or b.startswith(a + "-")


def invoke(entry, packet, *, effort="medium", timeout=300, web=False):
    """One text call without tools. Returns (text, usage) with the requested and reported model apart."""
    adapter, started = entry["adapter"], time.monotonic()
    if web and adapter != "codex":
        raise ValueError(tr("Web search works only through Codex"))
    body = json.dumps({"event": "user", "message": {"content": packet}}, ensure_ascii=False) + "\n" if adapter == "antigravity" else packet
    with tempfile.TemporaryDirectory(prefix="factory-call-") as work:
        try:
            res = procs.run(command(adapter, entry["model"], effort, web), cwd=work, input=body, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ProviderTimeout(tr("{0}: no answer in time", entry['label'])) from exc
    text, row = READERS[adapter](res, web)
    row.update(seconds=round(time.monotonic() - started, 2), model_requested=entry["model"], ok=True)
    if not same_model(entry["model"], row["model"]):
        raise ModelMismatch(tr("{0} was requested, {1} answered. Replacing the model is not allowed", entry['model'], row['model']))
    return text, row


CHECK = re.compile(r"\b(pytest|unittest|ruff|mypy|npm\s+test|node\s+--test)\b", re.I)


def work(folder, audit, round_no, packet, *, entry, effort="medium", timeout=None):
    """Codex edits an isolated copy itself. The state before the call is kept for the diff and undo."""
    timeout, started = min(timeout or STAGE_TIMEOUT, STAGE_TIMEOUT), time.monotonic()
    audit.mkdir(mode=0o700, parents=True, exist_ok=True)
    before = places.snapshot(folder, keep=True)
    backup = next(n for n in (f"before-{round_no}" + (f"-{i}" if i else "") for i in range(60)) if not (audit / n).exists())
    for name, row in before.items():
        target = audit / backup / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.write_bytes(row["data"])
    (audit / backup).mkdir(exist_ok=True)
    prompt = (tr("The working folder is already selected. Study the files that relate to the task. Make the needed changes only in this folder, do not delete existing files, do not use the internet, other folders, package installation or external actions. Run the local tests. Finish with two short sentences: what was done and what was not checked.\n") + packet)
    cmd = [executable("codex"), "exec", "--model", entry["model"], "--effort", effort, "--web-search", "disabled", "--json", "--skip-git-repo-check", "--ephemeral",
           "--ignore-user-config", "--ignore-rules", "--sandbox", "workspace-write", "-c", 'approval_policy="never"',
           "-c", "project_doc_max_bytes=0", "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true", "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
           "-c", "sandbox_workspace_write.network_access=false", "-C", str(folder), "-"]
    out, code, late, stopped = "", -1, False, False
    try:
        res = procs.run(cmd, input=prompt, cwd=folder, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        out, code = res.stdout, res.returncode
    except subprocess.TimeoutExpired as exc:
        late, out = True, exc.stdout or ""
    except procs.Cancelled as exc:
        stopped, out = True, exc.stdout
    row, final = usage.codex_events(out)
    after = places.snapshot(folder)
    shas = {n: [(m.get(n) or {}).get("sha256") for m in (before, after)] for n in sorted(before.keys() | after.keys())}
    shas = {n: pair for n, pair in shas.items() if pair[0] != pair[1]}
    ran = [dict(tool=CHECK.search(str(e["item"].get("command")))[1].lower(), exit_code=e["item"]["exit_code"]) for e in usage.events(out)
           if e.get("type") == "item.completed" and isinstance(e.get("item"), dict) and type(e["item"].get("exit_code")) is int and CHECK.search(str(e["item"].get("command")))]
    meta = dict(backup=backup, returncode=code, timed_out=late, cancelled=stopped, checks=ran[-20:], sha256=shas, error=usage.codex_error(out) if code else "")
    atomic_write_json(audit / f"{backup}.json", meta)
    row.update(seconds=round(time.monotonic() - started, 2), model_requested=entry["model"], ok=code == 0)
    return final, row, meta


def status():
    """Which CLIs are installed. Neither the network nor the models are contacted."""
    rows = {}
    for adapter in READERS:
        try:
            rows[adapter] = dict(ok=True, detail=Path(executable(adapter)).name)
        except Blocked as exc:
            rows[adapter] = dict(ok=False, detail=str(exc))
    return rows
