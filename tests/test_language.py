"""Both languages are complete: no phrase is missing, orphaned or filled in differently."""
import ast
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import _path  # noqa: F401
from factory_studio import catalog, checks, demo, demo_cli, i18n, report, runner, studio

PACKAGE = Path(i18n.__file__).parent
RUSSIAN = json.loads((PACKAGE / "ui" / "ru.json").read_text(encoding="utf-8"))
CYRILLIC = re.compile("[А-Яа-яЁё]")
QUOTED = r'"(?:[^"\\\n]|\\.)*"'


def phrases():
    """(phrases sent to the dictionary, every string constant of the server)."""
    sent, constants = set(), set()
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                constants.add(node.value)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and isinstance(node.args[0], ast.Constant):
                sent.add(node.args[0].value)
    for path in (PACKAGE / "ui").glob("*.js"):
        for found in re.finditer(rf"\b(?:T|woven)\(({QUOTED})|\bcount\([^\"\n]*?,({QUOTED})", path.read_text(encoding="utf-8")):
            sent.add(json.loads(found[1] or found[2]))
    sent |= set(re.findall(r"\{\{(.+?)\}\}", (PACKAGE / "ui" / "studio.html").read_text(encoding="utf-8")))
    # Looked up through a variable.
    sent |= {demo.NOTICE, runner.REVIEW, runner.ACCEPT, studio.SAMPLE_TASK, demo_cli.OFF, demo_cli.FIXED, *demo_cli.SAMPLE.values(), *studio.BUILTIN.values(),
             *checks.KINDS.values(), *checks.LABELS.values(), *report.ROLE.values(), *report.STATUS.values(), *report.APPROVAL.values(), *report.ACTION.values(),
             *(row[0] for row in runner.OUTCOMES.values()), *(name for name, _ in runner.PERSONAL)}
    return sent, constants


class Language(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.use, "en")
        i18n.use("en")

    def test_dictionary_is_complete(self):
        sent, constants = phrases()
        self.assertGreater(len(sent), 500)
        self.assertEqual(sorted(sent - set(RUSSIAN)), [], "no Russian text")
        self.assertEqual(sorted(set(RUSSIAN) - sent - constants), [], "not used any more")

    def test_translations_keep_values_and_spacing(self):
        values = lambda text: sorted(set(re.findall(r"\{(?:\d[^}]*|repo|branch)\}", text)))  # noqa: E731
        for text, other in RUSSIAN.items():
            self.assertEqual(values(text), values(other), text)
            self.assertEqual((text[:1].isspace(), text[-1:].isspace()), (other[:1].isspace(), other[-1:].isspace()), text)
            if "|{0}" in text:
                self.assertEqual((len(text.split("|")), len(other.split("|"))), (2, 3), text)

    def test_code_holds_no_russian_of_its_own(self):
        """Allowed: the language's own name and words searched for in other people's text."""
        for path in [*PACKAGE.glob("*.py"), *(PACKAGE / "ui").glob("*.*")]:
            if path.name == "ru.json":
                continue
            lines = [line for line in path.read_text(encoding="utf-8").splitlines() if CYRILLIC.search(line)]
            self.assertLessEqual(len(lines), 1 if path.name in ("i18n.py", "runner.py", "util.py") else 0, (path.name, lines))

    def test_values_are_never_translated_or_expanded(self):
        i18n.use("ru")
        self.assertEqual(i18n.tr("{0} answered.", "{0} {boom} Done"), "Ответила модель {0} {boom} Done.")
        self.assertEqual(i18n.tr("a phrase nobody translated"), "a phrase nobody translated")

    def test_choice_is_remembered_and_built_in_names_follow_it(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(catalog, "cli_present", return_value=True):
            first = studio.Studio(Path(temp) / "data")
            row = first.request(dict(action="language", language="ru"))
            self.assertEqual((row["language"], row["profiles"][0]["name"], row["check_kinds"]["unittest"]), ("ru", "Без папки", "Тесты Python, unittest"))
            # Saving the settings page must not freeze the translated name.
            first.request(dict(row["profiles"][0], action="profile_save", mode="max"))
            with self.assertRaises(ValueError):
                first.request(dict(action="language", language="xx"))
            first.close()
            i18n.use("en")
            again = studio.Studio(Path(temp) / "data")
            self.assertEqual((i18n.current(), again.request({})["profiles"][0]["name"]), ("ru", "Без папки"))
            self.assertEqual(again.request(dict(action="language", language="en"))["profiles"][0]["name"], "No folder")
            again.close()


if __name__ == "__main__":
    unittest.main()
