"""NiceGUI demo: L2 time-series viewer for fluxcore.

Run from the project root:

    python -m fluxui

or, after installing the package:

    fluxui

The UI talks to a FluxProvider only; it does not load fluxcore processing
functions or TERN pipeline code directly.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from copy import deepcopy
from datetime import date, datetime
from typing import Any, Literal, NotRequired, TypedDict, cast

import numpy as np
import pandas as pd
import xarray as xr
from nicegui import ui

from .provider import AppliedQCSummary, AppliedQCSummaryProvider, FluxProvider

FALLBACK_GOOD_CODES = (0, 10)
CHECK_LABELS = {
    "range_check": "Range check",
    "exclude_dates": "Date exclusions",
    "flag_check": "Flag check",
    "dependency_check": "Dependency check",
    "mad_filter": "MAD filter",
}
SILVER = "#C4BBAF"
TAUPE = "#A5978B"
MAUVE_BARK = "#5C4742"
TERRACOTTA_CLAY = "#8D5B4C"
ESPRESSO = "#5A2A27"
EUCALYPTUS = "#7C5151"
RANGE_GREEN = "#5E8C61"


class _XAxisOptions(TypedDict):
    type: Literal["time"]
    axisLabel: dict[str, str]


class _YAxisOptions(TypedDict):
    type: Literal["value"]
    name: str
    scale: bool
    nameLocation: str
    nameGap: int
    axisLine: dict[str, bool]
    axisLabel: dict[str, str]
    min: NotRequired[float]
    max: NotRequired[float]


class _LineSeries(TypedDict):
    name: str
    type: Literal["line"]
    showSymbol: bool
    sampling: str
    connectNulls: bool
    lineStyle: dict[str, float | str]
    itemStyle: dict[str, str]
    data: list[list[str | float | None]]


class _ScatterSeries(TypedDict):
    name: str
    type: Literal["scatter"]
    symbolSize: int
    itemStyle: dict[str, str]
    data: list[list[str | float]]


class ChartOptions(TypedDict):
    animation: bool
    tooltip: dict[str, str | dict[str, str]]
    legend: dict[str, str | int | list[str]]
    grid: dict[str, int]
    xAxis: _XAxisOptions
    yAxis: _YAxisOptions
    dataZoom: list[dict[str, Any]]
    series: list[_LineSeries | _ScatterSeries]
    graphic: NotRequired[list[dict[str, Any]]]


def variable_metadata(ds: xr.Dataset) -> dict[str, dict[str, Any]]:
    """Describe each non-flag data variable from the dataset attributes."""
    meta: dict[str, dict[str, Any]] = {}
    for name in map(str, ds.data_vars):
        if name.endswith("_QCFlag") or name == "crs":
            continue
        attrs = ds[name].attrs
        meta[name] = {
            "name": name,
            "long_name": attrs.get("long_name", name),
            "units": attrs.get("units", ""),
            "flag_variable": f"{name}_QCFlag" if f"{name}_QCFlag" in ds else None,
        }
    return meta


def variable_options(meta: dict[str, dict[str, Any]]) -> dict[str, str]:
    return {
        name: f"{name} — {item['long_name']} ({item['units']})"
        for name, item in sorted(meta.items())
    }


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
    config: dict[str, Any], drafts: dict[str, dict[str, Any]]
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


def _update_date_windows(
    config: dict[str, Any],
    changes: dict[str, list[dict[str, Any]]],
    field: str,
    entry_label: str,
) -> dict[str, Any]:
    """Update date-window entries without disturbing other variable checks."""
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
    changes: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Update site exclusion windows without disturbing other variable checks."""
    return _update_date_windows(config, changes, "exclude_dates", "exclusion window")


def update_absolute_corrections(
    config: dict[str, Any],
    changes: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Update absolute-correction windows without disturbing other checks."""
    return _update_date_windows(
        config, changes, "absolute", "absolute correction window"
    )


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


def _date_windows_signature(
    windows: list[dict[str, Any]],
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
    current_range: dict[str, Any] | None,
    current_exclusions: list[dict[str, Any]],
    applied_range: dict[str, Any] | None,
    applied_exclusions: list[dict[str, Any]],
    current_corrections: list[dict[str, Any]] | None = None,
    applied_corrections: list[dict[str, Any]] | None = None,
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
        or _date_windows_signature(current_exclusions)
        != _date_windows_signature(applied_exclusions)
        or _date_windows_signature(current_corrections or [])
        != _date_windows_signature(applied_corrections or [])
    )


def add_help_button(
    title: str,
    description: str,
    tooltip_text: str | None = None,
) -> None:
    """Render a focusable help icon with a tooltip and touch-friendly dialog."""
    with ui.dialog() as dialog, ui.card():
        ui.label(title).classes("font-semibold")
        ui.label(description).classes("whitespace-pre-line")
        ui.button("Close", on_click=dialog.close)

    button = ui.button(icon="info_outline").props("flat round dense").style(
        f"color: {TERRACOTTA_CLAY} !important;"
    )
    button.props(f'aria-label="{title} help"')
    button.tooltip(tooltip_text or description)
    button.on_click(dialog.open)


def add_action_button(icon: str, label: str) -> Any:
    """Render a compact, accessible icon button for a check-row action."""
    button = (
        ui.button(icon=icon)
        .props("flat round dense")
        .style(
            f"justify-self: start; color: {TERRACOTTA_CLAY} !important;"
        )
    )
    button.props(f'aria-label="{label}"')
    button.tooltip(label)
    return button


def selected_check_variables(selected: str | list[str] | None) -> list[str]:
    """Normalize selected variables for the shared L2 check editor."""
    selected_variables = (
        [selected] if isinstance(selected, str) else selected or []
    )
    return sorted(set(selected_variables))


def range_draft_changes(
    drafts: dict[str, dict[str, Any]],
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


def range_draft_has_bounds(draft: dict[str, Any]) -> bool:
    """Return whether an edit draft contains both numeric bounds."""
    return draft.get("lower") is not None and draft.get("upper") is not None


def needs_range_chart_refresh(
    chart_has_range_graphics: bool,
    bounds: dict[str, float] | None,
) -> bool:
    """Return whether a newly valid range needs graphics installed."""
    return not chart_has_range_graphics and bounds is not None


def _select_date_range(ds: xr.Dataset, start: str, end: str) -> xr.Dataset:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end) + pd.Timedelta(days=1)
    times = pd.DatetimeIndex(ds["time"].to_numpy())
    return ds.isel(time=(times >= start_ts) & (times < end_ts))


def _flag_codes_from_attrs(flag: xr.DataArray) -> dict[str, int] | None:
    """Return the name-to-code map declared on a QC flag variable."""
    values = flag.attrs.get("flag_values")
    meanings = flag.attrs.get("flag_meanings")
    if not isinstance(meanings, str) or not isinstance(
        values, (list, tuple, np.ndarray)
    ):
        return None
    names = meanings.split()
    try:
        if len(names) != len(values):
            return None
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, np.integer))
            for value in values
        ):
            return None
        return {name: int(value) for name, value in zip(names, values, strict=True)}
    except TypeError:
        return None


def _qc_code_map(
    flag: xr.DataArray | None, applied: AppliedQCSummary | None
) -> dict[str, int]:
    """Return declared flag codes, filled in by the provider summary."""
    codes: dict[str, int] = {}
    if flag is not None:
        declared = _flag_codes_from_attrs(flag)
        if declared is not None:
            codes.update(declared)
    if applied is not None:
        for name, code in applied["flag_codes"].items():
            codes.setdefault(name, code)
    return codes


def _good_codes(codes: dict[str, int]) -> tuple[int, ...]:
    """Return usable QC codes, preferring the dataset's corrected code."""
    corrected = codes.get("corrected")
    if corrected is not None:
        return (codes.get("good", 0), corrected)
    return FALLBACK_GOOD_CODES


def splitter_toggle_state(
    value: float | None, expanded_size: int, limits: tuple[int, int]
) -> tuple[int, list[int]]:
    """Return the next splitter value and limits for collapse/restore."""
    collapsed = value is not None and value < 1
    if collapsed:
        return expanded_size, [limits[0], limits[1]]
    return 0, [0, limits[1]]


def _float_bounds(value: dict[str, Any] | None) -> dict[str, float] | None:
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
    range_drafts: dict[str, dict[str, Any]],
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
    applied_ranges: dict[str, dict[str, Any]] | None,
    range_drafts: dict[str, dict[str, Any]],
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
    range_drafts: dict[str, dict[str, Any]],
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


def _range_graphic_elements(variable: str) -> list[dict[str, Any]]:
    """Build draggable green lower/upper bound lines for the chart."""
    elements: list[dict[str, Any]] = []
    for bound_name, label in (("lower", "Lower bound"), ("upper", "Upper bound")):
        elements.append(
            {
                "id": f"range-{bound_name}",
                "type": "group",
                "draggable": "vertical",
                "left": 0,
                "top": "50%",
                "bounding": "raw",
                "cursor": "ns-resize",
                "z": 5,
                "tooltip": {"show": True, "formatter": label},
                "children": [
                    # An almost-transparent 12 px hit target keeps thin lines draggable.
                    {
                        "id": f"range-{bound_name}-hit",
                        "type": "rect",
                        "shape": {"x": 0, "y": -6, "width": 1, "height": 12},
                        "style": {"fill": "rgba(94, 140, 97, 0.001)"},
                        "z2": 20,
                    },
                    {
                        "id": f"range-{bound_name}-line",
                        "type": "line",
                        "shape": {"x1": 0, "y1": 0, "x2": 1, "y2": 0},
                        "style": {
                            "stroke": RANGE_GREEN,
                            "lineWidth": 1.5,
                            "lineDash": [6, 4],
                        },
                        "z2": 20,
                    },
                ],
                ":ondragstart": (
                    "function () { const chartId = this.__fluxuiRangeChartId; "
                    "if (chartId !== window.__fluxuiRangeChartId) return; "
                    "window.__fluxuiRangeDragging = true; "
                    "window.__fluxuiRangeCancelExpansion?.(); }"
                ),
                ":ondrag": (
                    "function (event) { const chartId = this.__fluxuiRangeChartId; "
                    "const chart = window.__fluxuiRangeChart; "
                    "if (chartId === window.__fluxuiRangeChartId && chart) { "
                    "window.__fluxuiRangeDragValue = Math.round("
                    "chart.convertFromPixel({yAxisIndex: 0}, this.y) "
                    "* 100) / 100; window.__fluxuiRangeExpand?.("
                    f"chart, '{bound_name}', this, "
                    "window.__fluxuiRangeDragValue, event.offsetY); } }"
                ),
                ":ondragend": (
                    "function () { const id = this.__fluxuiRangeChartId; "
                    "const chart = window.__fluxuiRangeChart; "
                    "if (id !== window.__fluxuiRangeChartId || !chart) return; "
                    "const value = Math.round("
                    "Number(chart.convertFromPixel({yAxisIndex: 0}, this.y)) "
                    "* 100) / 100; window.__fluxuiRangeDragValue = value; "
                    f"window.__fluxuiRangeBounds['{bound_name}'] = value; "
                    "window.__fluxuiRangeDragging = false; "
                    "window.__fluxuiRangeCancelExpansion?.(); "
                    f"if (id != null) getElement(id).$emit('range_drag', "
                    f"{{name: '{bound_name}', value: value, variable: "
                    f"{json.dumps(variable)}, chart_id: id}}); }}"
                ),
            }
        )
    return elements


def range_drag_javascript(
    chart_id: int,
    bounds: dict[str, float],
    data_bounds: tuple[float, float] | None,
    visible: bool = True,
) -> str:
    """Position the draggable range lines and keep them aligned on resize."""
    return f"""
    (() => {{
      const id = {chart_id};
      const lower = {float(bounds["lower"])};
      const upper = {float(bounds["upper"])};
      window.__fluxuiRangeInstallToken =
        (window.__fluxuiRangeInstallToken || 0) + 1;
      // Invalidate stale installers while retaining only the latest pre-mount edits.
      const installToken = window.__fluxuiRangeInstallToken;
      let attempts = 0;
      window.__fluxuiRangeCancelExpansion?.();
      window.__fluxuiRangeObserver?.disconnect();
      window.__fluxuiRangePending ||= {{}};
      const install = () => {{
        if (window.__fluxuiRangeInstallToken !== installToken) return;
        if (++attempts > 40) return;
        const comp = getElement(id);
        const html = getHtmlElement(id);
        if (!html || !comp?.chart) {{
          setTimeout(install, 50);
          return;
        }}
        if (window.__fluxuiRangeInstallToken !== installToken) return;
        const chart = comp.chart;
        const pending = window.__fluxuiRangePending[id] || {{}};
        const initialBounds = pending.bounds || {{lower: lower, upper: upper}};
        const initialDataBounds =
          pending.dataBounds !== undefined
            ? pending.dataBounds
            : {(
                f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
                if data_bounds is not None
                else "null"
            )};
        const initialVisible =
          pending.visible !== undefined ? pending.visible : {str(visible).lower()};
        window.__fluxuiRangeChart = chart;
        window.__fluxuiRangeChartId = id;
        window.__fluxuiRangeBounds = initialBounds;
        window.__fluxuiRangeDataBounds = initialDataBounds;
        window.__fluxuiRangeVisible = initialVisible;
        delete window.__fluxuiRangePending[id];
        window.__fluxuiRangeDragging = false;
        window.__fluxuiRangeGroups = {{}};
        window.__fluxuiRangeWidth = null;
        window.__fluxuiRangeExpansion = {{
          frame: null,
          timer: null,
          direction: null,
          lastUpdate: 0
        }};
        window.__fluxuiRangeCancelExpansion = () => {{
          const expansion = window.__fluxuiRangeExpansion;
          if (expansion.frame !== null) cancelAnimationFrame(expansion.frame);
          if (expansion.timer !== null) clearTimeout(expansion.timer);
          expansion.frame = null;
          expansion.timer = null;
          expansion.direction = null;
        }};
        window.__fluxuiRangeExpand = (
          activeChart, boundName, group, value, pointerY
        ) => {{
          if (activeChart !== chart) return;
          const state = window.__fluxuiRangeExpansion;
          state.boundName = boundName;
          state.group = group;
          state.value = value;
          state.pointerY = pointerY;
          if (state.frame !== null) return;
          window.__fluxuiRangeExpansion.frame = requestAnimationFrame(() => {{
            state.frame = null;
            const now = performance.now();
            // Cap edge-expansion redraws independently of pointer event frequency.
            if (now - state.lastUpdate < 100) return;
            const axis = chart.getOption().yAxis[0];
            let min = Number(axis.min);
            let max = Number(axis.max);
            if (!Number.isFinite(min) || !Number.isFinite(max)) return;
            const top = chart.convertToPixel({{yAxisIndex: 0}}, max);
            const bottom = chart.convertToPixel({{yAxisIndex: 0}}, min);
            const span = max - min;
            let anchorY = pointerY;
            if (pointerY < top) {{
              state.direction = 'upper';
              max += span * 0.01;
              anchorY = top;
            }} else if (pointerY > bottom) {{
              state.direction = 'lower';
              min -= span * 0.01;
              anchorY = bottom;
            }} else {{
              state.direction = null;
              if (state.timer !== null) {{
                clearTimeout(state.timer);
                state.timer = null;
              }}
              const pointerValue =
                min + ((bottom - pointerY) / (bottom - top)) * (max - min);
              window.__fluxuiRangeBounds[boundName] =
                Math.round(pointerValue * 100) / 100;
              chart.setOption({{
                graphic: [{{
                  elements: [{{
                    id: `range-${{boundName}}`,
                    top: pointerY
                  }}]
                }}]
              }});
              return;
            }}
            // Keep the dragged value at its pointer/edge pixel while the axis moves.
            const height = bottom - top;
            const newValue =
              min + ((bottom - anchorY) / height) * (max - min);
            window.__fluxuiRangeBounds[boundName] =
              Math.round(newValue * 100) / 100;
            window.__fluxuiRangeDragValue =
              window.__fluxuiRangeBounds[boundName];
            const yFor = rangeValue =>
              bottom - ((rangeValue - min) / (max - min)) * height;
            const draggedLine = `range-${{boundName}}`;
            const otherLine =
              boundName === 'lower' ? 'range-upper' : 'range-lower';
            const otherValue =
              boundName === 'lower'
                ? window.__fluxuiRangeBounds.upper
                : window.__fluxuiRangeBounds.lower;
            chart.setOption({{
              yAxis: {{min: min, max: max}},
              graphic: [{{
                elements: [
                  {{id: draggedLine, top: anchorY}},
                  {{id: otherLine, top: yFor(otherValue)}}
                ]
              }}]
            }});
            state.lastUpdate = now;
            if (
              state.timer === null
              && window.__fluxuiRangeDragging
              && state.direction !== null
            ) {{
              state.timer = setTimeout(() => {{
                state.timer = null;
                window.__fluxuiRangeExpand?.(
                  chart,
                  state.boundName,
                  state.group,
                  state.value,
                  state.pointerY
                );
              }}, 100);
            }}
          }});
        }};
        const syncVisibility = () => {{
          // Store rendered groups because option objects are replaced on merge.
          const zr = chart.getZr();
          if (!zr) return;
          const groups = window.__fluxuiRangeGroups;
          for (const name of ['range-lower', 'range-upper']) {{
            if (!groups[name]) {{
              groups[name] = zr.storage.getDisplayList().find(
                element => element.parent?.id === name
              )?.parent;
            }}
            const group = groups[name];
            if (group) {{
              group.__fluxuiRangeChartId = id;
              window.__fluxuiRangeVisible ? group.show() : group.hide();
            }}
          }}
        }};
        const apply = () => {{
          if (window.__fluxuiRangeDragging) return;
          if (window.__fluxuiRangeChart !== chart || chart.isDisposed()) return;
          const bounds = window.__fluxuiRangeBounds;
          const yLower = chart.convertToPixel({{yAxisIndex: 0}}, bounds.lower);
          const yUpper = chart.convertToPixel({{yAxisIndex: 0}}, bounds.upper);
          const grid = chart.getModel()
            .getComponent('grid')
            .coordinateSystem
            .getRect();
          const zr = chart.getZr();
          if (!zr) return;
          const displayList = zr.storage.getDisplayList();
          const groupY = name => displayList.find(
            element => element.parent?.id === name
          )?.parent?.y;
          if (
            Math.abs(groupY('range-lower') - yLower) < 0.01
            && Math.abs(groupY('range-upper') - yUpper) < 0.01
            && window.__fluxuiRangeWidth === grid.width
          ) return;
          // Graphics are sized to the grid, not the full canvas or a magic width.
          window.__fluxuiRangeWidth = grid.width;
          chart.setOption({{
            graphic: [{{
              elements: [
                {{
                  id: 'range-lower',
                  left: grid.x,
                  top: yLower,
                  children: [
                    {{
                      id: 'range-lower-hit',
                      shape: {{width: grid.width}}
                    }},
                    {{
                      id: 'range-lower-line',
                      shape: {{x2: grid.width}}
                    }}
                  ],
                  invisible: !window.__fluxuiRangeVisible
                }},
                {{
                  id: 'range-upper',
                  left: grid.x,
                  top: yUpper,
                  children: [
                    {{
                      id: 'range-upper-hit',
                      shape: {{width: grid.width}}
                    }},
                    {{
                      id: 'range-upper-line',
                      shape: {{x2: grid.width}}
                    }}
                  ],
                  invisible: !window.__fluxuiRangeVisible
                }}
              ]
            }}]
          }});
          syncVisibility();
        }};
        chart.on('finished', () => {{
          apply();
          syncVisibility();
        }});
        apply();
        syncVisibility();
        window.__fluxuiRangeObserver?.disconnect();
        window.__fluxuiRangeObserver = new ResizeObserver(apply);
        window.__fluxuiRangeObserver.observe(comp.$el);
      }};
      install();
    }})();
    """


def range_line_position_javascript(
    chart_id: int,
    bound_name: str,
    value: float,
    bounds: dict[str, float],
    data_bounds: tuple[float, float] | None = None,
    visible: bool = True,
) -> str:
    """Place one range line without rebuilding the chart series."""
    if bound_name not in {"lower", "upper"}:
        raise ValueError(f"Unsupported range bound: {bound_name}")
    return f"""
    (() => {{
      window.__fluxuiRangePending ||= {{}};
      const pending = window.__fluxuiRangePending[{chart_id}] || {{}};
      pending.bounds = {{
        lower: {float(bounds["lower"])},
        upper: {float(bounds["upper"])}
      }};
      pending.dataBounds = {(
          f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
          if data_bounds is not None
          else "window.__fluxuiRangeDataBounds || null"
      )};
      pending.visible = {str(visible).lower()};
      window.__fluxuiRangePending[{chart_id}] = pending;
      const comp = getElement({chart_id});
      const chart = comp?.chart;
      if (!chart || window.__fluxuiRangeChart !== chart) return;
      delete window.__fluxuiRangePending[{chart_id}];
      const value = {float(value)};
      window.__fluxuiRangeBounds['{bound_name}'] = value;
      window.__fluxuiRangeBounds.lower = {float(bounds["lower"])};
      window.__fluxuiRangeBounds.upper = {float(bounds["upper"])};
      const dataBounds = {(
          f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
          if data_bounds is not None
          else "window.__fluxuiRangeDataBounds"
      )};
      const values = [
        ...(dataBounds || []),
        ...({str(visible).lower()} ? [
          window.__fluxuiRangeBounds.lower,
          window.__fluxuiRangeBounds.upper
        ] : [])
      ];
      if (values.length === 0) {{
        chart.setOption({{yAxis: {{min: null, max: null}}}});
      }} else {{
        const dataMin = Math.min(...values);
        const dataMax = Math.max(...values);
        let padding = (dataMax - dataMin) * 0.05;
        if (padding === 0) padding = Math.max(Math.abs(dataMin) * 0.05, 1);
        chart.setOption({{
          yAxis: {{
            min: dataMin - padding,
            max: dataMax + padding
          }}
        }});
      }}
    }})();
    """


def range_visibility_javascript(
    chart_id: int,
    visible: bool,
    data_bounds: tuple[float, float] | None,
    range_bounds: dict[str, float] | None,
) -> str:
    """Show or hide both range lines without changing the plotted data."""
    serialized_range = (
        json.dumps(range_bounds) if range_bounds is not None else "null"
    )
    all_bounds = list(data_bounds or ())
    if visible and range_bounds is not None:
        all_bounds.extend((range_bounds["lower"], range_bounds["upper"]))
    axis_option = "{min: null, max: null}"
    if all_bounds:
        data_min = min(all_bounds)
        data_max = max(all_bounds)
        padding = (data_max - data_min) * 0.05
        if padding == 0:
            padding = max(abs(data_min) * 0.05, 1.0)
        axis_option = (
            f"{{min: {float(data_min - padding)}, "
            f"max: {float(data_max + padding)}}}"
        )
    return f"""
    (() => {{
      window.__fluxuiRangePending ||= {{}};
      const pending = window.__fluxuiRangePending[{chart_id}] || {{}};
      pending.visible = {str(visible).lower()};
      pending.dataBounds = {(
          f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
          if data_bounds is not None
          else "null"
      )};
      if ({serialized_range}) {{
        pending.bounds = {serialized_range};
      }}
      window.__fluxuiRangePending[{chart_id}] = pending;
      const chart = getElement({chart_id})?.chart;
      if (!chart || window.__fluxuiRangeChart !== chart) return;
      delete window.__fluxuiRangePending[{chart_id}];
      window.__fluxuiRangeVisible = {str(visible).lower()};
      chart.setOption({{yAxis: {axis_option}}});
      for (const group of Object.values(window.__fluxuiRangeGroups || {{}})) {{
        window.__fluxuiRangeVisible ? group.show() : group.hide();
      }}
    }})();
    """


def chart_data_bounds(
    l2: xr.Dataset,
    l1: xr.Dataset | None,
    names: list[str],
    start: str,
    end: str,
    show_flagged: bool,
    *,
    applied: AppliedQCSummary | None = None,
) -> tuple[float, float] | None:
    """Return finite selected-series bounds without range-check values."""
    finite: list[float] = []
    l2_sub = _select_date_range(l2, start, end)
    l1_sub = _select_date_range(l1, start, end) if l1 is not None else None

    for name in names:
        values = np.asarray(l2_sub[name].to_numpy(), dtype=float)
        usable = values[np.isfinite(values)]
        if usable.size:
            finite.extend((float(usable.min()), float(usable.max())))

        flag_name = f"{name}_QCFlag"
        if (
            not show_flagged
            or l1_sub is None
            or name not in l1_sub
            or flag_name not in l2_sub
        ):
            continue
        flag_da = l2_sub[flag_name]
        flags = np.asarray(flag_da.to_numpy(), dtype=int)
        rejected = ~np.isin(flags, _good_codes(_qc_code_map(flag_da, applied)))
        aligned_l1 = l1_sub[name].reindex(time=l2_sub["time"])
        overlay = np.asarray(aligned_l1.to_numpy(), dtype=float)[rejected]
        usable_overlay = overlay[np.isfinite(overlay)]
        if usable_overlay.size:
            finite.extend(
                (float(usable_overlay.min()), float(usable_overlay.max()))
            )

    return (min(finite), max(finite)) if finite else None


def build_chart_options(
    l2: xr.Dataset,
    l1: xr.Dataset | None,
    meta: dict[str, dict[str, Any]],
    names: list[str],
    start: str,
    end: str,
    show_flagged: bool,
    *,
    applied: AppliedQCSummary | None = None,
    range_bounds: dict[str, float] | None = None,
    range_visible: bool = True,
) -> ChartOptions:
    """Build ECharts options for the selected variables and date range."""
    if applied is not None and l2.attrs.get("qc_summary_id") != applied["dataset_id"]:
        applied = None
    l2_sub = _select_date_range(l2, start, end)
    l1_sub = _select_date_range(l1, start, end) if l1 is not None else None

    times = pd.DatetimeIndex(l2_sub["time"].to_numpy())

    series: list[_LineSeries | _ScatterSeries] = []
    legend: list[str] = []
    finite_min: list[float] = []
    finite_max: list[float] = []

    for name in names:
        item = meta[name]
        label = f"{name} ({item['units']})"
        values = np.asarray(l2_sub[name].to_numpy(), dtype=float)
        finite_values = values[np.isfinite(values)]
        if finite_values.size:
            finite_min.append(float(finite_values.min()))
            finite_max.append(float(finite_values.max()))
        data: list[list[str | float | None]] = [
            [times[i].isoformat(), None if np.isnan(values[i]) else float(values[i])]
            for i in range(values.size)
        ]
        series.append(
            {
                "name": label,
                "type": "line",
                "showSymbol": False,
                "sampling": "lttb",
                "connectNulls": False,
                "lineStyle": {"width": 1.5, "color": TERRACOTTA_CLAY},
                "itemStyle": {"color": TERRACOTTA_CLAY},
                "data": data,
            }
        )
        legend.append(label)

        flag_name = f"{name}_QCFlag"
        if (
            show_flagged
            and l1_sub is not None
            and name in l1_sub
            and flag_name in l2_sub
        ):
            flag_da = l2_sub[flag_name]
            flags = np.asarray(flag_da.to_numpy(), dtype=int)
            bad = ~np.isin(flags, _good_codes(_qc_code_map(flag_da, applied)))
            if bad.any():
                # Match flags to L1 values by timestamp, not array position.
                aligned_l1 = l1_sub[name].reindex(time=l2_sub["time"])
                l1_values = np.asarray(aligned_l1.to_numpy(), dtype=float)
                # Non-finite values cannot be plotted or used for axis limits.
                visible = bad & np.isfinite(l1_values)
                flagged_values = l1_values[visible]
                scatter: list[list[str | float]] = [
                    [times[i].isoformat(), float(l1_values[i])]
                    for i in range(times.size)
                    if visible[i]
                ]
                if scatter:
                    # Expand the L2 limits only for points shown in the overlay.
                    finite_min.append(float(flagged_values.min()))
                    finite_max.append(float(flagged_values.max()))
                    series.append(
                        {
                            "name": f"{name} (QC-flagged)",
                            "type": "scatter",
                            "symbolSize": 4,
                            "itemStyle": {"color": "#d32f2f"},
                            "data": scatter,
                        }
                    )

    if range_visible and range_bounds is not None:
        lower = float(range_bounds["lower"])
        upper = float(range_bounds["upper"])
        if np.isfinite(lower) and np.isfinite(upper):
            finite_min.append(lower)
            finite_max.append(upper)

    y_axis: _YAxisOptions = {
        "type": "value",
        "name": "Value",
        "scale": True,
        "nameLocation": "middle",
        "nameGap": 42,
        "axisLine": {"show": True},
        "axisLabel": {
            ":formatter": (
                "value => { const number = Number(value); "
                "if (!Number.isFinite(number)) return ''; "
                "return number === 0 ? '0' : "
                "Number(number.toFixed(2)).toString(); }"
            ),
        },
    }
    if finite_min and finite_max:
        data_min = min(finite_min)
        data_max = max(finite_max)
        padding = (data_max - data_min) * 0.05
        if padding == 0:
            padding = max(abs(data_min) * 0.05, 1.0)
        y_axis["min"] = data_min - padding
        y_axis["max"] = data_max + padding

    options: ChartOptions = {
        "animation": False,
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "cross"}},
        "legend": {"type": "scroll", "data": legend, "top": 0},
        "grid": {
            "left": 65,
            "right": 75,
            "top": 55,
            "bottom": 85,
        },
        "xAxis": {
            "type": "time",
            "axisLabel": {"formatter": "{yyyy}-{MM}-{dd}"},
        },
        "yAxis": y_axis,
        "dataZoom": [
            {
                "type": "inside",
                "start": 0,
                "end": 100,
                "filterMode": "none",
            },
            {
                "type": "slider",
                "start": 0,
                "end": 100,
                "filterMode": "none",
                "backgroundColor": SILVER,
                "borderColor": TAUPE,
                "fillerColor": "rgba(141, 91, 76, 0.22)",
                "handleStyle": {
                    "color": TERRACOTTA_CLAY,
                    "borderColor": ESPRESSO,
                },
                "moveHandleStyle": {"color": TERRACOTTA_CLAY},
                "selectedDataBackground": {
                    "lineStyle": {"color": TERRACOTTA_CLAY},
                    "areaStyle": {"color": "rgba(141, 91, 76, 0.14)"},
                },
            },
        ],
        "series": series,
    }
    if range_bounds is not None and names:
        options["graphic"] = [{"elements": _range_graphic_elements(names[0])}]
    return options


def _validate_applied_qc_summary(value: object) -> AppliedQCSummary | None:
    """Return a summary only when its checks and flag codes are consistent."""
    if not isinstance(value, dict):
        return None
    dataset_id = value.get("dataset_id")
    checks = value.get("checks")
    flag_codes = value.get("flag_codes")
    if (
        not isinstance(dataset_id, str)
        or not dataset_id
        or not isinstance(checks, dict)
        or not isinstance(flag_codes, dict)
        or any(
            not isinstance(key, str) or type(code) is not int
            for key, code in flag_codes.items()
        )
        or "missing" not in flag_codes
        or "corrected" not in flag_codes
        or 0 in flag_codes.values()
        or len(flag_codes) != len(set(flag_codes.values()))
        or any(
            not isinstance(variable, str)
            or not isinstance(names, list)
            or any(
                not isinstance(name, str)
                or name not in flag_codes
                or name in {"missing", "corrected"}
                for name in names
            )
            or len(names) != len(set(names))
            for variable, names in checks.items()
        )
    ):
        return None
    return cast(AppliedQCSummary, value)


def provider_applied_qc_summary(
    provider: FluxProvider, site: str
) -> AppliedQCSummary | None:
    """Return applied QC metadata, or None when unavailable or unsupported."""
    if not isinstance(provider, AppliedQCSummaryProvider):
        return None
    try:
        summary = provider.applied_qc_summary(site)
    except (OSError, ValueError, TypeError, KeyError):
        # Summary details are optional: malformed or unreadable metadata must
        # not prevent the dataset from loading.
        return None
    return _validate_applied_qc_summary(summary)


def build_qc_summary(
    l2: xr.Dataset,
    names: list[str],
    start: str,
    end: str,
    applied: AppliedQCSummary | None = None,
) -> tuple[dict[str, int], list[dict[str, int | str]]]:
    """Return record counts and final QC causes for the selected variables."""
    sub = _select_date_range(l2, start, end)
    record_counts: dict[str, int] = {}
    rows: list[dict[str, int | str]] = []
    if applied is not None and l2.attrs.get("qc_summary_id") != applied["dataset_id"]:
        applied = None

    def append_row(
        name: str, check: str, label: str, count: int | None, n_records: int
    ) -> None:
        rows.append(
            {
                "id": f"{name}:{check}",
                "variable": name,
                "check": f"{name}: {label}" if len(names) > 1 else label,
                "flagged": count if count is not None else "N/A",
                "flagged_pct": "N/A"
                if count is None
                else f"{100 * count / n_records:.1f}%"
                if n_records
                else "0%",
            }
        )

    for name in names:
        flag_name = f"{name}_QCFlag"
        flag_da = sub[flag_name] if flag_name in sub else None
        flags = (
            np.asarray(flag_da.to_numpy(), dtype=int) if flag_da is not None else None
        )
        n_records = flags.size if flags is not None else sub.sizes["time"]
        record_counts[name] = n_records

        codes = _qc_code_map(flag_da, applied)
        good_codes = _good_codes(codes)
        append_row(
            name,
            "total",
            "Total",
            int((~np.isin(flags, good_codes)).sum()) if flags is not None else None,
            n_records,
        )
        if applied is None:
            continue

        checks = applied["checks"].get(name, [])
        check_codes = [(check, codes.get(check)) for check in checks]
        for check, code in check_codes:
            count = (
                int((flags == code).sum())
                if flags is not None and code is not None
                else None
            )
            append_row(
                name,
                check,
                CHECK_LABELS.get(check, check.replace("_", " ").capitalize()),
                count,
                n_records,
            )
        if flags is not None:
            missing_code = codes.get("missing")
            if missing_code is not None:
                missing = int((flags == missing_code).sum())
                if missing:
                    append_row(name, "missing", "Missing", missing, n_records)
            attributed_codes = [*good_codes]
            if missing_code is not None:
                attributed_codes.append(missing_code)
            attributed_codes.extend(code for _, code in check_codes if code is not None)
            other = int((~np.isin(flags, attributed_codes)).sum())
            if other:
                append_row(name, "other", "Other QC flags", other, n_records)
    return record_counts, rows


def run(provider: FluxProvider, port: int = 8091, *, reload: bool = False) -> None:
    """Build the NiceGUI page and start the server."""

    @ui.page("/")
    def index() -> None:
        sites = provider.list_sites()
        if not sites:
            with ui.column().classes("p-6"):
                ui.label("No sites found").classes("text-xl text-red")
                ui.label(
                    "Set FLUXUI_CONFIG_ROOT to the site_configs clone "
                    "(the folder containing operational/*.yml)."
                ).classes("text-sm text-gray-500")
            return

        site = "Calperum" if "Calperum" in sites else sites[0]
        try:
            l2 = provider.open_dataset(site, "L2")
        except Exception as exc:  # noqa: BLE001 - show a readable page error
            with ui.column().classes("p-6"):
                ui.label(f"Could not load L2 data for {site}").classes(
                    "text-xl text-red"
                )
                ui.label(str(exc)).classes("text-sm text-gray-500")
            return

        try:
            l1 = provider.open_dataset(site, "L1")
        except Exception:  # noqa: BLE001 - L1 overlay is optional
            l1 = None

        meta = variable_metadata(l2)
        summary_supported = isinstance(provider, AppliedQCSummaryProvider)
        times = pd.to_datetime(l2["time"].values)
        min_date = times.min().date().isoformat()
        max_date = times.max().date().isoformat()
        default_start = (
            max(
                (times.max() - pd.Timedelta(days=365)).to_pydatetime(),
                times.min().to_pydatetime(),
            )
            .date()
            .isoformat()
        )
        default_var = "Fco2" if "Fco2" in meta else next(iter(variable_options(meta)))
        time_step = int(l2.attrs.get("time_step", 30))
        level = l2.attrs.get("processing_level", "L2")

        ui.add_head_html(
            """
            <style>
              :root {
                --q-primary: #8D5B4C !important;
              }
              html, body, #q-app, .q-layout {
                height: 100dvh;
                max-height: 100dvh;
                overflow: hidden !important;
                color: #111111;
                background: #ffffff;
              }
              .q-page-container {
                height: 100dvh !important;
                max-height: 100dvh !important;
                min-height: 0 !important;
                overflow: hidden !important;
                padding: 0 !important;
                padding-top: 64px !important;
              }
              .q-page {
                height: calc(100dvh - 64px) !important;
                max-height: calc(100dvh - 64px) !important;
                min-height: 0 !important;
                overflow: hidden !important;
                padding: 0 !important;
              }
              .nicegui-content {
                height: 100% !important;
                min-height: 0 !important;
                overflow: hidden !important;
                padding: 0 !important;
              }
              button.q-btn.fluxui-primary-button {
                background: #8D5B4C !important;
                color: #ffffff !important;
              }
              button.q-btn.fluxui-primary-button:hover {
                background: #5A2A27 !important;
              }
              .q-splitter__separator {
                color: #5C4742;
              }
              button.q-btn.bg-primary {
                background: #8D5B4C !important;
              }
              button.q-btn.text-primary {
                color: #8D5B4C !important;
              }
              .q-btn--outline .q-focus-helper,
              .q-btn--outline .q-btn__content {
                color: #8D5B4C;
              }
              .q-checkbox__inner--truthy,
              .q-checkbox__inner--indet {
                color: #8D5B4C;
              }
              input[type="date"]::-webkit-calendar-picker-indicator,
              input[type="datetime-local"]::-webkit-calendar-picker-indicator {
                filter: invert(39%) sepia(15%) saturate(1166%)
                  hue-rotate(328deg) brightness(91%) contrast(87%);
                cursor: pointer;
              }
              .q-table thead th {
                color: #5C4742;
                background: #C4BBAF !important;
              }
              .qc-summary-table .q-table th,
              .qc-summary-table .q-table td {
                padding: 3px 4px;
                font-size: 11px;
              }
              .qc-summary-table .q-table th:nth-child(1),
              .qc-summary-table .q-table td:nth-child(1) {
                width: 34%;
              }
              .qc-summary-table .q-table th,
              .qc-summary-table .q-table td:not(:first-child) {
                text-align: left;
                white-space: nowrap;
              }
              .qc-summary-table .q-table td:first-child {
                text-align: left !important;
              }
              .qc-summary-table .q-table th:first-child {
                text-align: left !important;
              }
              .compact-check-group {
                overflow: visible;
                position: relative;
                z-index: 0;
                isolation: isolate;
              }
              .compact-check-group
                > .q-expansion-item__container
                > .q-item {
                min-height: 36px;
                padding: 2px 12px;
                position: relative;
                background: color-mix(in srgb, #A5978B 43%, white);
                color: #5C4742;
              }
              .compact-check-group .q-item__label {
                max-width: 170px;
                overflow: hidden;
                white-space: nowrap;
                text-overflow: ellipsis;
              }
              .compact-check-group .q-item__label--caption {
                position: absolute;
                left: 228px;
                top: 50%;
                transform: translateY(-50%);
                max-width: none;
                overflow: visible;
                color: #5C4742;
                font-size: 12px;
                font-weight: 500;
                line-height: 20px;
              }
              .compact-check-group .q-field--dense .q-field__control,
              .compact-check-group .q-field--dense .q-field__marginal {
                height: 34px;
                min-height: 34px;
              }
              .compact-check-group .q-card {
                box-shadow: none;
                border: 0 !important;
                border-radius: 0 !important;
                width: calc(100% - 2px);
                margin: 0 1px;
                box-sizing: border-box;
                background: color-mix(in srgb, #C4BBAF 42%, white) !important;
                margin-left: 1px !important;
                margin-right: 1px !important;
              }
              .compact-check-group .q-card:nth-of-type(even) {
                background: color-mix(in srgb, #A5978B 14%, white) !important;
              }
              .compact-check-group .q-btn--round.q-btn--dense {
                width: 28px;
                min-width: 28px;
                height: 28px;
                min-height: 28px;
                padding: 0;
              }
              .compact-check-group .q-expansion-item__content {
                padding-top: 0 !important;
              }
              .compact-check-group .nicegui-expansion-content {
                padding: 0 !important;
                gap: 0 !important;
              }
              .compact-check-group .q-item__section--side:last-child {
                order: -1;
                padding-left: 0;
                padding-right: 8px;
                width: 32px;
                min-width: 32px;
              }
              .compact-check-group .q-card > .row:nth-child(2) {
                padding-left: 32px;
              }
              .compact-check-group .q-card > div:nth-child(2) {
                padding-left: 32px;
                min-width: 0;
                overflow: hidden;
                white-space: nowrap;
                text-overflow: ellipsis;
              }
              .compact-check-group .config-input .q-field__label {
                padding-bottom: 3px;
              }
            </style>
            """
        )

        with ui.header().classes("items-center justify-between").style(
            f"height: 64px; display: flex; align-items: center; "
            "padding-top: 0; padding-bottom: 0; "
            f"background: {ESPRESSO}; color: #ffffff;"
        ):
            with ui.column().classes("gap-0"):
                ui.label(f"{site} {level} time series").classes("text-2xl font-bold")
                ui.label(
                    f"{level} · {l2.sizes['time']} records · "
                    f"{min_date} → {max_date} · {time_step}-minute timestep"
                ).classes("text-sm text-white opacity-70")
            with ui.row().classes("items-center gap-3"):
                range_job_status = ui.label().classes(
                    "text-sm text-white opacity-80"
                )
                apply_ranges_button = ui.button("Save & Run").classes(
                    "fluxui-primary-button"
                ).style(
                    f"background: {TERRACOTTA_CLAY} !important; "
                    "color: #ffffff !important;"
                )

        # reverse=True makes the value control workspace.after (Config), so
        # zero hides Config and expands the graph rather than the other way around.
        workspace = ui.splitter(
            horizontal=True, reverse=True, value=250, limits=(250, 600)
        ).props("unit=px").classes("w-full h-full").style(
            "height: 100%; min-height: 0;"
        )
        with workspace.before:
            main_workspace = ui.splitter(
                value=310, limits=(310, 700)
            ).props("unit=px").classes("w-full h-full")
            with main_workspace.before:
                controls_pane = ui.column().classes(
                    "w-full h-full gap-0 border-r-2"
                ).style(
                    f"border-color: {TERRACOTTA_CLAY}; "
                    f"background: linear-gradient(180deg, #ffffff 0%, {SILVER} 180%); "
                    "min-width: 310px;"
                )
                with controls_pane:
                    with ui.row().classes(
                        "w-full items-center justify-between p-3 border-b"
                    ).style(f"background: {EUCALYPTUS}; color: #ffffff;"):
                        ui.label("Controls").classes("text-lg font-semibold")
                        controls_close_button = ui.button(icon="chevron_left").props(
                            "flat dense round"
                        ).style("color: #ffffff !important;").tooltip(
                            "Close controls"
                        )
                    with ui.column().classes(
                        "w-full flex-1 gap-3 overflow-y-auto py-3 pl-3 pr-4"
                    ).style("overflow-x: auto; min-width: 260px;"):
                        var_select = ui.select(
                            options=variable_options(meta),
                            value=default_var,
                            label="Variable",
                        ).classes("w-full")
                        ui.label("Date range").classes("text-sm text-gray-500")
                        with ui.row().classes("w-full no-wrap gap-2"):
                            with ui.input(
                                label="Start", value=default_start
                            ) as start_date:
                                with start_date.add_slot("append"):
                                    ui.icon("event").classes(
                                        "cursor-pointer"
                                    ).style(
                                        f"color: {TERRACOTTA_CLAY};"
                                    ).on("click", lambda: start_menu.open())
                                with ui.menu() as start_menu:
                                    ui.date().bind_value(start_date)
                            with ui.input(label="End", value=max_date) as end_date:
                                with end_date.add_slot("append"):
                                    ui.icon("event").classes(
                                        "cursor-pointer"
                                    ).style(
                                        f"color: {TERRACOTTA_CLAY};"
                                    ).on("click", lambda: end_menu.open())
                                with ui.menu() as end_menu:
                                    ui.date().bind_value(end_date)
                        show_flagged = ui.checkbox(
                            "Show QC-flagged values from L1", value=False
                        ).classes("text-sm")

                        ui.separator()
                        ui.label("QC summary for the selected range").classes(
                            "text-sm font-semibold"
                        )
                        summary_records = ui.label().classes("text-xs text-gray-600")
                        ui.label(
                            "Counts show the final recorded QC cause; "
                            "date exclusions are grouped."
                        ).classes("text-xs text-gray-600")
                        summary_status = ui.label().classes("text-xs text-gray-600")
                        summary_table = ui.table(
                            columns=[
                                {
                                    "name": "check",
                                    "label": "Check",
                                    "field": "check",
                                },
                                {
                                    "name": "flagged",
                                    "label": "Flagged",
                                    "field": "flagged",
                                },
                                {
                                    "name": "flagged_pct",
                                    "label": "%",
                                    "field": "flagged_pct",
                                },
                            ],
                            rows=[],
                            row_key="id",
                        ).props(
                            'table-header-class="bg-grey-2 text-grey-8" '
                            "dense flat"
                        ).classes("w-full text-xs qc-summary-table").style(
                            "max-width: 100%;"
                        )

            with main_workspace.after:
                with ui.column().classes(
                    "w-full h-full gap-0 min-w-0 bg-white relative"
                ):
                    plot_area = ui.column().classes(
                        "w-full flex-1 min-h-0 overflow-hidden"
                    )
                    ui.label("Time").classes(
                        "absolute z-10 text-xs text-gray-700"
                    ).style(
                        "right: 17px; bottom: 60px;"
                    )
                    controls_edge_tab = ui.button("Controls").props(
                        "dense flat unelevated no-caps"
                    ).classes("absolute z-10 rounded-r border-r-2").style(
                        "left: 0; top: 5px; height: 96px; width: 32px; "
                        f"background: {SILVER}; color: {MAUVE_BARK}; "
                        f"color: {MAUVE_BARK} !important; "
                        f"border-color: {MAUVE_BARK}; "
                        "writing-mode: vertical-rl; text-orientation: mixed;"
                    )
                    config_edge_tab = ui.button("Config").props(
                        "dense flat unelevated no-caps"
                    ).classes("absolute z-10 rounded-t border-t-2").style(
                        "left: 5px; bottom: 0; width: 96px; height: 32px; "
                        f"background: {SILVER}; color: {MAUVE_BARK}; "
                        f"color: {MAUVE_BARK} !important; "
                        f"border-color: {MAUVE_BARK};"
                    )

                    ui.icon("info_outline").classes(
                        "absolute z-10 top-2 left-3 cursor-help"
                    ).style(f"color: {TERRACOTTA_CLAY};").tooltip(
                        "Line series show L2 values (QC-flagged records are masked "
                        "to NaN). Red points, when enabled, show the pre-QC L1 "
                        "values that L2 rejected. Green dashed lines show the "
                        "range-check lower and upper bounds; drag them to adjust "
                        "the rule."
                    )

        with workspace.after:
            with ui.column().classes("w-full h-full gap-0 border-t-2").style(
                f"border-color: {TERRACOTTA_CLAY}; "
                f"background: linear-gradient(180deg, #ffffff 0%, {SILVER} 180%);"
            ):
                with ui.row().classes(
                    "w-full items-center justify-between gap-2 p-2"
                ).style(f"background: {EUCALYPTUS}; color: #ffffff;"):
                    with ui.row().classes("items-center gap-2"):
                        ui.label("Config").classes("text-lg font-semibold")
                    range_collapse_button = ui.button(icon="expand_more").props(
                        "flat dense round"
                    ).style("color: #ffffff !important;").tooltip(
                        "Collapse config pane"
                    )
                applied_status = ui.label().classes(
                    "text-sm text-gray-500 px-2"
                )
                checks_editor = ui.column().classes(
                    "w-full flex-1 min-h-0 overflow-x-auto overflow-y-hidden "
                    "gap-0 isolate"
                ).style("min-height: 0;")

        def toggle_left_pane() -> None:
            next_value, next_limits = splitter_toggle_state(
                main_workspace.value, 310, (310, 700)
            )
            controls_pane.style["min-width"] = (
                "310px" if next_value > 0 else "0"
            )
            main_workspace.props["limits"] = next_limits
            main_workspace.set_value(next_value)
            controls_edge_tab.set_visibility(next_value == 0)
            plot_area.classes(
                add="pl-8" if next_value == 0 else None,
                remove="pl-8" if next_value > 0 else None,
            )

        def toggle_bottom_pane() -> None:
            next_value, next_limits = splitter_toggle_state(
                workspace.value, 250, (250, 600)
            )
            collapsed = next_value == 250
            workspace.props["limits"] = next_limits
            workspace.set_value(next_value)
            config_edge_tab.set_visibility(not collapsed)
            plot_area.classes(
                add="pb-8" if next_value == 0 else None,
                remove="pb-8" if next_value > 0 else None,
            )

        controls_close_button.on_click(toggle_left_pane)
        controls_edge_tab.on_click(toggle_left_pane)
        config_edge_tab.on_click(toggle_bottom_pane)
        range_collapse_button.on_click(toggle_bottom_pane)
        controls_edge_tab.set_visibility(False)
        config_edge_tab.set_visibility(False)


        resolved_config = provider.resolved_l2_config(site)
        applied_ranges = provider.applied_range_checks(site)
        applied_exclusions = provider.applied_exclude_dates(site)
        applied_absolutes = provider.applied_absolute_corrections(site)
        applied_summary = provider_applied_qc_summary(provider, site)
        range_drafts: dict[str, dict[str, Any]] = {}
        exclusion_drafts: dict[str, list[dict[str, Any]]] = {}
        absolute_drafts: dict[str, list[dict[str, Any]]] = {}
        range_visibility: dict[str, bool] = {}
        chart_ref: dict[str, Any] = {}
        chart_has_range_graphics: dict[str, bool] = {}
        overrides = provider.load_l2_config(site)

        def render_checks(selected: str | list[str] | None) -> None:
            nonlocal overrides
            checks_editor.clear()
            if (
                applied_ranges is None
                or applied_exclusions is None
                or applied_absolutes is None
            ):
                applied_status.set_text(
                    "Some applied check details were not recorded for this "
                    "dataset. Run L2 to record them."
                )
                applied_status.set_visibility(True)
            else:
                applied_status.set_visibility(False)

            overrides = provider.load_l2_config(site)
            variables = selected_check_variables(selected)
            grid_style = (
                "min-width: max(100%, 1200px); display: grid; "
                "grid-template-columns: 72px 200px minmax(36rem, 1fr) 160px 100px; "
                "align-items: center; column-gap: 8px;"
            )

            def variable_settings_differ(variable: str) -> bool:
                if (
                    applied_ranges is None
                    or applied_exclusions is None
                    or applied_absolutes is None
                ):
                    return False

                fields = resolved_config.get(variable, {}).get("fields", {})
                range_info = fields.get("range_check")
                draft_range = range_drafts.get(variable)
                if draft_range is not None:
                    if draft_range["use_default"]:
                        current_range = (
                            range_info.get("default_value")
                            if range_info
                            else None
                        )
                    else:
                        current_range = {
                            "lower": draft_range.get("lower"),
                            "upper": draft_range.get("upper"),
                        }
                else:
                    current_range = range_info["value"] if range_info else None
                    if current_range is None:
                        current_range = (overrides.get(variable) or {}).get(
                            "range_check"
                        )
                range_enabled = (
                    draft_range.get("enabled", True)
                    if draft_range is not None
                    else (overrides.get(variable) or {}).get(
                        "range_check_enabled", True
                    )
                )
                if not range_enabled:
                    current_range = None

                draft_windows = exclusion_drafts.get(variable)
                if draft_windows is not None:
                    current_windows = draft_windows
                else:
                    current_windows = (
                        (overrides.get(variable) or {}).get("exclude_dates") or []
                    )

                draft_absolutes = absolute_drafts.get(variable)
                if draft_absolutes is not None:
                    current_absolutes = draft_absolutes
                else:
                    current_absolutes = (
                        (overrides.get(variable) or {}).get("absolute") or []
                    )
                return check_settings_differ(
                    current_range,
                    current_windows,
                    applied_ranges.get(variable),
                    applied_exclusions.get(variable, []),
                    current_corrections=current_absolutes,
                    applied_corrections=applied_absolutes.get(variable, []),
                )

            def render_range_row(
                variable: str,
                update_group_caption: Callable[[], None],
            ) -> None:
                fields = resolved_config.get(variable, {}).get("fields", {})
                range_info = fields.get("range_check")
                current = range_info["value"] if range_info else None
                default = range_info.get("default_value") if range_info else None
                applied = (applied_ranges or {}).get(variable)

                bounds = effective_range_bounds(
                    variable, resolved_config, overrides, range_drafts
                )
                draft = range_drafts.get(variable)
                if draft is not None:
                    use_default = draft["use_default"]
                    source = (
                        "default"
                        if use_default and default is not None
                        else "none"
                        if use_default
                        else "site"
                    )
                elif current is None:
                    source = "site" if bounds is not None else "none"
                    use_default = source != "site"
                else:
                    source = range_info["source"]
                    use_default = source != "site"
                initial = bounds

                if draft is not None:
                    source_label_text = (
                        "Site override (draft)"
                        if not use_default
                        else "Fluxcore default (draft)"
                        if default is not None
                        else "No range check (draft)"
                    )
                elif current is None:
                    source_label_text = (
                        "Site override" if source == "site" else "No range check"
                    )
                else:
                    source_label_text = (
                        "Site override" if source == "site" else "Fluxcore default"
                    )

                state: dict[str, Any] = {"use_default": use_default}
                enabled = (
                    draft.get("enabled", True)
                    if draft is not None
                    else (overrides.get(variable) or {}).get(
                        "range_check_enabled", True
                    )
                )
                range_help = (
                    "Flags values below the lower bound or above the "
                    "upper bound. Values equal to either bound are retained."
                )
                if applied_ranges is None:
                    range_help += (
                        "\n\nApplied range details were not recorded for "
                        "this dataset."
                    )
                elif applied is None:
                    range_help += (
                        "\n\nNo range check was applied to the loaded dataset."
                    )
                else:
                    range_help += (
                        "\n\nApplied to the loaded dataset: "
                        f"[{applied['lower']}, {applied['upper']}] "
                        f"({applied['source']})."
                    )
                with ui.card().classes("w-full px-2 py-1").style(
                    f"{grid_style} min-width: 0; width: 100%; "
                    "padding-left: 12px;"
                ):
                    enabled_checkbox = ui.checkbox(value=enabled).props(
                        f'aria-label="Enable range check for {variable}"'
                    )
                    enabled_checkbox.tooltip(
                        "Enable or disable this range check on the next L2 run."
                    )
                    with ui.row().classes("items-center no-wrap gap-1"):
                        ui.label("Range check").classes("text-sm whitespace-nowrap")
                        add_help_button(
                            "Range check",
                            range_help,
                            tooltip_text="Range check behavior and applied bounds",
                        )

                    with ui.row().classes("w-full items-center no-wrap gap-2"):
                        lower_input = ui.number(
                            label="Lower",
                            value=initial.get("lower") if initial else None,
                        ).props("dense step=0.01").classes("flex-1 config-input")
                        upper_input = ui.number(
                            label="Upper",
                            value=initial.get("upper") if initial else None,
                        ).props("dense step=0.01").classes("flex-1 config-input")
                    if source != "site":
                        lower_input.disable()
                        upper_input.disable()
                    source_label = ui.label(source_label_text).classes(
                        "text-sm whitespace-nowrap"
                    )
                    state["lower"] = lower_input
                    state["upper"] = upper_input

                    def persist_bound_change(
                        bound: str,
                        variable_name: str = variable,
                        row_state: dict[str, Any] = state,
                    ) -> None:
                        other = "upper" if bound == "lower" else "lower"
                        edited_value = row_state[bound].value
                        other_value = row_state[other].value
                        if edited_value is not None:
                            edited_value = round(float(edited_value), 2)
                            if row_state[bound].value != edited_value:
                                row_state[bound].set_value(edited_value)
                        if other_value is not None:
                            other_value = float(other_value)
                        values = {bound: edited_value, other: other_value}
                        lower = values["lower"]
                        upper = values["upper"]
                        if (
                            lower is not None
                            and upper is not None
                            and lower >= upper
                        ):
                            ui.notify(
                                "Range lower bound must be less than the upper bound",
                                type="warning",
                            )
                            return
                        range_drafts[variable_name] = {
                            "use_default": row_state["use_default"],
                            "lower": lower,
                            "upper": upper,
                            "edited_bound": bound,
                            "enabled": enabled_checkbox.value,
                        }
                        update_group_caption()
                        if not range_draft_has_bounds(range_drafts[variable_name]):
                            return
                        # Bound-only edits update the active chart to preserve dataZoom.
                        chart = chart_ref.get(variable_name)
                        start = start_date.value
                        end = end_date.value
                        if chart is None or not start or not end:
                            refresh()
                            return
                        bounds = drag_edit_bounds(
                            variable_name,
                            graph_range_bounds(
                                variable_name,
                                applied_ranges,
                                range_drafts,
                                resolved_config,
                                overrides,
                            ),
                            resolved_config,
                            overrides,
                            range_drafts,
                        )
                        if bounds is None:
                            refresh()
                            return
                        if needs_range_chart_refresh(
                            chart_has_range_graphics.get(variable_name, False),
                            bounds,
                        ):
                            refresh()
                            return
                        ui.run_javascript(
                            range_line_position_javascript(
                                chart.id,
                                bound,
                                float(bounds[bound]),
                                bounds,
                                chart_data_bounds(
                                    l2,
                                    l1,
                                    [variable_name],
                                    start,
                                    end,
                                    bool(show_flagged.value),
                                    applied=applied_summary,
                                ),
                                range_visibility.get(variable_name, True),
                            )
                        )

                    def persist_draft(
                        variable_name: str = variable,
                        row_state: dict[str, Any] = state,
                    ) -> None:
                        lower = row_state["lower"].value
                        upper = row_state["upper"].value
                        range_drafts[variable_name] = {
                            "use_default": row_state["use_default"],
                            "lower": lower,
                            "upper": upper,
                            "enabled": enabled_checkbox.value,
                        }
                        update_group_caption()
                        refresh()

                    def persist_input_change(
                        _event: Any,
                        bound: str,
                    ) -> None:
                        persist_bound_change(bound)

                    lower_input.on_value_change(
                        lambda event: persist_input_change(event, "lower")
                    )
                    upper_input.on_value_change(
                        lambda event: persist_input_change(event, "upper")
                    )
                    enabled_checkbox.on_value_change(lambda _event: persist_draft())

                    with ui.row().classes("items-center no-wrap gap-1"):
                        lines_visible = range_visibility.get(variable, True)
                        visibility_button = add_action_button(
                            "visibility" if lines_visible else "visibility_off",
                            (
                                "Hide range lines"
                                if lines_visible
                                else "Show range lines"
                            ),
                        )

                        def toggle_range_visibility(
                            _event: Any,
                            variable_name: str = variable,
                            button: Any = visibility_button,
                        ) -> None:
                            visible = not range_visibility.get(variable_name, True)
                            range_visibility[variable_name] = visible
                            button.set_icon(
                                "visibility" if visible else "visibility_off"
                            )
                            button.props(
                                f'aria-label="'
                                f'{"Hide" if visible else "Show"} range lines"'
                            )
                            button.tooltip(
                                "Hide range lines" if visible else "Show range lines"
                            )
                            chart = chart_ref.get(variable_name)
                            if chart is not None:
                                start = start_date.value
                                end = end_date.value
                                if not start or not end:
                                    return
                                data_bounds = chart_data_bounds(
                                    l2,
                                    l1,
                                    [variable_name],
                                    start,
                                    end,
                                    bool(show_flagged.value),
                                    applied=applied_summary,
                                )
                                bounds = graph_range_bounds(
                                    variable_name,
                                    applied_ranges,
                                    range_drafts,
                                    resolved_config,
                                    overrides,
                                )
                                ui.run_javascript(
                                    range_visibility_javascript(
                                        chart.id,
                                        visible,
                                        data_bounds,
                                        bounds,
                                    )
                                )

                        visibility_button.on_click(toggle_range_visibility)

                        if state["use_default"]:
                            override_button = add_action_button(
                                "edit", "Override for site"
                            )

                            def enable_override(
                                _event: Any,
                                row_state: dict[str, Any] = state,
                                lower: Any = lower_input,
                                upper: Any = upper_input,
                                button: Any = override_button,
                                label: Any = source_label,
                                variable_name: str = variable,
                            ) -> None:
                                row_state["use_default"] = False
                                lower.enable()
                                upper.enable()
                                button.disable()
                                label.set_text("Site override (draft)")
                                range_drafts[variable_name] = {
                                    "use_default": False,
                                    "lower": lower.value,
                                    "upper": upper.value,
                                    "enabled": enabled_checkbox.value,
                                }
                                update_group_caption()
                                refresh()

                            override_button.on_click(enable_override)
                        else:
                            reset_label = (
                                "Use Fluxcore default"
                                if default is not None
                                else "Remove site override"
                            )
                            reset_button = add_action_button(
                                "restore"
                                if default is not None
                                else "delete_outline",
                                reset_label,
                            )

                            def reset_override(
                                _event: Any,
                                row_state: dict[str, Any] = state,
                                lower: Any = lower_input,
                                upper: Any = upper_input,
                                label: Any = source_label,
                                inherited: dict[str, Any] | None = default,
                                save_draft: Any = persist_draft,
                            ) -> None:
                                row_state["use_default"] = True
                                if inherited is not None:
                                    lower.set_value(inherited["lower"])
                                    upper.set_value(inherited["upper"])
                                else:
                                    lower.set_value(None)
                                    upper.set_value(None)
                                lower.disable()
                                upper.disable()
                                label.set_text(
                                    "Fluxcore default (draft)"
                                    if inherited is not None
                                    else "No range check (draft)"
                                )
                                save_draft()

                            reset_button.on_click(reset_override)

            def applied_absolute_help(
                windows: list[dict[str, Any]],
            ) -> str:
                description = (
                    "Replaces values by their absolute value within each window. "
                    "Bounds are inclusive local times without timezone offsets. "
                    "A blank bound is unbounded; if both are blank, every record "
                    "is corrected. Corrections run before linear and wind-direction "
                    "corrections and before all checks."
                )
                if applied_absolutes is None:
                    return description + (
                        "\n\nApplied correction details were not recorded for "
                        "this dataset."
                    )
                if not windows:
                    return description + (
                        "\n\nNo absolute correction was applied to the loaded "
                        "dataset."
                    )

                details = []
                for index, window in enumerate(windows, start=1):
                    start_value = window.get("start")
                    end_value = window.get("end")
                    start_text = (
                        start_value.isoformat(sep=" ")
                        if isinstance(start_value, datetime)
                        else str(start_value or "unbounded")
                    )
                    end_text = (
                        end_value.isoformat(sep=" ")
                        if isinstance(end_value, datetime)
                        else str(end_value or "unbounded")
                    )
                    detail = f"{index}. {start_text} to {end_text}"
                    comment = window.get("comment")
                    if comment:
                        detail += f" — {comment}"
                    details.append(detail)
                return (
                    description
                    + "\n\nApplied to the loaded dataset:\n"
                    + "\n".join(details)
                )

            def render_absolute_rows(
                variable: str,
                initial_windows: list[dict[str, Any]],
                applied_windows: list[dict[str, Any]],
                source_text: str,
                update_group_caption: Callable[[], None],
            ) -> None:
                window_widgets: list[dict[str, Any]] = []
                correction_help = applied_absolute_help(applied_windows)

                def persist_absolute_draft(
                    variable_name: str,
                    controls: list[dict[str, Any]],
                ) -> None:
                    absolute_drafts[variable_name] = [
                        {
                            "start": item["start"].value,
                            "end": item["end"].value,
                            "comment": item["comment"].value,
                            "enabled": item["enabled"].value,
                        }
                        for item in controls
                    ]
                    update_group_caption()

                def add_absolute_window(
                    _event: Any,
                    variable_name: str = variable,
                    widgets: list[dict[str, Any]] = window_widgets,
                ) -> None:
                    persist_absolute_draft(variable_name, widgets)
                    absolute_drafts[variable_name].append(
                        {"start": "", "end": "", "comment": "", "enabled": True}
                    )
                    render_checks(var_select.value or [])

                if not initial_windows:
                    with ui.card().classes("w-full px-2 py-1").style(
                        f"{grid_style} min-width: 0; width: 100%; "
                        "padding-left: 12px;"
                    ):
                        ui.label("")
                        with ui.row().classes("items-center no-wrap gap-1"):
                            ui.label("Absolute correction").classes(
                                "text-sm whitespace-nowrap"
                            )
                            add_help_button(
                                "Absolute correction",
                                correction_help,
                                tooltip_text=(
                                    "Absolute-correction behavior and applied "
                                    "windows"
                                ),
                            )
                        ui.label("No absolute corrections").classes(
                            "text-sm text-gray-500"
                        )
                        ui.label(source_text).classes("text-sm whitespace-nowrap")
                        add_button = add_action_button(
                            "add", f"Add absolute correction for {variable}"
                        )
                        add_button.on_click(add_absolute_window)
                    return

                for window_index, window in enumerate(initial_windows):
                    with ui.card().classes("w-full px-2 py-1").style(
                        f"{grid_style} min-width: 0; width: 100%; "
                        "padding-left: 12px;"
                    ):
                        enabled_checkbox = ui.checkbox(
                            value=window.get("enabled", True)
                        ).props(
                            f'aria-label="Enable absolute correction window '
                            f'{window_index + 1} for {variable}"'
                        )
                        enabled_checkbox.tooltip(
                            "Enable or disable this absolute correction "
                            "on the next L2 run."
                        )
                        with ui.row().classes("items-center no-wrap gap-1"):
                            ui.label("Absolute correction").classes(
                                "text-sm whitespace-nowrap"
                            )
                            add_help_button(
                                "Absolute correction",
                                correction_help,
                                tooltip_text=(
                                    "Absolute-correction behavior and applied "
                                    "windows"
                                ),
                            )
                        with ui.row().classes(
                            "w-full items-center no-wrap gap-2"
                        ):
                            start_input = ui.input(
                                "Start",
                                value=datetime_local_input_value(
                                    window.get("start")
                                ),
                            ).props("type=datetime-local step=any dense").classes(
                                "flex-1 config-input"
                            ).style("min-width: 11rem")
                            end_input = ui.input(
                                "End",
                                value=datetime_local_input_value(
                                    window.get("end")
                                ),
                            ).props("type=datetime-local step=any dense").classes(
                                "flex-1 config-input"
                            ).style("min-width: 11rem")
                            comment_input = ui.input(
                                "Reason",
                                value=str(window.get("comment") or ""),
                            ).props("dense").classes("flex-1 config-input").style(
                                "min-width: 9rem"
                            )
                        ui.label(source_text).classes("text-sm whitespace-nowrap")
                        with ui.row().classes("items-center no-wrap"):
                            remove_button = add_action_button(
                                "delete_outline",
                                f"Remove absolute correction window "
                                f"{window_index + 1} for {variable}",
                            )

                            def persist_absolute_change(
                                _event: Any,
                                variable_name: str = variable,
                                widgets: list[dict[str, Any]] = window_widgets,
                            ) -> None:
                                persist_absolute_draft(variable_name, widgets)

                            controls = {
                                "start": start_input,
                                "end": end_input,
                                "comment": comment_input,
                                "enabled": enabled_checkbox,
                            }
                            window_widgets.append(controls)
                            start_input.on_value_change(persist_absolute_change)
                            end_input.on_value_change(persist_absolute_change)
                            comment_input.on_value_change(persist_absolute_change)
                            enabled_checkbox.on_value_change(
                                persist_absolute_change
                            )

                            def remove_absolute_window(
                                _event: Any,
                                index: int = window_index,
                                variable_name: str = variable,
                                widgets: list[dict[str, Any]] = window_widgets,
                            ) -> None:
                                widgets.pop(index)
                                persist_absolute_draft(variable_name, widgets)
                                render_checks(var_select.value or [])

                            remove_button.on_click(remove_absolute_window)
                            if window_index == len(initial_windows) - 1:
                                add_button = add_action_button(
                                    "add", f"Add absolute correction for {variable}"
                                )
                                add_button.on_click(add_absolute_window)

            def applied_exclusion_help(
                windows: list[dict[str, Any]],
            ) -> str:
                description = (
                    "Bounds are inclusive local times without timezone offsets. "
                    "A blank bound is unbounded; if both are blank, all dates "
                    "are excluded."
                )
                if applied_exclusions is None:
                    return description + (
                        "\n\nApplied exclusion details were not recorded for "
                        "this dataset."
                    )
                if not windows:
                    return description + (
                        "\n\nNo date exclusions were applied to the loaded dataset."
                    )

                details = []
                for index, window in enumerate(windows, start=1):
                    start_value = window.get("start")
                    end_value = window.get("end")
                    start_text = (
                        start_value.isoformat(sep=" ")
                        if isinstance(start_value, datetime)
                        else str(start_value or "unbounded")
                    )
                    end_text = (
                        end_value.isoformat(sep=" ")
                        if isinstance(end_value, datetime)
                        else str(end_value or "unbounded")
                    )
                    detail = f"{index}. {start_text} to {end_text}"
                    comment = window.get("comment")
                    if comment:
                        detail += f" — {comment}"
                    details.append(detail)
                return (
                    description
                    + "\n\nApplied to the loaded dataset:\n"
                    + "\n".join(details)
                )

            def render_exclusion_rows(
                variable: str,
                initial_windows: list[dict[str, Any]],
                applied_windows: list[dict[str, Any]],
                source_text: str,
                update_group_caption: Callable[[], None],
            ) -> None:
                window_widgets: list[dict[str, Any]] = []
                date_help = applied_exclusion_help(applied_windows)

                def persist_exclusion_draft(
                    variable_name: str,
                    controls: list[dict[str, Any]],
                ) -> None:
                    exclusion_drafts[variable_name] = [
                        {
                            "start": item["start"].value,
                            "end": item["end"].value,
                            "comment": item["comment"].value,
                            "enabled": item["enabled"].value,
                        }
                        for item in controls
                    ]
                    update_group_caption()

                def add_exclusion_window(
                    _event: Any,
                    variable_name: str = variable,
                    widgets: list[dict[str, Any]] = window_widgets,
                ) -> None:
                    persist_exclusion_draft(variable_name, widgets)
                    exclusion_drafts[variable_name].append(
                        {"start": "", "end": "", "comment": "", "enabled": True}
                    )
                    render_checks(var_select.value or [])

                if not initial_windows:
                    with ui.card().classes("w-full px-2 py-1").style(
                        f"{grid_style} min-width: 0; width: 100%; "
                        "padding-left: 12px;"
                    ):
                        ui.label("")
                        with ui.row().classes("items-center no-wrap gap-1"):
                            ui.label("Date exclusions").classes(
                                "text-sm whitespace-nowrap"
                            )
                            add_help_button(
                                "Date exclusions",
                                date_help,
                                tooltip_text=(
                                    "Date exclusion behavior and applied windows"
                                ),
                            )
                        ui.label("No exclusion windows").classes(
                            "text-sm text-gray-500"
                        )
                        ui.label(source_text).classes("text-sm whitespace-nowrap")
                        add_button = add_action_button(
                            "add", f"Add exclusion window for {variable}"
                        )
                        add_button.on_click(add_exclusion_window)
                    return

                for window_index, window in enumerate(initial_windows):
                    with ui.card().classes("w-full px-2 py-1").style(
                        f"{grid_style} min-width: 0; width: 100%; "
                        "padding-left: 12px;"
                    ):
                        enabled_checkbox = ui.checkbox(
                            value=window.get("enabled", True)
                        ).props(
                            f'aria-label="Enable exclusion window '
                            f'{window_index + 1} for {variable}"'
                        )
                        enabled_checkbox.tooltip(
                            "Enable or disable this exclusion window "
                            "on the next L2 run."
                        )
                        with ui.row().classes("items-center no-wrap gap-1"):
                            ui.label("Date exclusions").classes(
                                "text-sm whitespace-nowrap"
                            )
                            add_help_button(
                                "Date exclusions",
                                date_help,
                                tooltip_text=(
                                    "Date exclusion behavior and applied windows"
                                ),
                            )
                        with ui.row().classes(
                            "w-full items-center no-wrap gap-2"
                        ):
                            start_input = ui.input(
                                "Start",
                                value=datetime_local_input_value(
                                    window.get("start")
                                ),
                            ).props("type=datetime-local step=any dense").classes(
                                "flex-1 config-input"
                            ).style("min-width: 11rem")
                            end_input = ui.input(
                                "End",
                                value=datetime_local_input_value(
                                    window.get("end")
                                ),
                            ).props("type=datetime-local step=any dense").classes(
                                "flex-1 config-input"
                            ).style("min-width: 11rem")
                            comment_input = ui.input(
                                "Reason",
                                value=str(window.get("comment") or ""),
                            ).props("dense").classes("flex-1 config-input").style(
                                "min-width: 9rem"
                            )
                        ui.label(source_text).classes("text-sm whitespace-nowrap")
                        with ui.row().classes("items-center no-wrap"):
                            remove_button = add_action_button(
                                "delete_outline",
                                f"Remove exclusion window {window_index + 1} "
                                f"for {variable}",
                            )

                            def persist_exclusion_change(
                                _event: Any,
                                variable_name: str = variable,
                                widgets: list[dict[str, Any]] = window_widgets,
                            ) -> None:
                                persist_exclusion_draft(variable_name, widgets)

                            controls = {
                                "start": start_input,
                                "end": end_input,
                                "comment": comment_input,
                                "enabled": enabled_checkbox,
                            }
                            window_widgets.append(controls)
                            start_input.on_value_change(persist_exclusion_change)
                            end_input.on_value_change(persist_exclusion_change)
                            comment_input.on_value_change(
                                persist_exclusion_change
                            )
                            enabled_checkbox.on_value_change(persist_exclusion_change)

                            def remove_exclusion_window(
                                _event: Any,
                                index: int = window_index,
                                variable_name: str = variable,
                                widgets: list[dict[str, Any]] = window_widgets,
                            ) -> None:
                                widgets.pop(index)
                                persist_exclusion_draft(variable_name, widgets)
                                render_checks(var_select.value or [])

                            remove_button.on_click(remove_exclusion_window)
                            if window_index == len(initial_windows) - 1:
                                add_button = add_action_button(
                                    "add", f"Add exclusion window for {variable}"
                                )
                                add_button.on_click(add_exclusion_window)

            with checks_editor:
                if not variables:
                    ui.label("Select variables to see their L2 checks.").classes(
                        "text-sm text-gray-500"
                    )
                else:
                    table_frame = ui.column().classes(
                        "w-full flex-1 min-h-0 gap-0 overflow-visible"
                    ).style("min-width: max(100%, 1200px);")
                    with table_frame:
                        with ui.row().classes(
                            "w-full items-center shrink-0"
                        ).style(
                            f"{grid_style} min-height: 34px; padding-left: 12px; "
                            "background: color-mix(in srgb, #A5978B 72%, white); "
                            f"border-bottom: 1px solid {MAUVE_BARK}; "
                            f"color: {MAUVE_BARK};"
                        ):
                            ui.label("Enabled").classes("text-xs font-semibold")
                            ui.label("Type").classes("text-xs font-semibold")
                            ui.label("Settings").classes("text-xs font-semibold")
                            ui.label("Source").classes("text-xs font-semibold")
                            ui.label("Action").classes("text-xs font-semibold")

                        checks_scroll = ui.column().classes(
                            "w-full flex-1 min-h-0 gap-0 overflow-y-auto "
                            "overflow-x-hidden"
                        ).style("min-width: max(100%, 1200px);")
                        with checks_scroll:
                            for variable in variables:
                                fields = resolved_config.get(variable, {}).get(
                                    "fields", {}
                                )
                                range_info = fields.get("range_check")
                                current = range_info["value"] if range_info else None
                                site_range = (overrides.get(variable) or {}).get(
                                    "range_check"
                                )
                                applied_range = (applied_ranges or {}).get(variable)
                                has_range = not (
                                    current is None
                                    and site_range is None
                                    and applied_range is None
                                )
                                saved_windows = (overrides.get(variable) or {}).get(
                                    "exclude_dates", []
                                ) or []
                                draft_windows = exclusion_drafts.get(variable)
                                initial_windows = (
                                    draft_windows
                                    if draft_windows is not None
                                    else [dict(window) for window in saved_windows]
                                )
                                applied_windows = (applied_exclusions or {}).get(
                                    variable, []
                                )
                                source_text = (
                                    "Site override (draft)"
                                    if draft_windows is not None
                                    else "Site override"
                                    if saved_windows
                                    else "No site override"
                                )
                                saved_absolutes = (
                                    overrides.get(variable) or {}
                                ).get("absolute", []) or []
                                draft_absolutes = absolute_drafts.get(variable)
                                initial_absolutes = (
                                    draft_absolutes
                                    if draft_absolutes is not None
                                    else [
                                        dict(window) for window in saved_absolutes
                                    ]
                                )
                                applied_absolute_windows = (
                                    applied_absolutes or {}
                                ).get(variable, [])
                                absolute_source_text = (
                                    "Site config (draft)"
                                    if draft_absolutes is not None
                                    else "Site config"
                                    if saved_absolutes
                                    else "No site config"
                                )
                                caption_parts = []
                                if initial_absolutes:
                                    count = len(initial_absolutes)
                                    caption_parts.append(
                                        f"{count} absolute correction window"
                                        + ("" if count == 1 else "s")
                                    )
                                if has_range:
                                    caption_parts.append("Range check")
                                if initial_windows:
                                    count = len(initial_windows)
                                    caption_parts.append(
                                        f"{count} date exclusion window"
                                        + ("" if count == 1 else "s")
                                    )
                                elif has_range:
                                    caption_parts.append("No date exclusions")
                                elif not initial_absolutes:
                                    caption_parts.append("No checks configured")

                                base_caption = " · ".join(caption_parts)
                                indicator_state: dict[str, Any] = {
                                    "variable": variable,
                                    "base_caption": base_caption,
                                    "expansion": None,
                                }

                                def update_group_caption(
                                    state: dict[str, Any] = indicator_state,
                                ) -> None:
                                    caption = state["base_caption"]
                                    if variable_settings_differ(state["variable"]):
                                        caption += " · Differs from dataset"
                                    expansion = state["expansion"]
                                    if expansion is not None:
                                        expansion.props(f'caption="{caption}"')

                                if variable_settings_differ(variable):
                                    base_caption += " · Differs from dataset"
                                expansion = ui.expansion(
                                    variable,
                                    caption=base_caption,
                                    value=True,
                                ).classes(
                                    "w-full compact-check-group relative"
                                ).style(
                                    "min-width: max(100%, 1200px); "
                                    f"background: color-mix(in srgb, {SILVER} "
                                    "18%, white); "
                                    "border: 0; border-radius: 0;"
                                )
                                indicator_state["expansion"] = expansion
                                with expansion:
                                    render_absolute_rows(
                                        variable,
                                        initial_absolutes,
                                        applied_absolute_windows,
                                        absolute_source_text,
                                        update_group_caption,
                                    )
                                    if has_range:
                                        render_range_row(
                                            variable, update_group_caption
                                        )
                                    render_exclusion_rows(
                                        variable,
                                        initial_windows,
                                        applied_windows,
                                        source_text,
                                        update_group_caption,
                                    )

        def save_check_draft() -> bool:
            nonlocal resolved_config, overrides
            try:
                range_changes = range_draft_changes(range_drafts)
                if (
                    not range_changes
                    and not exclusion_drafts
                    and not absolute_drafts
                ):
                    return True
                config = provider.load_l2_config(site)
                config = update_range_overrides(config, range_changes)
                config = update_range_enabled(config, range_drafts)
                config = update_exclude_dates(config, exclusion_drafts)
                config = update_absolute_corrections(config, absolute_drafts)
                revision = provider.save_l2_config(site, config, draft=True)
            except (OSError, TypeError, ValueError) as exc:
                ui.notify(str(exc), type="warning")
                return False

            range_drafts.clear()
            exclusion_drafts.clear()
            absolute_drafts.clear()
            resolved_config = provider.resolved_l2_config(site)
            overrides = provider.load_l2_config(site)
            range_job_status.set_text(f"Draft saved ({revision}).")
            refresh(rebuild_checks=True)
            return True

        def apply_ranges() -> None:
            if not save_check_draft():
                return
            try:
                job_id = provider.submit_run(site, "L2", "build")
            except ValueError as exc:
                ui.notify(f"Could not start L2 run: {exc}", type="negative")
                return
            range_job_status.set_text("L2 run queued.")

            def poll_job() -> None:
                nonlocal l1, l2, meta, resolved_config
                nonlocal applied_ranges, applied_exclusions, applied_absolutes
                nonlocal applied_summary
                try:
                    status = provider.job_status(job_id)
                except ValueError as exc:
                    range_job_status.set_text(f"Could not read L2 job status: {exc}")
                    ui.notify("Could not read L2 job status.", type="negative")
                    return
                if status["status"] in {"queued", "running"}:
                    range_job_status.set_text(f"L2 run {status['status']}...")
                    ui.timer(1.0, poll_job, once=True)
                    return
                if status["status"] != "done":
                    range_job_status.set_text(
                        f"L2 run failed: {status.get('error') or 'Unknown error'}"
                    )
                    ui.notify("L2 run failed; see job status.", type="negative")
                    return

                try:
                    l2 = provider.open_dataset(site, "L2")
                except (FileNotFoundError, ValueError) as exc:
                    range_job_status.set_text(f"Could not reload L2 data: {exc}")
                    ui.notify("L2 finished, but the dataset could not be reloaded.")
                    return
                try:
                    l1 = provider.open_dataset(site, "L1")
                except Exception:  # noqa: BLE001 - L1 overlay is optional
                    l1 = None
                meta = variable_metadata(l2)
                resolved_config = provider.resolved_l2_config(site)
                applied_ranges = provider.applied_range_checks(site)
                applied_exclusions = provider.applied_exclude_dates(site)
                applied_absolutes = provider.applied_absolute_corrections(site)
                applied_summary = provider_applied_qc_summary(provider, site)
                refresh(rebuild_checks=True)
                range_job_status.set_text("L2 run complete; dataset refreshed.")
                ui.notify("L2 checks applied.")

            ui.timer(1.0, poll_job, once=True)

        apply_ranges_button.on_click(apply_ranges)

        def refresh(*, rebuild_checks: bool = False) -> None:
            variable = var_select.value
            if rebuild_checks:
                render_checks([variable] if variable else [])
            start = start_date.value
            end = end_date.value
            if not variable:
                ui.notify("Select a variable", type="warning")
                return
            if not start or not end:
                ui.notify("Select both start and end dates", type="warning")
                return
            if start > end:
                ui.notify(
                    "Start date must be on or before the end date", type="warning"
                )
                return

            range_bounds = graph_range_bounds(
                variable,
                applied_ranges,
                range_drafts,
                resolved_config,
                overrides,
            )
            data_bounds = chart_data_bounds(
                l2,
                l1,
                [variable],
                start,
                end,
                bool(show_flagged.value),
                applied=applied_summary,
            )
            options = build_chart_options(
                l2,
                l1,
                meta,
                [variable],
                start,
                end,
                bool(show_flagged.value),
                applied=applied_summary,
                range_bounds=range_bounds,
                range_visible=range_visibility.get(variable, True),
            )
            plot_area.clear()
            with plot_area:
                chart = ui.echart(dict(options)).classes("w-full h-full").style(
                    "min-height: 0;"
                )
                chart_ref[variable] = chart
                chart_has_range_graphics[variable] = range_bounds is not None

                def handle_range_drag(event: Any) -> None:
                    payload = event.args
                    name = payload.get("name")
                    value = payload.get("value")
                    dragged_variable = payload.get("variable")
                    chart_id = payload.get("chart_id")
                    if (
                        dragged_variable != variable
                        or name not in {"lower", "upper"}
                        or chart_id != chart.id
                        or chart_ref.get(variable) is not chart
                    ):
                        return
                    try:
                        new_value = round(float(value), 2)
                    except (TypeError, ValueError):
                        return
                    graph_bounds = graph_range_bounds(
                        variable,
                        applied_ranges,
                        range_drafts,
                        resolved_config,
                        overrides,
                    )
                    edit_bounds = drag_edit_bounds(
                        variable,
                        graph_bounds,
                        resolved_config,
                        overrides,
                        range_drafts,
                    )
                    if graph_bounds is None or edit_bounds is None:
                        return
                    try:
                        draft_bounds = dragged_range_draft(
                            name, new_value, edit_bounds
                        )
                    except ValueError:
                        ui.notify(
                            "Range lower bound must be less than the upper bound",
                            type="warning",
                        )
                        ui.run_javascript(
                            range_line_position_javascript(
                                chart.id,
                                name,
                                graph_bounds[name],
                                graph_bounds,
                                data_bounds,
                                range_visibility.get(variable, True),
                            )
                        )
                        return
                    range_drafts[variable] = {
                        "use_default": False,
                        **draft_bounds,
                        "enabled": range_drafts.get(variable, {}).get(
                            "enabled", True
                        ),
                    }
                    render_checks([variable])
                    ui.run_javascript(
                        range_line_position_javascript(
                            chart.id,
                            name,
                            new_value,
                            draft_bounds,
                            data_bounds,
                            range_visibility.get(variable, True),
                        )
                    )

                chart.on(
                    "range_drag",
                    handle_range_drag,
                    args=["name", "value", "variable", "chart_id"],
                )

            if range_bounds is not None:
                ui.run_javascript(
                    range_drag_javascript(
                        chart.id,
                        range_bounds,
                        data_bounds,
                        range_visibility.get(variable, True),
                    )
                )
            else:
                ui.run_javascript(
                    "window.__fluxuiRangeObserver?.disconnect(); "
                    "window.__fluxuiRangeObserver = undefined;"
                )

            summary_available = (
                applied_summary is not None
                and l2.attrs.get("qc_summary_id") == applied_summary["dataset_id"]
            )
            if not summary_supported:
                summary_status.set_text(
                    "This provider does not report per-check QC details; "
                    "showing the total only."
                )
            elif not summary_available:
                summary_status.set_text(
                    "Applied-check details unavailable or invalid for this "
                    "dataset. Run L2 to record them."
                )
            elif f"{variable}_QCFlag" not in l2:
                summary_status.set_text("QC flags are unavailable for this variable.")
            else:
                summary_status.set_text("")
            record_counts, rows = build_qc_summary(
                l2, [variable], start, end, applied_summary
            )
            summary_records.set_text(
                f"Records in selected range: {record_counts[variable]}"
            )
            summary_table.rows = rows
            summary_table.update()

        var_select.on_value_change(lambda _event: refresh(rebuild_checks=True))
        start_date.on_value_change(lambda _event: refresh())
        end_date.on_value_change(lambda _event: refresh())
        show_flagged.on_value_change(lambda _event: refresh())
        refresh(rebuild_checks=True)

    ui.run(port=port, reload=reload, show=False, title="L2 time series")
