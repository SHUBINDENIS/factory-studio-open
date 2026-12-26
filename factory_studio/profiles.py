"""Project profile: the standing consent behind a one-click run.

A profile names the folder, the models, what may be passed to them, where the result may go and
the limits. Its digest is shown before the launch and stored with the run, so a run can never use
wider permissions than the ones the user saw.
"""
from __future__ import annotations

import json
import re
import uuid

from . import checks, edits, util
from .i18n import tr

FILE = "profiles.json"
ROLES = ("product", "review", "accept")
MODES = ("auto", "max", "manual")  # Auto and Max have the same permissions, Max only thinks longer.
SHARE = ("none", "text", "files")
TEAMS = {
    "codex-claude": dict(label="Codex → Claude → Codex", product="codex", review="claude", accept="codex"),
    "claude-codex": dict(label="Claude → Codex → Claude", product="claude", review="codex", accept="claude"),
    "claude": dict(label="Claude only", product="claude", review="claude", accept="claude"),
    "codex": dict(label="Codex only", product="codex", review="codex", accept="codex"),
}
LIMITS = dict(calls=(1, 30, 12), minutes=(1, 480, 120), stage_minutes=(1, 60, 60), rounds=(0, 2, 2))
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,60}){0,3}")
PROTECTED = {"main", "master", "develop", "production", "release", "gh-pages", "HEAD"}


def flag(body, key, default=False):
    value = body.get(key, default)
    if type(value) is not bool:
        raise ValueError(tr("Check the switches in the project settings"))
    return value


def limits(raw):
    raw = raw if isinstance(raw, dict) else {}
    result = {}
    for key, (low, high, default) in LIMITS.items():
        value = raw.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(tr("The limit is out of range: {0} must be from {1} to {2}", key, low, high))
        result[key] = value
    usd = raw.get("usd")
    if usd is not None and (type(usd) not in (int, float) or not 0 < usd <= 1000):
        raise ValueError(tr("Price limit: from 0 to 1000 USD, or empty"))
    result["usd"] = usd
    return result


def github(raw):
    if not raw:
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("repo"), str) or not REPO.fullmatch(raw["repo"]) or raw["repo"].endswith(".git"):
        raise ValueError(tr("Enter the GitHub repository as owner/name"))
    branch, base = raw.get("branch") or "", raw.get("base") or "main"
    for name in (branch, base):
        if not BRANCH.fullmatch(name) or ".." in name or name.endswith((".lock", ".")):
            raise ValueError(tr("Check the names of the GitHub branches"))
    if branch in PROTECTED or branch == base or branch.split("/")[0] in PROTECTED:
        raise ValueError(tr("Publishing needs a separate working branch, not the main one"))
    return dict(repo=raw["repo"], branch=branch, base=base)


def normalize(body, catalog, folders):
    """Validate a profile completely. Unknown or contradictory settings are refused, not repaired."""
    name = " ".join(str(body.get("name") or "").split())
    if not 1 <= len(name) <= 60:
        raise ValueError(tr("Give the project a name of up to 60 characters"))
    folder = body.get("folder") or ""
    if folder and folder not in folders:
        raise ValueError(tr("The project folder is not available. Add it again"))
    raw_team = body.get("team") or {}
    team = {role: raw_team.get(role) for role in ROLES}
    if any(not isinstance(m, str) or m not in catalog for m in team.values()):
        raise ValueError(tr("Choose a model to do the work, to review it and to decide"))
    mode, share = body.get("mode", "auto"), body.get("share", "none")
    if mode not in MODES or share not in SHARE:
        raise ValueError(tr("Check the mode and what may be sent"))
    substitutes = body.get("substitutes") or {}
    if not isinstance(substitutes, dict) or any(k not in catalog or v not in catalog or k == v for k, v in substitutes.items()):
        raise ValueError(tr("Check the allowed replacements of models"))
    files = body.get("files") or (["*"] if folder else [])
    if not isinstance(files, list) or len(files) > 40:
        raise ValueError(tr("List of files: up to 40 paths"))
    files = sorted({edits.scope_entry(f) for f in files})
    kinds = body.get("checks") or []
    if not isinstance(kinds, list) or any(k not in checks.KINDS for k in kinds):
        raise ValueError(tr("Unknown local check"))
    if not folder and (files or kinds):
        raise ValueError(tr("Files and checks need a project folder"))
    row = dict(name=name, folder=folder, team=team, mode=mode, share=share,
               substitutes=dict(sorted(substitutes.items())), files=files, new_files=flag(body, "new_files") and bool(folder),
               write=flag(body, "write") and bool(folder), checks=[k for k in checks.KINDS if k in kinds],
               web=flag(body, "web"), limits=limits(body.get("limits")),
               github=github(body.get("github")))
    ready(row, catalog)
    return row


def ready(profile, catalog):
    """Conditions that may change after saving are checked again at every launch."""
    team = profile["team"]
    for model in {*team.values(), *profile["substitutes"].values()}:
        entry = catalog.get(model)
        if not entry:
            raise ValueError(tr("A model of this project was removed from the catalog"))
        if not entry["enabled"]:
            raise ValueError(tr("{0} is turned off in the catalog. Turn it on or choose another model", entry['label']))
    product = catalog[team["product"]]
    if profile["folder"] and product["edits"] == "planned":
        raise ValueError(tr("{0} cannot change files yet: its connector is not confirmed", product['label']))
    if profile["web"] and (profile["folder"] or product["adapter"] != "codex"):
        raise ValueError(tr("Public web search works only through Codex and without a project folder"))


def digest(profile):
    """The name and the default mode are not permissions, everything else is."""
    fields = {k: v for k, v in profile.items() if k not in ("id", "name", "mode")}
    return util.sha256_text(json.dumps(fields, ensure_ascii=True, sort_keys=True))


def describe(profile, catalog, folders):
    """The permission text shown next to the launch button and stored with the run."""
    label = lambda m: catalog[m]["label"] if m in catalog else m  # noqa: E731
    team, lim = profile["team"], profile["limits"]
    folder = folders.get(profile["folder"], profile["folder"])
    files = tr("all supported files") if profile["files"] == ["*"] else ", ".join(profile["files"])
    share = {"none": tr("only the task, to the first model; other transfers are confirmed"),
             "text": tr("the task, the answers, file names and test results"),
             "files": tr("the task, the answers, test results and the contents of the agreed files")}[profile["share"]]
    rows = [(tr("Team"), " → ".join(label(team[r]) for r in ROLES))]
    if profile["folder"]:
        rows += [(tr("Folder"), f"{folder} · {files}" + (tr(" · new files allowed") if profile["new_files"] else "")),
                 (tr("Writing"), tr("automatic after acceptance, with a backup") if profile["write"] else tr("after a separate confirmation")),
                 (tr("Checks"), ", ".join(tr(checks.KINDS[k]) for k in profile["checks"]) or tr("none, only the models' opinion remains"))]
    rows.append((tr("Models receive"), share))
    if profile["web"]:
        rows.append((tr("Web"), tr("public search while working")))
    target = [tr("GitHub {repo} · {branch}, after a separate confirmation").format(**profile["github"])] if profile["github"] else []
    rows.append((tr("Result"), ", ".join([tr("a report on this computer"), *target])))
    rows.append((tr("Limits"), tr("{0} calls, {1} min, up to {2} min per stage, {3} rounds of fixes", lim['calls'], lim['minutes'], lim['stage_minutes'], lim['rounds'])
                 + (tr(", {0} USD at known prices", lim['usd']) if lim["usd"] else "")))
    if profile["substitutes"]:
        rows.append((tr("Replacements"), ", ".join(f"{label(a)} → {label(b)}" for a, b in profile["substitutes"].items())))
    return [list(r) for r in rows]


def load(read):
    data = read(FILE, {})
    if not isinstance(data, dict):
        raise ValueError(tr("The file with projects is damaged"))
    return data


def listing(items, catalog, folders):
    result = []
    for key, profile in sorted(items.items(), key=lambda kv: kv[1]["name"].lower()):
        problem = ""
        try:
            if profile["folder"] and profile["folder"] not in folders:
                raise ValueError(tr("The project folder is not available now"))
            ready(profile, catalog)
        except ValueError as exc:
            problem = str(exc)
        result.append(dict(profile, id=key, digest=digest(profile), consent=describe(profile, catalog, folders), problem=problem))
    return result


def save(items, body, catalog, folders):
    key = body.get("id") or uuid.uuid4().hex[:12]
    if body.get("id") and key not in items:
        raise ValueError(tr("The project was not found"))
    row = normalize(body, catalog, folders)
    if any(v["name"].lower() == row["name"].lower() and k != key for k, v in items.items()):
        raise ValueError(tr("A project with this name already exists"))
    if len(items) >= 60 and key not in items:
        raise ValueError(tr("Too many projects"))
    return key, dict(items, **{key: row})
