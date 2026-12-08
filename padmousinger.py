#!/usr/bin/env python3
"""Compatibility launcher for running padmousinger from a checkout or service."""

from pathlib import Path
import sys


# An installed launcher may be a symlink. Resolve it so the package installed
# beside the real launcher is importable without changing the system Python path.
SCRIPT_DIRECTORY = str(Path(__file__).resolve().parent)
if SCRIPT_DIRECTORY not in sys.path:
    sys.path.insert(0, SCRIPT_DIRECTORY)

from padmousinger.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
