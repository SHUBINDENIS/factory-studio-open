"""Cancellable provider processes.

subprocess.run cannot be interrupted from another thread, so a stopped run used to keep
spending quota and writing files until the CLI finished. A worker binds a Control to its
thread; every run() below then starts the CLI in its own session, watches the control and
stops the whole process tree. Without a bound control run() is plain subprocess.run.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
import signal
import subprocess
import threading
import time

from .i18n import tr

POLL = 0.2
GRACE = 3.0
_local = threading.local()


class Cancelled(RuntimeError):
    """The user stopped the run. Whatever the CLI printed before that is kept."""

    def __init__(self, stdout=""):
        super().__init__(tr("The call was stopped"))
        self.stdout = stdout


class Control:
    """Stop signal and time allowance of one run, shared by the HTTP and worker threads."""

    def __init__(self, on_start=None, on_end=None):
        self.stop = threading.Event()
        self.deadline = None
        self.on_start = on_start
        self.on_end = on_end

    def allow(self, seconds):
        """Limit the following calls by what is left of the run budget."""
        self.deadline = None if seconds is None else time.monotonic() + max(0.0, seconds)

    def left(self):
        return None if self.deadline is None else max(0.0, self.deadline - time.monotonic())


@contextmanager
def bound(control):
    previous = getattr(_local, "control", None)
    _local.control = control
    try:
        yield control
    finally:
        _local.control = previous


def current():
    return getattr(_local, "control", None)


def table():
    """Every live process as {pid: (ppid, pgid, start time)}. Empty when ps is unavailable."""
    if os.name == "nt":
        return {}
    try:
        out = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,pgid=,stat=,lstart="], capture_output=True,
                             text=True, timeout=5, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    rows = {}
    for line in out.splitlines():
        part = line.split(None, 4)
        # A zombie has already exited and only waits for its parent.
        if len(part) == 5 and all(p.isdigit() for p in part[:3]) and not part[3].startswith("Z"):
            rows[int(part[0])] = (int(part[1]), int(part[2]), part[4].strip())
    return rows


def descendants(pid, rows):
    found, queue = {pid}, [pid]
    while queue:
        parent = queue.pop()
        for child, (ppid, _, _) in rows.items():
            if ppid == parent and child not in found:
                found.add(child)
                queue.append(child)
    return found


def identity(pid):
    """What is needed to recognise the same process after a Studio restart."""
    row = table().get(pid)
    return {"pid": pid, "pgid": row[1], "started": row[2]} if row else {"pid": pid, "pgid": pid, "started": None}


def leftovers(record):
    """PIDs of a recorded process group that are still running, or None if that cannot be known."""
    if not isinstance(record, dict) or type(record.get("pid")) is not int:
        return None
    rows = table()
    if not rows:
        return None
    leader = rows.get(record["pid"])
    if leader and record.get("started") and leader[2] != record["started"]:
        return []  # The number was reused: the old group no longer exists.
    group = record.get("pgid") or record["pid"]
    return sorted(pid for pid, (_, pgid, _) in rows.items() if pgid == group)


def folder_users(folder):
    """PIDs with an open file or working directory in the folder; None when lsof is unavailable."""
    try:
        res = subprocess.run(["/usr/sbin/lsof", "-t", "+D", str(folder)], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode not in (0, 1):
        return None
    return sorted({int(x) for x in res.stdout.split() if x.isdigit()} - {os.getpid()})


def _signal(pids, sig):
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def kill_tree(pid, grace=GRACE):
    """Stop a process, its group and all descendants, including those that opened a new session."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    rows = table()
    targets = descendants(pid, rows)
    if rows.get(pid, (0, 0, ""))[1] == pid:
        targets |= {p for p, (_, pgid, _) in rows.items() if pgid == pid}
    targets -= {os.getpid(), 0, 1}
    known = {p: rows[p][2] for p in targets if p in rows}
    _signal(targets, signal.SIGTERM)
    until = time.monotonic() + grace
    while time.monotonic() < until:
        now = table()
        if not any(now.get(p, (0, 0, ""))[2] == started for p, started in known.items()):
            return
        time.sleep(0.1)
    now = table()
    _signal([p for p, started in known.items() if now.get(p, (0, 0, ""))[2] == started] or
            ([] if known else targets), signal.SIGKILL)


def _collect(proc):
    try:
        out, _ = proc.communicate(timeout=GRACE)
        return out
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return None


def run(cmd, *, input=None, timeout=None, capture_output=True, **options):  # noqa: A002 - mirrors subprocess
    control = current()
    if control is None:
        return subprocess.run(cmd, input=input, timeout=timeout, capture_output=capture_output, **options)
    if control.stop.is_set():
        raise Cancelled()
    left = control.left()
    if left is not None:
        timeout = left if timeout is None else min(timeout, left)
    if os.name != "nt":
        options["start_new_session"] = True
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)
    until = None if timeout is None else time.monotonic() + timeout
    try:
        if control.on_start:
            control.on_start(identity(proc.pid))
        first = True
        while True:
            try:
                out, err = proc.communicate(input if first else None, timeout=POLL)
                break
            except subprocess.TimeoutExpired:
                first = False
            if control.stop.is_set():
                kill_tree(proc.pid)
                raise Cancelled(_collect(proc) or "")
            if until is not None and time.monotonic() >= until:
                kill_tree(proc.pid)
                raise subprocess.TimeoutExpired(cmd, timeout, output=_collect(proc))
    except BaseException:
        if proc.poll() is None:
            kill_tree(proc.pid)
            _collect(proc)
        raise
    finally:
        if control.on_end:
            control.on_end()
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)

