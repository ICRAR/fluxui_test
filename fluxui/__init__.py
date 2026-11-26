"""fluxui — a standalone NiceGUI demo for fluxcore L2 QC.

The UI talks to a provider; it does not import fluxcore processing functions
or TERN pipeline code directly.
"""

from __future__ import annotations

from .provider import FluxProvider

__all__ = ["FluxProvider"]
__version__ = "0.1.0"
