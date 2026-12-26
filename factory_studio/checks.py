"""Checks that Studio itself runs, so a verdict never rests on a model saying "tests pass".

Commands come from a fixed list. They run on a temporary copy of the agreed folder inside the
macOS sandbox: no network, no Keychain, no reading of the home folder, no writing outside the copy. Where that
isolation is missing the check is reported as not executed instead of running unprotected.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import places, procs, util
from .i18n import tr

SANDBOX = "/usr/bin/sandbox-exec"
ESCAPES = ("/usr/bin/security", "/bin/launchctl", "/usr/bin/open", "/usr/bin/osascript", "/usr/bin/sudo", "/usr/bin/at", "/usr/bin/crontab")
TIMEOUT = 120
TAIL = 1600
KINDS = {
    "syntax": "Python syntax, without running the code",
    "unittest": "Python tests, unittest",
    "pytest": "Python tests, pytest",
    "node": "Node tests",
    "npm": "Project tests, npm test",
}
LABELS = {"passed": "passed", "failed": "failed", "timeout": "timed out", "no_tests": "no tests found",
          "unavailable": "not run"}


def quote(path):
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def policy(work, readable):
    """Seatbelt rules. Interpreters and project libraries may live in the home folder and stay readable."""
    return "\n".join([
        "(version 1)", "(allow default)", "(deny network*)",
        '(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/tmp") (subpath "/private/var/folders"))',
        "(allow file-read* " + " ".join(f"(subpath {quote(p)})" for p in sorted({Path(work), *readable})) + ")",
        "(allow file-read-metadata)",
        "(deny file-write*)",
        f'(allow file-write* (subpath {quote(work)}) (literal "/dev/null") (literal "/dev/tty"))',
        # System services would lead around the file rules: Keychain, launchd, Finder, other apps.
        "(deny mach-lookup)", "(deny appleevent-send)",
        "(deny process-exec " + " ".join(f"(literal {quote(p)})" for p in ESCAPES) + ")",
    ])


def result(kind, status, code=None, seconds=0.0, detail="", counts=None):
    return dict(tool=kind, label=KINDS[kind], status=status, exit_code=code, seconds=round(seconds, 2),
                detail=detail, source="studio", counts=counts)


def counts(kind, text):
    """[passed, total] as reported by the test runner itself, or None."""
    number = lambda pattern: sum(int(x) for x in re.findall(pattern, text))  # noqa: E731
    if kind == "unittest":
        total = number(r"(?m)^Ran (\d+) tests?")
        return [max(0, total - number(r"(?:failures|errors|unexpected successes)=(\d+)")), total] if total else None
    if kind == "pytest":
        good, bad = number(r"(\d+) passed"), number(r"(\d+) (?:failed|errors?)\b")
    else:
        good, bad = number(r"(?m)^\S* ?pass (\d+)") or number(r"(\d+) pass(?:ed|ing)"), number(r"(?m)^\S* ?fail (\d+)") or number(r"(\d+) fail(?:ed|ing)")
    return [good, good + bad] if good + bad else None


def syntax(files):
    names = [n for n in files if n.endswith(".py")]
    if not names:
        return result("syntax", "no_tests", detail=tr("No Python files"))
    broken = []
    for name in names:
        try:
            compile(files[name]["data"], name, "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as exc:
            broken.append(tr("{0}: {1}, line {2}", name, exc.__class__.__name__, getattr(exc, 'lineno', '?')))
    return result("syntax", "failed" if broken else "passed", int(bool(broken)),
                  detail="\n".join(broken) or tr("Files checked: {0}", len(names)))


def command(kind, files, origin):
    """Command and extra readable folders. The project's own libraries are used when it has them."""
    if kind in ("unittest", "pytest"):
        # Studio itself may be installed in a virtual environment: both the environment and its base Python are needed.
        python, readable = Path(sys.executable), {Path(sys.executable).resolve().parents[1], Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve()}
        for name in (".venv", "venv") if origin else ():
            own = origin / name / "bin" / "python"
            if own.exists():
                python = own
                readable |= {origin / name, own.resolve().parents[1]}
                break
        return [str(python), "-B", "-m", *(["unittest", "discover", "-v"] if kind == "unittest" else ["pytest", "-q", "-p", "no:cacheprovider"])], readable
    node = shutil.which("node")
    if not node:
        return None, set()
    node = Path(node).resolve()
    readable = {node.parents[1], *([origin / "node_modules"] if origin and (origin / "node_modules").is_dir() else [])}
    if kind == "npm":
        npm = node.with_name("npm")
        return ([str(node), str(npm.resolve()), "test", "--silent"] if npm.exists() else None), readable
    return [str(node), "--test", *sorted(n for n in files if re.search(r"(?:^|/)(?:test[^/]*|[^/]*[.-]test)\.[cm]?js$", n))], readable


def missing_library(text, files):
    """A test run that lacks a third-party library proves nothing about the change."""
    tops = {n.split("/")[0].removesuffix(".py") for n in files} | {Path(n).stem for n in files}
    for name in re.findall(r"No module named '([\w]+)", text) + re.findall(r"Cannot find (?:module|package) '((?:@[\w.-]+/)?[\w-][\w.-]*)", text):
        if name not in tops:
            return name
    return None


def sandbox_ready():
    """A nested or missing sandbox must be noticed before any proposed code starts."""
    if sys.platform != "darwin" or not os.access(SANDBOX, os.X_OK):
        return False
    try:
        return subprocess.run([SANDBOX, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                              capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def public_paths(text):
    # Known roots first: their names may contain spaces, which the generic pattern cannot follow.
    for root in (Path(__file__).resolve().parent, Path.home()):
        text = text.replace(str(root), tr("[local path]"))
    text = re.sub(r"(?:/private)?/(?:Users|home|var/folders)/[^\s\"'`,:)|]+", tr("[local path]"), text)
    return re.sub(r"/Library/Frameworks/[^\s\"',:)]+/", "", text)


def public(text, work):
    """Output becomes evidence for other models: no secrets, no local paths."""
    text = util.redact_secrets(text)
    for path in {str(work), str(Path(work).resolve())}:
        text = text.replace(path, ".")
    text = public_paths(text).strip()
    return text if len(text) <= TAIL else "…\n" + text[-TAIL:]


def run_one(kind, files, timeout, origin=None):
    if kind == "syntax":
        return syntax(files)
    if not sandbox_ready():
        return result(kind, "unavailable", detail=tr("The macOS sandbox is not available. Code is never run without isolation"))
    cmd, readable = command(kind, files, origin)
    if not cmd:
        return result(kind, "unavailable", detail=tr("Node is not installed"))
    if kind == "node" and len(cmd) == 2:
        return result(kind, "no_tests", 0, detail=tr("No test files"))
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="factory-check-", ignore_cleanup_errors=True) as temp:
        work = Path(temp).resolve() / "copy"
        work.mkdir()
        for name, row in files.items():
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(row["data"])
        if origin and (origin / "node_modules").is_dir() and not (work / "node_modules").exists():
            (work / "node_modules").symlink_to(origin / "node_modules")
        env = {"PATH": f"{Path(cmd[0]).parent}:/usr/bin:/bin", "HOME": str(work), "TMPDIR": str(work), "LANG": "en_US.UTF-8", "CI": "1",
               "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "NO_COLOR": "1"}
        box = [SANDBOX, "-p", policy(work, readable)]
        try:
            if kind in ("unittest", "pytest"):
                # An interpreter that cannot start says nothing about the code. No project code runs here.
                probe = procs.run([*box, cmd[0], "-I", "-c", "pass"], cwd=work, env=env, text=True, encoding="utf-8", errors="replace", timeout=min(timeout, 60))
                if probe.returncode:
                    return result(kind, "unavailable", probe.returncode, time.monotonic() - start,
                                  tr("Python does not start in the sandbox, the tests were not run.\n{0}", public(probe.stderr, work)))
            res = procs.run([*box, *cmd], cwd=work, env=env, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return result(kind, "timeout", None, time.monotonic() - start, tr("The check did not finish in {0} s", timeout))
        raw = res.stdout + "\n" + res.stderr
        text, seconds = public(raw, work), time.monotonic() - start
    if re.search(r"No module named pytest\b", raw):
        return result(kind, "unavailable", None, seconds, tr("pytest is not installed"))
    # Python 3.12+ and pytest use code 5 for "no tests"; older unittest says so only in the text.
    if res.returncode == 5 or (kind == "unittest" and re.search(r"^Ran 0 tests", raw, re.M)):
        return result(kind, "no_tests", res.returncode, seconds, text)
    library = missing_library(raw, files) if res.returncode else None
    if library:
        return result(kind, "unavailable", res.returncode, seconds, tr("The library {0} is missing. Install the project's dependencies: Studio uses its .venv and node_modules.\n{1}", library, text))
    return result(kind, "passed" if res.returncode == 0 else "failed", res.returncode, seconds, text, counts(kind, raw))


def run_files(files, kinds, timeout=TIMEOUT, origin=None):
    return [run_one(k, files, timeout, origin) for k in kinds]


def run(folder, kinds, timeout=TIMEOUT, origin=None):
    return run_files(places.snapshot(folder, keep=True), kinds, timeout, origin)


def verdict(rows):
    """failed, passed or none. "none" means there is no evidence, which is never shown as success."""
    if any(r["status"] in ("failed", "timeout") for r in rows):
        return "failed"
    executed = [r for r in rows if r["status"] == "passed" and r["tool"] != "syntax"]
    return "passed" if executed else "none"
