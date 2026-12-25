"""Demo mode: real processes and real tests, stand-in models with prepared answers."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import shlex
import sys
from unittest.mock import patch

NOTICE = "Демонстрация: модели отключены, ответы заготовлены заранее. Тесты запускаются по-настоящему."


@contextmanager
def stand_in(root, delay="1.2"):
    """Point the adapters at local scripts that speak the same formats as the real CLIs."""
    tools, script = {}, Path(__file__).with_name("demo_cli.py")
    for adapter in ("codex", "claude", "antigravity"):
        path = Path(root) / f"demo-{adapter}"
        path.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -B {shlex.quote(str(script))} {adapter} \"$@\"\n")
        path.chmod(0o700)
        tools["FACTORY_" + adapter.upper()] = str(path)
    with patch.dict(os.environ, dict(tools, FACTORY_DEMO_DELAY=os.environ.get("FACTORY_DEMO_DELAY", delay))):
        yield
