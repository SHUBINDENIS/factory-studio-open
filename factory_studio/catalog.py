"""Editable catalog of model executors.

The catalog says what is *configured*. Whether a model really answered is taken only from the
history of completed calls, so nothing is presented as available before it has replied.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo

from . import providers, usage, util
from .i18n import tr

ADAPTERS = {
    "codex": {"label": "Codex CLI", "pattern": r"(?:gpt-|o[1-9]|codex)[a-zA-Z0-9._-]{0,60}"},
    "claude": {"label": "Claude Code", "pattern": r"claude-[a-zA-Z0-9._-]{1,60}"},
    "antigravity": {"label": "Antigravity CLI", "pattern": r"gemini-[a-zA-Z0-9._-]{1,60}"},
}
# edits: "native" works in the project copy itself, "proposal" returns new text that Studio applies,
# "planned" can answer and review but has no confirmed way to change files yet.
BUILTIN = {
    "codex": dict(label="Codex", adapter="codex", model="gpt-6.3-astra", edits="native"),
    "claude": dict(label="Claude", adapter="claude", model="claude-opus-5-6", edits="proposal"),
    "gemini": dict(label="Gemini", adapter="antigravity", model="gemini-4-neon-high", edits="planned"),
}
EDITS = {"codex": "native", "claude": "proposal", "antigravity": "planned"}
FILE = "catalog.json"


def load(read):
    """Merge saved settings over the built-in entries. `read(name, default)` is Studio's reader."""
    saved = read(FILE, {})
    items = {k: dict(deepcopy(v), id=k, enabled=True, custom=False) for k, v in BUILTIN.items()}
    if not isinstance(saved, dict):
        raise ValueError(tr("The model catalog is damaged"))
    for key, row in saved.items():
        if key in items:
            items[key].update({k: row[k] for k in ("enabled", "model", "label") if k in row})
        else:
            items[key] = dict(row, id=key, custom=True, edits=EDITS[row["adapter"]])
    return items


def check_entry(adapter, model, label):
    if adapter not in ADAPTERS or not isinstance(model, str) or not re.fullmatch(ADAPTERS[adapter]["pattern"], model):
        raise ValueError(tr("This model name does not fit the chosen program"))
    if not isinstance(label, str) or not 1 <= len(label.strip()) <= 40 or re.search(r"[\x00-\x1f<>]", label):
        raise ValueError(tr("Give the model a name of up to 40 characters"))


def update(read, body):
    """Return the new saved catalog after one validated change."""
    saved, items = dict(read(FILE, {})), load(read)
    key = body.get("model_id") or ""
    if body.get("remove") is True:
        if not items.get(key, {}).get("custom"):
            raise ValueError(tr("Only an added model can be removed"))
        saved.pop(key)
        return saved
    if key and key not in items:
        raise ValueError(tr("The model is not in the catalog"))
    current = items.get(key, {})
    adapter = current.get("adapter") or body.get("adapter")
    model, label = body.get("model", current.get("model")), body.get("label", current.get("label"))
    enabled = body.get("enabled", current.get("enabled", True))
    if type(enabled) is not bool:
        raise ValueError(tr("Check the model settings"))
    check_entry(adapter, model, label)
    if not key:
        key = "m-" + util.sha256_text(adapter + model)[:8]
        if any(i["adapter"] == adapter and i["model"] == model for i in items.values()):
            raise ValueError(tr("This model is already in the catalog"))
    row = dict(enabled=enabled, model=model, label=label.strip())
    if key not in BUILTIN:
        row["adapter"] = adapter
    saved[key] = row
    return saved


def cli_present(adapter):
    try:
        return bool(providers.executable(adapter))
    except (RuntimeError, OSError):
        return False


FRESH = timedelta(hours=1)
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def moment(text):
    try:
        value = datetime.fromisoformat(text)
        return value if value.tzinfo else value.astimezone()
    except (TypeError, ValueError):
        return None


def limit_until(text, at):
    """When the provider promised access again, or None. Its phrase is read relative to the failed call."""
    at = at or datetime.now().astimezone()
    zone = re.search(r"\(([A-Z][A-Za-z]+/[A-Za-z_]+)\)", text)
    try:
        at = at.astimezone(ZoneInfo(zone[1])) if zone else at
    except (KeyError, ValueError, OSError):
        return None
    span = re.search(r"(?i)\bin (?=\d)(?:(\d+) ?d(?:ays?)?,? ?)?(?:(\d+) ?h(?:ours?|rs?)?,? ?)?(?:(\d+) ?m(?:in(?:utes?)?)?)?", text)
    if span and any(span.groups()):
        days, hours, minutes = (int(x or 0) for x in span.groups())
        return at + timedelta(days=days, hours=hours, minutes=minutes)
    clock = re.search(r"(?i)\b(\d{1,2})(?::(\d{2}))? ?([ap])\.?m\b", text)
    if not clock or not 1 <= int(clock[1]) <= 12 or int(clock[2] or 0) > 59:
        return None
    hour, minute = int(clock[1]) % 12 + (12 if clock[3].lower() == "p" else 0), int(clock[2] or 0)
    day = re.search(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?", text)
    try:
        if day:
            value = at.replace(year=int(day[3] or at.year), month=MONTHS[day[1].lower()], day=int(day[2]), hour=hour, minute=minute, second=0, microsecond=0)
            return value if day[3] or value > at else value.replace(year=value.year + 1)
        value = at.replace(hour=hour, minute=minute, second=0, microsecond=0)
    except ValueError:
        return None
    return value if value > at else value + timedelta(days=1)


def answered(step):
    """True, False or None when the step says nothing about access to the model."""
    if not step.get("started") or step.get("status") in ("running", "waiting", "cancelled", "interrupted"):
        return None
    if step.get("status") in ("done", "waiting_edit") or step.get("failure") in ("format", "scope", "secret"):
        return True
    return False if step.get("status") == "error" else None


def evidence(jobs):
    """Last answer and last failed call per model, from saved steps only."""
    facts = {}
    for job in jobs:
        for step in job.get("steps") or []:
            row, at, good = facts.setdefault(step.get("model"), {}), step.get("ended") or step.get("started") or "", answered(step)
            if good and at > row.get("answered_at", ""):
                row.update(answered_at=at, reported=usage.confirmed_model(step.get("usage") or {}))
            elif good is False and at > row.get("failed_at", ""):
                text = step.get("error") or job.get("reason") or ""
                spent = "limit_until" in step or (step.get("failure") == "denied" and util.is_limit_message(text))
                until = step.get("limit_until") or (limit_until(text, moment(at)) if spent else None)
                row.update(failed_at=at, failure=text, kind="limit" if spent else "denied" if step.get("failure") == "denied" else "failed",
                           limit_until=until.isoformat(timespec="minutes") if isinstance(until, datetime) else until or None)
    return facts


def access(fact, now):
    """What is known about the model at this moment. An old answer is not presented as a live connection."""
    good, bad = moment(fact.get("answered_at")), moment(fact.get("failed_at"))
    if bad and (not good or bad > good):
        if fact["kind"] != "limit":
            return "failed"
        until = moment(fact.get("limit_until"))
        return "limit" if (until > now if until else now - bad < timedelta(days=1)) else "retry"
    return "unchecked" if not good else "answered" if now - good < FRESH else "stale"


def listing(items, jobs, now=None):
    now = now or datetime.now().astimezone()
    facts, present = evidence(jobs), {a: cli_present(a) for a in ADAPTERS}
    rows = []
    for item in items.values():
        fact = facts.get(item["id"], {})
        state = "off" if not item["enabled"] else "missing" if not present[item["adapter"]] else access(fact, now)
        rows.append(dict(item, state=state, connection=ADAPTERS[item["adapter"]]["label"], **fact))
    return rows
