"""Local report of a finished run: facts first, model opinions labelled as opinions.

report.md is safe to share: it has no source text, quotes, prompts or local paths. The patch and
the machine-readable manifest stay in the same local folder.
"""
from __future__ import annotations


from . import checks, edits, usage, util

ROLE = {"spec": "Постановка", "product": "Исполнение", "review": "Ревью", "accept": "Приёмка", "apply": "Запись в папку"}
STATUS = {"done": "завершён", "error": "ошибка", "cancelled": "отменён", "interrupted": "прерван", "waiting": "ждал подтверждения",
          "waiting_edit": "ждал записи", "pending": "не начат"}
APPROVAL = {"launch": "разрешено запуском", "profile": "в пределах профиля", "user": "подтверждено вручную"}
ACTION = {"fixed": "учтено", "declined": "отклонено", "open": "без решения"}


def cell(value):
    return " ".join(str(value if value not in (None, "") else "–").split()).replace("|", "\\|")


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(cell, r)) + " |" for r in rows), ""]


def model_name(job, step):
    if step["model"] in ("studio", "user"):
        return "Factory Studio" if step["model"] == "studio" else "Текст пользователя"
    entry, reported = job["models"][step["model"]], usage.confirmed_model(step.get("usage"))
    return f"{entry['label']}: ответила {reported}" if reported else f"{entry['label']}: запрошена {entry['model']}, провайдер модель не назвал"


def markdown(job, label, stats):
    folder = bool(job["workspace_key"])
    out = [f"# {job['title']}", "", f"**{label}**" + (f". {job['reason']}" if job.get("reason") else ""), ""]
    out += ["## Задача", "", job["task"], "", *[f"Уточнение пользователя: {r}\n" for r in job.get("requests", [])], "## Итог", "", job["result"] or "Итогового текста нет.", ""]
    if folder:
        out += ["## Файлы", ""]
        if stats:
            words = {"new": "создан", "modified": "изменён", "deleted": "удалён"}
            out += table(["Файл", "Что", "Строк добавлено", "Строк удалено", "SHA-256 после"],
                         [(r["path"], words[r["status"]], r["added"], r["removed"], (job["changes"][r["path"]]["after"] or "")[:12]) for r in stats])
            written = "Записано в рабочую папку." if job.get("applied") else "В рабочую папку не записано, версия хранится в копии запуска."
            out += [written + " Полный текст изменений: `changes.patch` рядом с отчётом, только локально.", ""]
        else:
            out += ["Изменённых файлов нет.", ""]
        out += ["## Проверки, которые запускала Factory Studio", ""]
        if job["checks"]:
            before = {c["tool"]: checks.LABELS[c["status"]] for c in job["checks_before"]}
            out += table(["Проверка", "До правок", "После правок", "Код", "Сек."],
                         [(c["label"], before.get(c["tool"]), checks.LABELS[c["status"]], c["exit_code"], c["seconds"]) for c in job["checks"]])
        else:
            out += ["Не запускались. Вывод ниже опирается только на мнение моделей.", ""]
    out += ["## Замечания ревью и решения", ""]
    if job["findings"]:
        out += table(["№", "Важность", "Замечание", "Решение", "Причина"],
                     [(f["id"], f["severity"], f["problem"], ACTION[f["action"]], f["why"]) for f in job["findings"]])
    else:
        out += ["Замечаний со структурой нет.", ""]
    out += ["## Ход работы", ""]
    out += table(["Раунд", "Этап", "Модель", "Состояние", "Передача", "Сек.", "Токены"],
                 [(s["round"] + 1, ROLE.get(s["role"], s["role"]), model_name(job, s), STATUS.get(s["status"], s["status"]),
                   APPROVAL.get(s.get("approval")), (s.get("usage") or {}).get("seconds"), (s.get("usage") or {}).get("tokens")) for s in job["steps"]])
    overruled = [s["overruled"] for s in job["steps"] if s.get("overruled")]
    if overruled or job["notes"]:
        out += ["## Что важно знать", "", *[f"- {x}" for x in [*overruled, *job["notes"]]], ""]
    out += ["## Разрешения запуска", "", *[f"- {a}: {b}" for a, b in job["consent"]["rows"]], f"- Режим: {job['mode']}", ""]
    out += [f"Запуск `{job['id']}`, закончен {job['finished']}. Полные ответы моделей хранятся в истории Studio.", ""]
    return "\n".join(out)


def write(root, job, tree, audit):
    """Rewrite the report of this run. Returns names relative to the reports folder."""
    from .runner import OUTCOMES, outcome
    folder = root / job["id"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    chunks, stats = edits.diff(tree, audit, job["changes"]) if job["changes"] else ([], [])
    text = util.redact_secrets(checks.public_paths(markdown(job, OUTCOMES[outcome(job)][0], stats)))
    util.atomic_write_text(folder / "report.md", text)
    names = ["report.md", "manifest.json"]
    if chunks:
        util.atomic_write_text(folder / "changes.patch", "".join(t for _, t in chunks))
        names.append("changes.patch")
    manifest = dict(schema=1, id=job["id"], title=job["title"], outcome=job["outcome"], reason=job["reason"], finished=job["finished"],
                    consent=job["consent"], limits=job["limits"], changes=job["changes"], applied=job.get("applied"), files=stats,
                    checks_before=job["checks_before"], checks=job["checks"], findings=job["findings"],
                    steps=[{k: s.get(k) for k in ("role", "model", "round", "status", "approval", "started", "ended", "usage", "ticket", "error", "decision", "overruled")}
                           for s in job["steps"]])
    util.atomic_write_json(folder / "manifest.json", manifest)
    return dict(files=names, sha256=util.sha256_text(text))
