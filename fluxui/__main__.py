"""Console entry point for the fluxui demo."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .app import run
from .local_provider import LocalProvider


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the fluxui L2 viewer")
    parser.add_argument(
        "--reload",
        action="store_true",
        help="restart the server when source files change",
    )
    args = parser.parse_args()
    if args.reload:
        os.execv(
            sys.executable,
            [sys.executable, str(Path(__file__).with_name("dev.py"))],
        )
    run(LocalProvider())


if __name__ == "__main__":
    main()
