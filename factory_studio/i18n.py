"""One dictionary for the server and the page: English in the code, translations in ui/ru.json.

Texts of a task (reasons, notes, reports) are written once, in the language chosen at that moment.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

LANGUAGES = {"en": "English", "ru": "Русский"}
VARIABLE = "FACTORY_LANGUAGE"
_words = {"en": {}, "ru": json.loads((Path(__file__).with_name("ui") / "ru.json").read_text(encoding="utf-8"))}


def system():
    wanted = os.environ.get(VARIABLE) or os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    return "ru" if wanted.lower().startswith("ru") else "en"


_current = system()


def current():
    return _current


def use(language):
    """The variable is also set for child processes, so demo answers follow the page."""
    global _current
    if language not in LANGUAGES:
        raise ValueError("unknown language")
    _current = os.environ[VARIABLE] = language


def table():
    return _words[_current]


def tr(text, *args):
    """Translate a phrase. Values are filled in after the lookup and are never translated themselves."""
    text = _words[_current].get(text, text)
    return text.format(*args) if args else text
