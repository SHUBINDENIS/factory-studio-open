"""Project folders: where Studio may read and, after acceptance, write.

A folder is added by the user, once. Work always happens in a copy made from snapshot(), so the
rules here decide both what models can see and what a run can ever touch.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from . import util
from .i18n import tr

FILE = "folders.json"
MAX_FILES = 4000
MAX_ITEM = 1_000_000
MAX_TOTAL = 60_000_000
SKIP = {"node_modules", "__pycache__", "venv", "env", "dist", "build", "target", "coverage", "site-packages", "vendor", "Pods", "DerivedData"}
TEXT = {".py", ".md", ".txt", ".json", ".jsonl", ".csv", ".toml", ".yaml", ".yml", ".js", ".ts", ".html", ".css", ".sql", ".jsx", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".scss", ".less", ".rst", ".ini", ".cfg", ".sh", ".rb", ".go", ".rs",
                              ".java", ".kt", ".swift", ".c", ".h", ".cpp", ".hpp", ".cs", ".php", ".r", ".ipynb", ".xml", ".graphql", ".proto", ".tf", ".dockerfile"}
SECRET_NAME = re.compile(r"(?i)(?:^|[_.-])(?:secrets?|tokens?|credentials?|passwords?|passwd|keychain|id_rsa|id_ed25519)(?:$|[_.-])|\.(?:pem|key|p12|pfx|jks|keystore)$")
TEST_NAME = re.compile(r"(?:^|/)(?:tests?|__tests__|spec)/|(?:^|/)test_[^/]*\.py$|_test\.(?:py|go)$|\.(?:test|spec)\.[cm]?[jt]sx?$|(?:^|/)conftest\.py$")


def secret_name(path):
    return any(SECRET_NAME.search(part) for part in path.split("/"))


def check(path):
    """A project folder, not a whole disk or the home folder."""
    path = Path(path).expanduser()
    if not path.is_absolute():
        raise ValueError(tr("A full path to the folder is required"))
    path = Path(os.path.normpath(path))
    if path.is_symlink() or not path.is_dir():
        raise ValueError(tr("The folder was not found"))
    path, home = path.resolve(), Path.home().resolve()
    roots = [home, Path(__file__).resolve().parent]
    if any(root == path or path in root.parents for root in roots):
        raise ValueError(tr("This area is too large. Choose the folder of one project inside it"))
    inner = path.relative_to(home).parts if home in path.parents else path.parts[1:]
    if any(p.startswith(".") for p in inner) or (home in path.parents and inner[0] == "Library") or path.parts[1] in ("System", "Library", "bin", "sbin", "usr", "etc", "dev", "proc", "sys", "boot"):
        raise ValueError(tr("System folders cannot be used as a project"))
    return path


def names(root):
    """Relative file names. A Git project defines its own list through .gitignore."""
    if (root / ".git").exists():
        try:
            # A repository may configure commands for Git to run; none of them are used here.
            res = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"],
                                 capture_output=True, timeout=20)
            if res.returncode == 0:
                return sorted({n for n in res.stdout.decode("utf-8", "surrogateescape").split("\0") if n})
        except (OSError, subprocess.SubprocessError):
            pass
    found = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP and not (Path(current) / d).is_symlink())
        base = Path(current).relative_to(root)
        found += [(base / f).as_posix() for f in files]
        if len(found) > MAX_FILES * 3:
            break
    return sorted(found)


def snapshot(root, keep=False, skipped=None):
    """Regular project files. Links, hidden, secret and oversized files stay out and are counted."""
    items, total, left = {}, 0, skipped if skipped is not None else []
    for name in names(root):
        parts = name.split("/")
        if any(p.startswith(".") or p in SKIP for p in parts):
            continue
        path = root / name
        if secret_name(name) or any((root / Path(*parts[:i])).is_symlink() for i in range(1, len(parts) + 1)):
            left.append(name)
            continue
        try:
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
                st = os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_ITEM:
                    left.append(name)
                    continue
                data = f.read(MAX_ITEM + 1)
        except (OSError, UnicodeError):
            left.append(name)
            continue
        total += len(data)
        if len(items) >= MAX_FILES or total > MAX_TOTAL:
            raise ValueError(tr("The folder has more than {0} files or {1} MB. Choose a nested project folder", MAX_FILES, MAX_TOTAL // 1_000_000))
        items[name] = dict(sha256=hashlib.sha256(data).hexdigest(), size=len(data), **({"data": data} if keep else {}))
    return items


def is_text(name):
    return os.path.splitext(name)[1].lower() in TEXT or os.path.basename(name) in ("Makefile", "Dockerfile")


def detect(root, files):
    """Which checks this project already has, judged by its files."""
    kinds, body = [], lambda n: files[n]["data"].decode("utf-8", "replace")  # noqa: E731
    python = [n for n in files if n.endswith(".py")]
    tests = [n for n in python if TEST_NAME.search(n)]
    if python:
        kinds.append("syntax")
    if tests:
        wants = any(re.search(r"^\s*(?:import|from) pytest|@pytest", body(n), re.M) for n in tests) or any(
            n in files and "pytest" in body(n) for n in ("pytest.ini", "pyproject.toml", "setup.cfg", "requirements.txt", "requirements-dev.txt"))
        plain = any("unittest" in body(n) for n in tests)
        kinds.append("pytest" if wants or not plain else "unittest")
    try:
        script = (json.loads(body("package.json")).get("scripts") or {}).get("test", "") if "package.json" in files else ""
    except (ValueError, AttributeError):
        script = ""
    if script and "no test specified" not in script:
        kinds.append("npm")
    elif any(re.search(r"\.test\.[cm]?js$|(?:^|/)test[^/]*\.[cm]?js$", n) for n in files):
        kinds.append("node")
    return kinds


def scan(root):
    skipped = []
    files = snapshot(root, keep=True, skipped=skipped)
    text = [n for n in files if is_text(n)]
    return dict(files=len(files), text=len(text), tests=len([n for n in text if TEST_NAME.search(n)]), checks=detect(root, files),
                git=(root / ".git").exists(), size=sum(f["size"] for f in files.values()), skipped=skipped[:20], skipped_count=len(skipped),
                sample=sorted(text, key=lambda n: (n.count("/"), n))[:12])


def load(read):
    data = read(FILE, {})
    if not isinstance(data, dict):
        raise ValueError(tr("The list of folders is damaged"))
    return data


def add(items, path):
    key = "path:" + util.sha256_text(str(path))[:16]
    taken = {v["name"] for k, v in items.items() if k != key}
    name = path.name if path.name not in taken else f"{path.name} ({path.parent.name})"
    return key, dict(items, **{key: dict(name=name, path=str(path))})


def pick():
    """The native macOS dialog. Returns None when the user cancels it."""
    if os.sys.platform != "darwin":
        raise ValueError(tr("The folder dialog is available on a Mac. Paste the path instead"))
    script = tr('tell current application to activate\nPOSIX path of (choose folder with prompt "Project folder for Factory Studio")')
    try:
        res = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        raise ValueError(tr("The folder dialog could not be opened. Paste the path instead")) from None
    if res.returncode:
        if "-128" in res.stderr:
            return None
        raise ValueError(tr("The folder dialog could not be opened. Paste the path instead"))
    return res.stdout.strip()
