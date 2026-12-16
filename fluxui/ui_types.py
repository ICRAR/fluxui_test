"""Protocols and small UI state types used by NiceGUI pane editors."""

from __future__ import annotations

from typing import Protocol

from nicegui.elements.checkbox import Checkbox
from nicegui.elements.input import Input


class ValueControl(Protocol):
    value: object

    def enable(self) -> object: ...

    def disable(self) -> object: ...

    def set_value(self, value: object) -> object: ...


class RangeRowState(dict[str, object]):
    """Runtime state for one range row's controls."""


class ExclusionRowControls:
    """Concrete controls captured for one exclusion window."""

    def __init__(
        self,
        start: Input,
        end: Input,
        comment: Input,
        enabled: Checkbox,
    ) -> None:
        self.start = start
        self.end = end
        self.comment = comment
        self.enabled = enabled
