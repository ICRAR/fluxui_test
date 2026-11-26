"""Console entry point for the fluxui demo."""

from __future__ import annotations

from .app import run
from .local_provider import LocalProvider


def main() -> None:
    run(LocalProvider())


if __name__ == "__main__":
    main()
