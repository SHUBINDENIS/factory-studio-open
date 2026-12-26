"""Stand-in for the provider CLIs used by demo mode and the process tests. Never contacts a model.

It speaks the same formats as the real CLIs, so the adapters, cancellation and recovery are
exercised with real processes. Behaviour is chosen by markers in the task text.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from factory_studio.i18n import tr  # noqa: E402

OFF = ("**This is a demo, the models are off.** There is no real answer here.\n\nTo see the whole path of a task, open “New task” → “See an example”. "
       "For real answers run `factory-studio` without `--demo`.")
BROKEN = "def divide(a, b):\n    if b == 0:\n        return 0\n    return a / b\n"
FIXED = 'def divide(a, b):\n    if b == 0:\n        raise ValueError("Division by zero")\n    return a / b\n'


DATES = '''"""Dates for monthly reports."""
from calendar import monthrange
from datetime import date


def last_day(year, month):
    """The last day of the month."""
    return date(year, month, monthrange(year, month)[1])


def next_report(day):
    """Date of the next report: the last day of the following month."""
%s    return last_day(day.year, day.month + 1)
'''
SAMPLE = {False: DATES % "", True: DATES % "    if day.month == 12:\n        return last_day(day.year + 1, 1)\n"}


def body(prompt):
    start = prompt.find("\n{")
    try:
        return json.JSONDecoder().raw_decode(prompt[start + 1:])[0] if start >= 0 else {}
    except ValueError:
        return {}


def answer(prompt, folder):
    data = body(prompt)
    second = bool(data.get("correction") or (data.get("context") or {}).get("correction") or data.get("earlier_findings"))
    sample = "dates.py" in prompt
    if sample and '"decision":"PASS' in prompt:
        rows = data.get("findings") or []
        if rows and not second:
            return dict(decision="REVISE", fix=tr("Handle December: the next report falls on 31 January of the following year."),
                        resolutions=[dict(id=f["id"], action="open", why=tr("The test test_next_report_in_december fails")) for f in rows])
        return dict(decision="PASS", result=tr("Found two mistakes in `dates.py`.\n\n1. **Leap February.** The number of days came from a fixed list. Now the calendar computes it.\n"
                    "2. **December.** The following month became number 13. Now the report moves to January of the next year.\n\nThe tests were not changed."),
                    resolutions=[dict(id=f["id"], action="fixed", why=tr("December moves to January, the test passes")) for f in rows])
    if sample and '"findings":[{"severity"' in prompt:
        return dict(summary=tr("The edit is right for February and December."), findings=[]) if second else dict(summary=tr("February is fixed, December is not."), findings=[dict(
            severity="blocking", quote="day.month + 1", problem=tr("In December the function asks for month 13 and crashes"), fix=tr("Move to January of the next year"), check=tr("The test test_next_report_in_december"))])
    if '"decision":"PASS' in prompt:
        rows = data.get("findings") or []
        if any(f["severity"] == "blocking" for f in rows) and not second and "[stubborn]" not in data["task"]:
            return dict(decision="REVISE", fix=tr("When b = 0 raise ValueError, do not return 0."),
                        resolutions=[dict(id=f["id"], action="open", why=tr("Confirmed by a test")) for f in rows])
        return dict(decision="PASS", result=tr("The function divide raises ValueError on division by zero. Nothing else changed.")
                    if data.get("evidence") else tr(OFF),
                    resolutions=[dict(id=f["id"], action="fixed", why=tr("Addressed in the final version")) for f in rows])
    if '"findings":[{"severity"' in prompt:
        if data.get("evidence") and not second:
            return dict(summary=tr("There is a mistake that changes the result."), findings=[dict(
                severity="blocking", quote="return 0", problem=tr("Division by zero is hidden behind a zero instead of an error"),
                fix=tr("Raise ValueError"), check=tr("The test test_zero"))])
        return dict(summary=tr("No mistakes that change the result were found."), findings=[])
    if '"updated":"' in prompt:
        if sample:
            return dict(summary=tr("Corrected the calculation of the last day of the month."), files=[dict(path="dates.py", updated=tr(SAMPLE[second]))])
        return dict(summary=tr("Added explicit handling of division by zero."), files=[dict(path="calc.py", updated=tr(FIXED) if second else BROKEN)])
    if folder:
        if (folder / "dates.py").exists():
            (folder / "dates.py").write_text(tr(SAMPLE[second]), encoding="utf-8")
            return tr("Corrected the calculation of the last day of the month in dates.py.")
        (folder / "calc.py").write_text(tr(FIXED) if second else BROKEN, encoding="utf-8")
        return tr("Added handling of division by zero in calc.py. Other values behave as before.")
    return tr(OFF)


def main():
    kind, prompt = sys.argv[1], sys.stdin.read()
    if kind == "antigravity":
        prompt = json.loads(prompt)["message"]["content"]
    if "[no access]" in prompt and kind == "claude":
        print(json.dumps(dict(is_error=True, result="usage limit reached")))
        return 1
    native = kind == "codex" and "workspace-write" in sys.argv
    if "[slow]" in prompt:
        # A grandchild in its own session: stopping only the direct child would leave it running.
        code = "import time,pathlib,sys\nfor i in range(600):\n pathlib.Path(sys.argv[1]).write_text(str(i));time.sleep(.1)"
        beat = os.environ.get("FACTORY_DEMO_BEAT") or os.path.join(os.getcwd(), "beat.txt")
        subprocess.Popen([sys.executable, "-c", code, beat], start_new_session=True)
        if native:
            Path("calc.py").write_text("broken halfway", encoding="utf-8")
        time.sleep(60)
    time.sleep(float(os.environ.get("FACTORY_DEMO_DELAY", "0")))
    text = answer(prompt, Path.cwd() if native else None)
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    usage = dict(input_tokens=len(prompt) // 4, output_tokens=len(text) // 4)
    if kind == "codex":
        print(json.dumps(dict(type="item.completed", item=dict(type="agent_message", text=text)), ensure_ascii=False))
        print(json.dumps(dict(type="turn.completed", usage=usage)))
    elif kind == "claude":
        print(json.dumps(dict(is_error=False, result=text, usage=usage, modelUsage={}), ensure_ascii=False))
    else:
        print(json.dumps(dict(event="result", result=dict(status="SUCCESS", response=text, usage=usage)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
