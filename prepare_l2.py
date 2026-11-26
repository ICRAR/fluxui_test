#!/usr/bin/env python3
"""Build Calperum L1 and L2 NetCDF for the fluxui demo.

This is a thin wrapper around the demo provider; the fluxcore calls live in
``fluxui/local_provider.py``, not here.

Run from the project root:

    python prepare_l2.py
"""

from __future__ import annotations

from fluxui.local_provider import LocalProvider


def main() -> None:
    provider = LocalProvider()
    provider.prepare("Calperum")


if __name__ == "__main__":
    main()
