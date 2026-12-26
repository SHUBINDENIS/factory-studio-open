"""GitHub export of a report: one agreed repository and branch, one confirmed push.

plan() makes no network calls and shows exactly what would leave the computer. push() accepts only
the ticket of that plan. Source files are never added to the export.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from . import profiles, runner, util
from .i18n import tr

TIMEOUT = 120


def remote_url(repo):
    return f"https://github.com/{repo}.git"


def plan(job, reports):
    target = (job.get("profile") or {}).get("github")
    if not target:
        raise ValueError(tr("GitHub is not allowed in this project"))
    if job["status"] != "done" or not job.get("report"):
        raise ValueError(tr("Only an accepted result with a local report can be published"))
    profiles.github(target)
    text = (reports / job["id"] / "report.md").read_text(encoding="utf-8")
    if util.sha256_text(text) != job["report"]["sha256"]:
        raise ValueError(tr("The report on disk changed after the task ended. Publishing was stopped"))
    warnings = runner.sensitive(text)
    if runner.SECRET.search(text):
        raise ValueError(tr("The report contains text that looks like an access key. Publishing was stopped"))
    path = f"factory-reports/{job['id']}.md"
    row = dict(repo=target["repo"], base=target["base"], branch=target["branch"], path=path, text=text, warnings=warnings,
               message="Factory Studio report: " + re.sub(r"\s+", " ", job["title"])[:60])
    row["ticket"] = util.sha256_text(json.dumps(row, ensure_ascii=True, sort_keys=True))
    return row


def git(args, cwd):
    keep = ("PATH", "HOME", "LANG", "SSH_AUTH_SOCK", "HTTPS_PROXY", "https_proxy")
    env = {**{k: os.environ[k] for k in keep if k in os.environ}, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "/usr/bin/false"}
    try:
        res = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env=env, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise ValueError(tr("GitHub did not answer in time. Check the branch on GitHub before trying again")) from None
    if res.returncode:
        raise ValueError("Git: " + util.redact_secrets((res.stderr or res.stdout).strip())[-300:])
    return res.stdout.strip()


def push(job, reports, ticket):
    """Commit the report to the agreed branch without force and verify the remote afterwards."""
    row = plan(job, reports)
    if ticket != row["ticket"]:
        raise ValueError(tr("The publishing plan changed. Check it again"))
    url = remote_url(row["repo"])
    for key in ("user.name", "user.email"):
        if subprocess.run(["git", "config", "--global", "--get", key], capture_output=True).returncode:
            raise ValueError(tr("Git has no commit author ({0}). Nothing was sent. Set it: git config --global {1} …", key, key))
    with tempfile.TemporaryDirectory(prefix="factory-publish-") as temp:
        listed = git(["ls-remote", "--heads", url, "refs/heads/" + row["branch"]], temp)
        start = row["branch"] if listed else row["base"]
        git(["clone", "--quiet", "--depth", "1", "--no-tags", "--single-branch", "--branch", start, url, "repo"], temp)
        clone = Path(temp) / "repo"
        if not listed:
            git(["checkout", "--quiet", "-b", row["branch"]], clone)
        target = clone / row["path"]
        if any(p.is_symlink() for p in (target, target.parent)):
            raise ValueError(tr("The report path in the repository is a link. Publishing was stopped"))
        target.parent.mkdir(exist_ok=True)
        target.write_text(row["text"], encoding="utf-8", newline="\n")
        git(["add", "--", row["path"]], clone)
        if git(["status", "--porcelain"], clone):
            git(["commit", "--quiet", "-m", row["message"]], clone)
        commit = git(["rev-parse", "HEAD"], clone)
        git(["push", "--quiet", "origin", f"HEAD:refs/heads/{row['branch']}"], clone)
        remote = git(["ls-remote", "--heads", url, "refs/heads/" + row["branch"]], temp).split()
    if not remote or remote[0] != commit:
        raise ValueError(tr("The push was not confirmed: the branch on GitHub points to another commit"))
    return dict(repo=row["repo"], branch=row["branch"], path=row["path"], commit=commit, at=util.now_iso(),
                url=f"https://github.com/{row['repo']}/blob/{commit}/{row['path']}")
