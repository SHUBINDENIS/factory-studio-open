"""Local report of a finished run: facts first, model opinions labelled as opinions.

report.md is safe to share: it has no source text, quotes, prompts or local paths. The patch and
the machine-readable manifest stay in the same local folder.
"""
from __future__ import annotations


from . import checks, edits, usage, util
from .i18n import tr

ROLE = {"spec": "Brief", "product": "Work", "review": "Review", "accept": "Decision", "apply": "Write to the folder"}
STATUS = {"done": "finished", "error": "error", "cancelled": "cancelled", "interrupted": "interrupted", "waiting": "waited for permission",
          "waiting_edit": "waited to be written", "pending": "not started"}
APPROVAL = {"launch": "allowed at launch", "profile": "within the project's permissions", "user": "confirmed by hand"}
ACTION = {"fixed": "addressed", "declined": "declined", "open": "unresolved"}


def cell(value):
    return " ".join(str(value if value not in (None, "") else "–").split()).replace("|", "\\|")


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(cell, r)) + " |" for r in rows), ""]


def model_name(job, step):
    if step["model"] in ("studio", "user"):
        return "Factory Studio" if step["model"] == "studio" else tr("Text from the user")
    entry, reported = job["models"][step["model"]], usage.confirmed_model(step.get("usage"))
    return tr("{0}: {1} answered", entry['label'], reported) if reported else tr("{0}: {1} was requested, the provider did not name the model", entry['label'], entry['model'])


def markdown(job, label, stats, alone):
    folder = bool(job["workspace_key"])
    out = [f"# {job['title']}", "", f"**{label}**" + (f". {job['reason']}" if job.get("reason") else ""), ""]
    out += [tr("## Task"), "", job["task"], "", *[tr("Clarified by the user: {0}\n", r) for r in job.get("requests", [])], tr("## Result"), "", job["result"] or tr("There is no final text."), ""]
    if folder:
        out += [tr("## Files"), ""]
        if stats:
            words = {"new": tr("created"), "modified": tr("changed"), "deleted": tr("deleted")}
            out += table([tr("File"), tr("Change"), tr("Lines added"), tr("Lines removed"), tr("SHA-256 after")],
                         [(r["path"], words[r["status"]], r["added"], r["removed"], (job["changes"][r["path"]]["after"] or "")[:12]) for r in stats])
            written = tr("Written to the project folder.") if job.get("applied") else tr("Not written to the project folder, the version is kept in the working copy.")
            out += [written + tr(" The full text of the changes is in `changes.patch` next to this report, on this computer only."), ""]
        else:
            out += [tr("No files were changed."), ""]
        out += [tr("## Checks run by Factory Studio"), ""]
        if job["checks"]:
            before = {c["tool"]: tr(checks.LABELS[c["status"]]) for c in job["checks_before"]}
            out += table([tr("What was run"), tr("Before"), tr("After"), tr("Code"), tr("Sec.")],
                         [(tr(c["label"]), before.get(c["tool"]), tr(checks.LABELS[c["status"]]), c["exit_code"], c["seconds"]) for c in job["checks"]])
        else:
            out += [tr("Not run. The conclusion rests only on the models' opinion."), ""]
    out += [tr("## Review findings and answers"), ""]
    if alone:
        out += [tr(" One model did the work and checked it, there was no independent check.").strip(), ""]
    if job["findings"]:
        out += table([tr("No."), tr("Severity"), tr("Finding"), tr("Answer"), tr("Reason")],
                     [(f["id"], f["severity"], f["problem"], tr(ACTION[f["action"]]), f["why"]) for f in job["findings"]])
    else:
        out += [tr("There are no structured findings."), ""]
    out += [tr("## Work log"), ""]
    out += table([tr("Round"), tr("Stage"), tr("Model"), tr("State"), tr("Transfer"), tr("Sec."), tr("Tokens")],
                 [(s["round"] + 1, tr(ROLE.get(s["role"], s["role"])), model_name(job, s), tr(STATUS.get(s["status"], s["status"])),
                   tr(APPROVAL.get(s.get("approval"), "")), (s.get("usage") or {}).get("seconds"), (s.get("usage") or {}).get("tokens")) for s in job["steps"]])
    overruled = [s["overruled"] for s in job["steps"] if s.get("overruled")]
    if overruled or job["notes"]:
        out += [tr("## Worth knowing"), "", *[f"- {x}" for x in [*overruled, *job["notes"]]], ""]
    out += [tr("## Permissions of this task"), "", *[f"- {a}: {b}" for a, b in job["consent"]["rows"]], tr("- Mode: {0}", job['mode']), ""]
    out += [tr("Task `{0}`, finished {1}. Full model answers are kept in the Studio history.", job['id'], job['finished']), ""]
    return "\n".join(out)


def write(root, job, tree, audit):
    """Rewrite the report of this run. Returns names relative to the reports folder."""
    from .runner import OUTCOMES, Engine, outcome
    folder = root / job["id"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    chunks, stats = edits.diff(tree, audit, job["changes"]) if job["changes"] else ([], [])
    alone = any(s["role"] == "review" and s["status"] == "done" for s in job["steps"]) and not Engine.independent(job)
    text = util.redact_secrets(checks.public_paths(markdown(job, tr(OUTCOMES[outcome(job)][0]), stats, alone)))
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
