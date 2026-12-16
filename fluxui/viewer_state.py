"""Shared mutable state for one NiceGUI viewer session."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NotRequired, TypedDict

import xarray as xr

from .provider import AppliedQCSummary
from .types import AppliedRange, VariableMetadata


class RangeDraft(TypedDict):
    use_default: bool
    lower: NotRequired[float | None]
    upper: NotRequired[float | None]
    edited_bound: NotRequired[str]
    enabled: NotRequired[bool]


class DependencyDraft(TypedDict):
    use_default: bool
    dependencies: list[str]


class DateWindowDraft(TypedDict, total=False):
    start: Any
    end: Any
    comment: str
    enabled: bool


@dataclass
class ViewerState:
    """State shared by the chart, controls, and Config editor."""

    l2: xr.Dataset
    l1: xr.Dataset | None
    meta: dict[str, VariableMetadata]
    resolved_config: dict[str, dict[str, Any]]
    applied_ranges: dict[str, AppliedRange] | None
    applied_exclusions: dict[str, list[dict[str, Any]]] | None
    applied_summary: AppliedQCSummary | None
    overrides: dict[str, Any]
    applied_absolutes: dict[str, list[dict[str, Any]]] | None = None
    range_drafts: dict[str, RangeDraft] = field(default_factory=dict)
    dependency_drafts: dict[str, DependencyDraft] = field(default_factory=dict)
    exclusion_drafts: dict[str, list[DateWindowDraft]] = field(
        default_factory=dict
    )
    absolute_drafts: dict[str, list[DateWindowDraft]] = field(default_factory=dict)
    range_visibility: dict[str, bool] = field(default_factory=dict)
    chart_ref: dict[str, Any] = field(default_factory=dict)
    chart_has_range_graphics: dict[str, bool] = field(default_factory=dict)
