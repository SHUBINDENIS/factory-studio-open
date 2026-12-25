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

FILE = "profiles.json"
ROLES = ("product", "review", "accept")
MODES = {
    "auto": "Auto · идёт сам в пределах профиля",
    "max": "Max · те же разрешения, высокое усилие моделей и больше времени на ответ",
    "manual": "Manual · каждая передача и запись подтверждаются",
}
SHARE = ("none", "text", "files")
TEAMS = {
    "codex-claude": dict(label="Codex → Claude → Codex", product="codex", review="claude", accept="codex"),
    "claude-codex": dict(label="Claude → Codex → Claude", product="claude", review="codex", accept="claude"),
    "claude": dict(label="Только Claude", product="claude", review="claude", accept="claude"),
    "codex": dict(label="Только Codex", product="codex", review="codex", accept="codex"),
}
LIMITS = dict(calls=(1, 30, 12), minutes=(1, 480, 120), stage_minutes=(1, 60, 60), rounds=(0, 2, 2))
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,60}){0,3}")
PROTECTED = {"main", "master", "develop", "production", "release", "gh-pages", "HEAD"}


def flag(body, key, default=False):
    value = body.get(key, default)
    if type(value) is not bool:
        raise ValueError("Проверь переключатели профиля")
    return value


def limits(raw):
    raw = raw if isinstance(raw, dict) else {}
    result = {}
    for key, (low, high, default) in LIMITS.items():
        value = raw.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"Лимит вне допустимых границ: {key} от {low} до {high}")
        result[key] = value
    usd = raw.get("usd")
    if usd is not None and (type(usd) not in (int, float) or not 0 < usd <= 1000):
        raise ValueError("Предел стоимости: от 0 до 1000 USD или пусто")
    result["usd"] = usd
    return result


def github(raw):
    if not raw:
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("repo"), str) or not REPO.fullmatch(raw["repo"]) or raw["repo"].endswith(".git"):
        raise ValueError("Репозиторий GitHub укажи в виде владелец/имя")
    branch, base = raw.get("branch") or "", raw.get("base") or "main"
    for name in (branch, base):
        if not BRANCH.fullmatch(name) or ".." in name or name.endswith((".lock", ".")):
            raise ValueError("Проверь имена веток GitHub")
    if branch in PROTECTED or branch == base or branch.split("/")[0] in PROTECTED:
        raise ValueError("Для публикации нужна отдельная рабочая ветка, не основная")
    return dict(repo=raw["repo"], branch=branch, base=base)


def normalize(body, catalog, folders):
    """Validate a profile completely. Unknown or contradictory settings are refused, not repaired."""
    name = " ".join(str(body.get("name") or "").split())
    if not 1 <= len(name) <= 60:
        raise ValueError("Назови профиль, до 60 символов")
    folder = body.get("folder") or ""
    if folder and folder not in folders:
        raise ValueError("Папка проекта недоступна. Добавь её заново")
    raw_team = body.get("team") or {}
    team = {role: raw_team.get(role) for role in ROLES}
    if any(not isinstance(m, str) or m not in catalog for m in team.values()):
        raise ValueError("Выбери модель для исполнения, ревью и приёмки")
    mode, share = body.get("mode", "auto"), body.get("share", "none")
    if mode not in MODES or share not in SHARE:
        raise ValueError("Проверь режим и объём передачи")
    substitutes = body.get("substitutes") or {}
    if not isinstance(substitutes, dict) or any(k not in catalog or v not in catalog or k == v for k, v in substitutes.items()):
        raise ValueError("Проверь разрешённые замены моделей")
    files = body.get("files") or (["*"] if folder else [])
    if not isinstance(files, list) or len(files) > 40:
        raise ValueError("Список файлов: до 40 путей")
    files = sorted({edits.scope_entry(f) for f in files})
    kinds = body.get("checks") or []
    if not isinstance(kinds, list) or any(k not in checks.KINDS for k in kinds):
        raise ValueError("Неизвестная локальная проверка")
    if not folder and (files or kinds):
        raise ValueError("Файлы и проверки доступны только вместе с рабочей папкой")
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
            raise ValueError("Модель из профиля удалена из каталога")
        if not entry["enabled"]:
            raise ValueError(f"{entry['label']} выключена в каталоге. Включи её или выбери другую модель")
    product = catalog[team["product"]]
    if profile["folder"] and product["edits"] == "planned":
        raise ValueError(f"{product['label']} пока не подключена как исполнитель в папке: официальный коннектор не подтверждён")
    if profile["web"] and (profile["folder"] or product["adapter"] != "codex"):
        raise ValueError("Публичный веб-поиск доступен только через Codex и без рабочей папки")


def digest(profile):
    """The name and the default mode are not permissions, everything else is."""
    fields = {k: v for k, v in profile.items() if k not in ("id", "name", "mode")}
    return util.sha256_text(json.dumps(fields, ensure_ascii=True, sort_keys=True))


def describe(profile, catalog, folders):
    """The permission text shown next to the launch button and stored with the run."""
    label = lambda m: catalog[m]["label"] if m in catalog else m  # noqa: E731
    team, lim = profile["team"], profile["limits"]
    folder = folders.get(profile["folder"], profile["folder"])
    files = "все поддерживаемые файлы" if profile["files"] == ["*"] else ", ".join(profile["files"])
    share = {"none": "только задача первому исполнителю; остальные передачи подтверждаются",
             "text": "задача, ответы, имена файлов и итоги проверок",
             "files": "задача, ответы, итоги проверок и содержимое согласованных файлов"}[profile["share"]]
    rows = [("Команда", " → ".join(label(team[r]) for r in ROLES))]
    if profile["folder"]:
        rows += [("Папка", f"{folder} · {files}" + (" · можно новые файлы" if profile["new_files"] else "")),
                 ("Запись", "после приёмки автоматически, с резервной копией" if profile["write"] else "после отдельного подтверждения"),
                 ("Проверки", ", ".join(checks.KINDS[k] for k in profile["checks"]) or "не заданы, останется только мнение моделей")]
    rows.append(("Моделям", share))
    if profile["web"]:
        rows.append(("Веб", "публичный поиск на этапе исполнения"))
    target = ["GitHub {repo} · {branch}, по отдельному подтверждению".format(**profile["github"])] if profile["github"] else []
    rows.append(("Итог", ", ".join(["отчёт на этом компьютере", *target])))
    rows.append(("Пределы", f"{lim['calls']} вызовов, {lim['minutes']} мин, этап до {lim['stage_minutes']} мин, возвратов {lim['rounds']}"
                 + (f", {lim['usd']} USD по известным ценам" if lim["usd"] else "")))
    if profile["substitutes"]:
        rows.append(("Замены", ", ".join(f"{label(a)} → {label(b)}" for a, b in profile["substitutes"].items())))
    return [list(r) for r in rows]


def load(read):
    data = read(FILE, {})
    if not isinstance(data, dict):
        raise ValueError("Файл профилей повреждён")
    return data


def listing(items, catalog, folders):
    result = []
    for key, profile in sorted(items.items(), key=lambda kv: kv[1]["name"].lower()):
        problem = ""
        try:
            if profile["folder"] and profile["folder"] not in folders:
                raise ValueError("Папка профиля сейчас недоступна")
            ready(profile, catalog)
        except ValueError as exc:
            problem = str(exc)
        result.append(dict(profile, id=key, digest=digest(profile), consent=describe(profile, catalog, folders), problem=problem))
    return result


def save(items, body, catalog, folders):
    key = body.get("id") or uuid.uuid4().hex[:12]
    if body.get("id") and key not in items:
        raise ValueError("Профиль не найден")
    row = normalize(body, catalog, folders)
    if any(v["name"].lower() == row["name"].lower() and k != key for k, v in items.items()):
        raise ValueError("Профиль с таким именем уже есть")
    if len(items) >= 60 and key not in items:
        raise ValueError("Слишком много профилей")
    return key, dict(items, **{key: row})
