"""Command line entry: `factory-studio` or `python -m factory_studio`."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import os
from pathlib import Path
import signal
import sys
import tempfile
import webbrowser

from . import __version__, demo
from .server import Server, free_port
from .studio import Studio, owner
from .i18n import tr


def interrupt(*_):
    raise KeyboardInterrupt


def main(argv=None):
    parser = argparse.ArgumentParser(prog="factory-studio", description=tr("Delegate a task to AI agents and get a result you can verify."))
    parser.add_argument("--demo", action="store_true", help=tr("show the whole path without accounts, network or quota"))
    parser.add_argument("--data", type=Path, help=tr("data folder, ~/.factory-studio by default"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help=tr("do not open the page in a browser"))
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    data = args.data or (Path(tempfile.mkdtemp(prefix="factory-demo-")) if args.demo else Path.home() / ".factory-studio")
    data = data.expanduser().resolve()
    # Set explicitly: a program started in the background inherits an ignored Ctrl+C.
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, interrupt)
    try:
        with owner(data), demo.stand_in(data) if args.demo else nullcontext():
            studio = Studio(data)
            server = Server(free_port(args.port), studio, demo.NOTICE if args.demo else "")
            url = f"http://127.0.0.1:{server.server_address[1]}/"
            print(tr("Factory Studio {0}: {1}\nData: {2}\nStop: Ctrl+C", __version__, url, data), flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            try:
                server.serve_forever(poll_interval=0.3)
            except KeyboardInterrupt:
                print(tr("\nStopping…"))
            finally:
                server.server_close()
                studio.close()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    sys.exit(main())
