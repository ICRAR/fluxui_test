"""Pure helpers for editing and validating L2 configuration state."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import date, datetime
from typing import Any, TypedDict

import numpy as np


class DateWindowLabels(TypedDict):
    title: str
    empty_text: str
    help_tooltip: str
    help_description: str
    missing_applied_help: str
    empty_applied_help: str
    draft_source_text: str
    site_source_text: str
    no_source_text: str
    enable_aria: str
    enable_tooltip: str
    add_aria: str
    remove_aria: str


def update_range_overrides(
    config: dict[str, Any],
    changes: dict[str, dict[str, float] | None],
) -> dict[str, Any]:
    """Apply validated site range overrides; None removes an override."""
    updated = deepcopy(config)
    for variable, bounds in changes.items():
        if bounds is None:
            spec = updated.get(variable)
            if spec is not None:
                spec.pop("range_check", None)
                if not spec:
                    updated.pop(variable)
            continue

        lower = float(bounds["lower"])
        upper = float(bounds["upper"])
        if not np.isfinite(lower) or not np.isfinite(upper) or lower >= upper:
            raise ValueError(
                f"{variable}: range bounds must be finite and lower must be "
                "less than upper"
            )
        updated.setdefault(variable, {})["range_check"] = {
            "lower": lower,
            "upper": upper,
        }
    return updated


def update_range_enabled(
    config: dict[str, Any], drafts: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Keep the range switch independent of the site's bounds override."""
    updated = deepcopy(config)
    for variable, draft in drafts.items():
        if "enabled" not in draft:
            continue
        if draft["enabled"]:
            spec = updated.get(variable)
            if spec is not None:
                spec.pop("range_check_enabled", None)
                if not spec:
                    updated.pop(variable)
        else:
            updated.setdefault(variable, {})["range_check_enabled"] = False
    return updated


def update_dependency_checks(
    config: dict[str, Any],
    changes: Mapping[str, Sequence[str] | None],
) -> dict[str, Any]:
    """Apply dependency overrides; None restores defaults or derived rules."""
    updated = deepcopy(config)
    for variable, dependencies in changes.items():
        if dependencies is None:
            spec = updated.get(variable)
            if spec is not None:
                spec.pop("dependency_check", None)
                if not spec:
                    updated.pop(variable)
            continue

        if isinstance(dependencies, str) or not dependencies:
            raise ValueError(
                f"{variable}: dependency_check must include at least one source"
            )
        values = list(dependencies)
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(
                f"{variable}: dependency_check sources must be non-empty names"
            )
        if len(values) != len(set(values)):
            raise ValueError(
                f"{variable}: dependency_check sources must be unique names"
            )
        if variable in values:
            raise ValueError(
                f"{variable}: dependency_check cannot reference itself"
            )
        updated.setdefault(variable, {})["dependency_check"] = values
    return updated


def _update_date_windows(
    config: dict[str, Any],
    changes: Mapping[str, Sequence[Mapping[str, Any]]],
    field: str,
    entry_label: str,
) -> dict[str, Any]:
    """Update date windows without disturbing other variable checks."""
    updated = deepcopy(config)
    for variable, windows in changes.items():
        if not windows:
            spec = updated.get(variable)
            if spec is not None:
                spec.pop(field, None)
                if not spec:
                    updated.pop(variable)
            continue

        normalized: list[dict[str, str | bool | None]] = []
        for index, window in enumerate(windows, start=1):
            bounds: dict[str, datetime | None] = {}
            for name in ("start", "end"):
                value = window.get(name)
                try:
                    bounds[name] = (
                        datetime.fromisoformat(value) if value else None
                    )
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"{variable}: {entry_label} {index} has an invalid "
                        f"{name} date"
                    ) from exc

            start = bounds["start"]
            end = bounds["end"]
            if start is not None and end is not None:
                try:
                    reversed_bounds = start > end
                except TypeError as exc:
                    raise ValueError(
                        f"{variable}: {entry_label} {index} must use "
                        "compatible time zones"
                    ) from exc
                if reversed_bounds:
                    raise ValueError(
                        f"{variable}: {entry_label} {index} start must be "
                        "on or before its end"
                    )

            comment = str(window.get("comment") or "").strip() or None
            result: dict[str, str | bool | None] = {
                "start": start.isoformat(sep=" ") if start is not None else None,
                "end": end.isoformat(sep=" ") if end is not None else None,
                "comment": comment,
            }
            if not window.get("enabled", True):
                result["enabled"] = False
            normalized.append(result)

        updated.setdefault(variable, {})[field] = normalized
    return updated


def update_exclude_dates(
    config: dict[str, Any],
    changes: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    """Update site exclusion windows without disturbing other variable checks."""
    return _update_date_windows(config, changes, "exclude_dates", "exclusion window")


def update_absolute_corrections(
    config: dict[str, Any],
    changes: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    """Update absolute-correction windows without disturbing other checks."""
    return _update_date_windows(
        config, changes, "absolute", "absolute correction window"
    )


def saved_date_windows(
    variable: str, field: str, overrides: dict[str, Any]
) -> list[dict[str, Any]]:
    return (overrides.get(variable) or {}).get(field, []) or []


def current_date_windows(
    variable: str,
    field: str,
    drafts: Mapping[str, Sequence[Mapping[str, Any]]],
    overrides: dict[str, Any],
) -> Sequence[Mapping[str, Any]]:
    draft = drafts.get(variable)
    return (
        draft if draft is not None else saved_date_windows(variable, field, overrides)
    )


class DateWindowRowState(TypedDict):
    initial_windows: Sequence[Mapping[str, Any]]
    applied_windows: list[dict[str, Any]]
    source_text: str


def date_window_row_state(
    variable: str,
    field: str,
    drafts: Mapping[str, Sequence[Mapping[str, Any]]],
    overrides: dict[str, Any],
    applied_map: dict[str, list[dict[str, Any]]] | None,
    labels: DateWindowLabels,
) -> DateWindowRowState:
    saved = saved_date_windows(variable, field, overrides)
    draft = drafts.get(variable)
    return {
        "initial_windows": (
            draft if draft is not None else [dict(window) for window in saved]
        ),
        "applied_windows": (applied_map or {}).get(variable, []),
        "source_text": (
            labels["draft_source_text"] if draft is not None
            else labels["site_source_text"] if saved
            else labels["no_source_text"]
        ),
    }


def datetime_local_input_value(value: date | datetime | str | None) -> str:
    """Format an exclusion bound for a timezone-naive datetime-local input."""
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        return f"{value.isoformat()}T00:00"
    else:
        parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=None).isoformat()


def _normalized_exclusion_bound(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime.min.time())
    else:
        parsed = datetime.fromisoformat(str(value))
    return parsed.replace(tzinfo=None)


def _exclusion_windows_signature(
    windows: Sequence[Mapping[str, Any]],
) -> set[tuple[datetime | None, datetime | None]]:
    return {
        (
            _normalized_exclusion_bound(window.get("start")),
            _normalized_exclusion_bound(window.get("end")),
        )
        for window in windows
        if window.get("enabled", True)
    }


def check_settings_differ(
    current_range: Mapping[str, Any] | None,
    current_exclusions: Sequence[Mapping[str, Any]],
    applied_range: Mapping[str, Any] | None,
    applied_exclusions: Sequence[Mapping[str, Any]],
    current_corrections: Sequence[Mapping[str, Any]] | None = None,
    applied_corrections: Sequence[Mapping[str, Any]] | None = None,
) -> bool:
    """Compare effective check behavior, excluding metadata like source/comments."""
    current_bounds = (
        (current_range.get("lower"), current_range.get("upper"))
        if current_range is not None
        else None
    )
    applied_bounds = (
        (applied_range.get("lower"), applied_range.get("upper"))
        if applied_range is not None
        else None
    )
    return (
        current_bounds != applied_bounds
        or _exclusion_windows_signature(current_exclusions)
        != _exclusion_windows_signature(applied_exclusions)
        or _exclusion_windows_signature(current_corrections or [])
        != _exclusion_windows_signature(applied_corrections or [])
    )


def selected_check_variables(selected: str | list[str] | None) -> list[str]:
    """Normalize selected variables for the shared L2 check editor."""
    selected_variables = (
        [selected] if isinstance(selected, str) else selected or []
    )
    return sorted(set(selected_variables))


def range_draft_changes(
    drafts: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, float] | None]:
    changes: dict[str, dict[str, float] | None] = {}
    for variable, draft in drafts.items():
        if draft["use_default"]:
            changes[variable] = None
            continue
        lower = draft.get("lower")
        upper = draft.get("upper")
        if lower is None or upper is None:
            raise ValueError(f"Enter both range bounds for {variable}")
        changes[variable] = {
            "lower": float(lower),
            "upper": float(upper),
        }
    return changes


def dependency_draft_changes(
    drafts: Mapping[str, Mapping[str, Any]],
) -> dict[str, list[str] | None]:
    changes: dict[str, list[str] | None] = {}
    for variable, draft in drafts.items():
        if draft.get("use_default"):
            changes[variable] = None
            continue
        dependencies = draft.get("dependencies")
        if not isinstance(dependencies, list) or not dependencies:
            raise ValueError(
                f"{variable}: select at least one dependency or restore defaults"
            )
        changes[variable] = dependencies
    return changes


def effective_dependency_checks(
    variable: str,
    resolved_config: Mapping[str, Mapping[str, Any]],
    overrides: Mapping[str, Any],
    drafts: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Return site edits or the currently resolved default dependencies."""
    info = (
        resolved_config.get(variable, {})
        .get("fields", {})
        .get("dependency_check", {})
    )
    draft = drafts.get(variable)
    if draft is not None:
        value = (
            info.get("default_value")
            if draft.get("use_default")
            else draft.get("dependencies")
        )
    else:
        site_value = (overrides.get(variable) or {}).get("dependency_check")
        value = (
            site_value
            if site_value is not None
            else info.get("value")
        )
    return list(value or [])


def dependency_settings_differ(
    current: Sequence[str], applied: Sequence[str]
) -> bool:
    """Compare dependency sets; list order does not change check behavior."""
    return set(current) != set(applied)


def range_draft_has_bounds(draft: Mapping[str, Any]) -> bool:
    """Return whether an edit draft contains both numeric bounds."""
    return draft.get("lower") is not None and draft.get("upper") is not None


def needs_range_chart_refresh(
    chart_has_range_graphics: bool,
    bounds: dict[str, float] | None,
) -> bool:
    """Return whether a newly valid range needs graphics installed."""
    return not chart_has_range_graphics and bounds is not None


def splitter_toggle_state(
    value: float | None, expanded_size: int, limits: tuple[int, int]
) -> tuple[int, list[int]]:
    """Return the next splitter value and limits for collapse/restore."""
    collapsed = value is not None and value < 1
    if collapsed:
        return expanded_size, [limits[0], limits[1]]
    return 0, [0, limits[1]]


def _float_bounds(value: Mapping[str, Any] | None) -> dict[str, float] | None:
    """Normalize a range-check mapping to finite float bounds."""
    if value is None:
        return None
    lower = value.get("lower")
    upper = value.get("upper")
    if lower is None or upper is None:
        return None
    try:
        lower_f = float(lower)
        upper_f = float(upper)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(lower_f) or not np.isfinite(upper_f) or lower_f >= upper_f:
        return None
    return {"lower": lower_f, "upper": upper_f}


def effective_range_bounds(
    variable: str,
    resolved_config: dict[str, dict[str, Any]],
    overrides: dict[str, Any],
    range_drafts: Mapping[str, Mapping[str, Any]],
) -> dict[str, float] | None:
    """Return the range check that is currently effective for the variable."""
    fields = resolved_config.get(variable, {}).get("fields", {})
    range_info = fields.get("range_check")
    draft = range_drafts.get(variable)
    if draft is not None:
        if draft.get("use_default"):
            default = range_info.get("default_value") if range_info else None
            return _float_bounds(default)
        draft_lower = draft.get("lower")
        draft_upper = draft.get("upper")
        if draft_lower is None or draft_upper is None:
            return None
        return _float_bounds({"lower": draft_lower, "upper": draft_upper})
    current = range_info["value"] if range_info else None
    if current is not None:
        return _float_bounds(current)
    site_range = (overrides.get(variable) or {}).get("range_check")
    return _float_bounds(site_range)


def graph_range_bounds(
    variable: str,
    applied_ranges: Mapping[str, Mapping[str, Any]] | None,
    range_drafts: Mapping[str, Mapping[str, Any]],
    resolved_config: dict[str, dict[str, Any]],
    overrides: dict[str, Any],
) -> dict[str, float] | None:
    """Return an edit preview or the range applied to the loaded dataset."""
    draft = range_drafts.get(variable)
    if draft is not None:
        return effective_range_bounds(
            variable, resolved_config, overrides, range_drafts
        )
    if applied_ranges is None:
        return None
    return _float_bounds(applied_ranges.get(variable))


def drag_edit_bounds(
    variable: str,
    graph_bounds: dict[str, float] | None,
    resolved_config: dict[str, dict[str, Any]],
    overrides: dict[str, Any],
    range_drafts: Mapping[str, Mapping[str, Any]],
) -> dict[str, float] | None:
    """Return configured edit bounds, falling back to the visible graph bounds."""
    return effective_range_bounds(
        variable, resolved_config, overrides, range_drafts
    ) or graph_bounds


def dragged_range_draft(
    bound: str,
    value: float,
    edit_bounds: dict[str, float],
) -> dict[str, float]:
    """Build a draft from a drag while preserving the untouched edit bound."""
    if bound not in {"lower", "upper"}:
        raise ValueError(f"Unsupported range bound: {bound}")
    draft = dict(edit_bounds)
    draft[bound] = round(float(value), 2)
    lower = draft["lower"]
    upper = draft["upper"]
    if not np.isfinite(lower) or not np.isfinite(upper) or lower >= upper:
        raise ValueError("Range lower bound must be less than the upper bound")
    return draft
