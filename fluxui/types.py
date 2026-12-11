"""Shared domain types for viewer data and configuration."""

from __future__ import annotations

from typing import Any, NotRequired, Protocol, TypedDict


class VariableMetadata(TypedDict):
    name: str
    long_name: str
    units: str
    flag_variable: str | None


class RangeBounds(TypedDict):
    lower: float
    upper: float


class AppliedRange(RangeBounds):
    source: str


class ResolvedRangeField(TypedDict):
    value: dict[str, Any]
    source: str
    default_value: NotRequired[dict[str, Any]]


class ResolvedVariable(TypedDict):
    fields: dict[str, ResolvedRangeField | dict[str, Any]]


class QCSummaryRow(TypedDict):
    id: str
    variable: str
    check: str
    flagged: int | str
    flagged_pct: str


class JobStatusLabel(Protocol):
    def set_text(self, text: str) -> object: ...
