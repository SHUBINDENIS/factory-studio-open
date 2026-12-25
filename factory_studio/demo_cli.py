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

OFF = ("**Это демонстрация, модели отключены.** Настоящего ответа здесь не будет.\n\nЧтобы увидеть весь путь работы, открой «Новая задача» → «Посмотреть на примере». "
       "Для настоящих ответов запусти `factory-studio` без `--demo`.")
BROKEN = "def divide(a, b):\n    if b == 0:\n        return 0\n    return a / b\n"
FIXED = 'def divide(a, b):\n    if b == 0:\n        raise ValueError("Деление на ноль")\n    return a / b\n'


DATES = '''"""Даты для месячных отчётов."""
from calendar import monthrange
from datetime import date


def last_day(year, month):
    """Последний день месяца."""
    return date(year, month, monthrange(year, month)[1])


def next_report(day):
    """Дата следующего отчёта: последний день следующего месяца."""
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
    if sample and "Ты принимаешь работу" in prompt:
        rows = data.get("findings") or []
        if rows and not second:
            return dict(decision="REVISE", fix="Обработай декабрь: следующий отчёт приходится на 31 января следующего года.",
                        resolutions=[dict(id=f["id"], action="open", why="Тест test_next_report_in_december не проходит") for f in rows])
        return dict(decision="PASS", result="Нашёл две ошибки в `dates.py`.\n\n1. **Високосный февраль.** Число дней бралось из фиксированного списка. Теперь его считает календарь.\n"
                    "2. **Декабрь.** Следующий месяц получал номер 13. Теперь отчёт переходит на январь следующего года.\n\nТесты не менялись.",
                    resolutions=[dict(id=f["id"], action="fixed", why="Декабрь переходит на январь, тест проходит") for f in rows])
    if sample and "Найди ошибки, которые меняют результат" in prompt:
        return dict(summary="Правка верна для февраля и декабря.", findings=[]) if second else dict(summary="Февраль исправлен, декабрь нет.", findings=[dict(
            severity="blocking", quote="day.month + 1", problem="В декабре функция запросит месяц 13 и упадёт", fix="Перейти на январь следующего года", check="Тест test_next_report_in_december")])
    if "Ты принимаешь работу" in prompt:
        rows = data.get("findings") or []
        if any(f["severity"] == "blocking" for f in rows) and not second and "[упрямая приёмка]" not in data["task"]:
            return dict(decision="REVISE", fix="При b = 0 выбрасывай ValueError, не возвращай 0.",
                        resolutions=[dict(id=f["id"], action="open", why="Подтверждается тестом") for f in rows])
        return dict(decision="PASS", result="Функция divide при делении на ноль выбрасывает ValueError. Остальное поведение не изменилось."
                    if data.get("evidence") else OFF,
                    resolutions=[dict(id=f["id"], action="fixed", why="Учтено в итоговой версии") for f in rows])
    if "Найди ошибки, которые меняют результат" in prompt:
        if data.get("evidence") and not second:
            return dict(summary="Есть ошибка, меняющая результат.", findings=[dict(
                severity="blocking", quote="return 0", problem="Деление на ноль скрывается нулём вместо ошибки",
                fix="Выбросить ValueError", check="Тест test_zero")])
        return dict(summary="Ошибок, меняющих результат, не найдено.", findings=[])
    if "Ты исполнитель: измени файлы" in prompt:
        if sample:
            return dict(summary="Исправил расчёт последнего дня месяца.", files=[dict(path="dates.py", updated=SAMPLE[second])])
        return dict(summary="Добавил явную обработку деления на ноль.", files=[dict(path="calc.py", updated=FIXED if second else BROKEN)])
    if folder:
        if (folder / "dates.py").exists():
            (folder / "dates.py").write_text(SAMPLE[second], encoding="utf-8")
            return "Исправлен расчёт последнего дня месяца в dates.py."
        (folder / "calc.py").write_text(FIXED if second else BROKEN, encoding="utf-8")
        return "Добавил обработку деления на ноль в calc.py. Поведение для других значений не менял."
    return OFF


def main():
    kind, prompt = sys.argv[1], sys.stdin.read()
    if kind == "antigravity":
        prompt = json.loads(prompt)["message"]["content"]
    if "[нет доступа]" in prompt and kind == "claude":
        print(json.dumps(dict(is_error=True, result="usage limit reached")))
        return 1
    native = kind == "codex" and "workspace-write" in sys.argv
    if "[долго]" in prompt:
        # A grandchild in its own session: stopping only the direct child would leave it running.
        code = "import time,pathlib,sys\nfor i in range(600):\n pathlib.Path(sys.argv[1]).write_text(str(i));time.sleep(.1)"
        beat = os.environ.get("FACTORY_DEMO_BEAT") or os.path.join(os.getcwd(), "beat.txt")
        subprocess.Popen([sys.executable, "-c", code, beat], start_new_session=True)
        if native:
            Path("calc.py").write_text("сломано на полпути", encoding="utf-8")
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
