"""Reload-capable launcher for local development."""

from fluxui.app import run
from fluxui.local_provider import LocalProvider

if __name__ in {"__main__", "__mp_main__"}:
    run(LocalProvider(), reload=True)
