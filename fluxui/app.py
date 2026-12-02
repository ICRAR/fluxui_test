"""NiceGUI demo: L2 time-series viewer for fluxcore.

Run from the project root:

    python -m fluxui

or, after installing the package:

    fluxui

The UI talks to a FluxProvider only; it does not load fluxcore processing
functions or TERN pipeline code directly.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal, NotRequired, TypedDict

import numpy as np
import pandas as pd
import xarray as xr
from nicegui import ui

from .provider import FluxProvider

FLAG_MEANINGS = {
    0: "good",
    1: "missing",
    2: "range check",
    6: "exclude dates",
    9: "flag check",
    10: "corrected (usable)",
    23: "dependency check",
    24: "MAD filter",
}
GOOD_CODES = (0, 10)
SILVER = "#C4BBAF"
TAUPE = "#A5978B"
MAUVE_BARK = "#5C4742"
TERRACOTTA_CLAY = "#8D5B4C"
ESPRESSO = "#5A2A27"


class _XAxisOptions(TypedDict):
    type: Literal["time"]
    name: str
    axisLabel: dict[str, str]


class _YAxisOptions(TypedDict):
    type: Literal["value"]
    name: str
    scale: bool
    nameLocation: str
    nameGap: int
    axisLine: dict[str, bool]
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
    dataZoom: list[dict[str, str | int]]
    series: list[_LineSeries | _ScatterSeries]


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


def selected_range_check_variables(
    selected: str | list[str] | None,
    resolved_config: dict[str, dict[str, Any]],
    applied_ranges: dict[str, dict[str, Any]] | None,
) -> list[str]:
    selected_variables = (
        [selected] if isinstance(selected, str) else selected or []
    )
    configured = {
        variable
        for variable, config in resolved_config.items()
        if config.get("fields", {}).get("range_check") is not None
    }
    available = configured | set(applied_ranges or {})
    return sorted(set(selected_variables) & available)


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
        changes[variable] = {"lower": float(lower), "upper": float(upper)}
    return changes


def _select_date_range(ds: xr.Dataset, start: str, end: str) -> xr.Dataset:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end) + pd.Timedelta(days=1)
    times = pd.DatetimeIndex(ds["time"].to_numpy())
    return ds.isel(time=(times >= start_ts) & (times < end_ts))


def splitter_toggle_state(
    value: float | None, expanded_size: int, limits: tuple[int, int]
) -> tuple[int, list[int]]:
    """Return the next splitter value and limits for collapse/restore."""
    collapsed = value is not None and value < 1
    if collapsed:
        return expanded_size, [limits[0], limits[1]]
    return 0, [0, limits[1]]


def build_chart_options(
    l2: xr.Dataset,
    l1: xr.Dataset | None,
    meta: dict[str, dict[str, Any]],
    names: list[str],
    start: str,
    end: str,
    show_flagged: bool,
) -> ChartOptions:
    """Build ECharts options for the selected variables and date range."""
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
            flags = np.asarray(l2_sub[flag_name].to_numpy(), dtype=int)
            bad = ~np.isin(flags, GOOD_CODES)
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

    y_axis: _YAxisOptions = {
        "type": "value",
        "name": "Value",
        "scale": True,
        "nameLocation": "middle",
        "nameGap": 42,
        "axisLine": {"show": True},
    }
    if finite_min and finite_max:
        data_min = min(finite_min)
        data_max = max(finite_max)
        padding = (data_max - data_min) * 0.05
        if padding == 0:
            padding = max(abs(data_min) * 0.05, 1.0)
        y_axis["min"] = data_min - padding
        y_axis["max"] = data_max + padding

    return {
        "animation": False,
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "cross"}},
        "legend": {"type": "scroll", "data": legend, "top": 0},
        "grid": {
            "left": 65,
            "right": 30,
            "top": 55,
            "bottom": 85,
        },
        "xAxis": {
            "type": "time",
            "name": "Time",
            "axisLabel": {"formatter": "{yyyy}-{MM}-{dd}"},
        },
        "yAxis": y_axis,
        "dataZoom": [
            {"type": "inside", "start": 0, "end": 100},
            {"type": "slider", "start": 0, "end": 100},
        ],
        "series": series,
    }


def summary_rows(
    l2: xr.Dataset,
    names: list[str],
    start: str,
    end: str,
) -> list[dict[str, int | str]]:
    """QC summary for the selected variables and date range."""
    sub = _select_date_range(l2, start, end)
    rows = []
    for name in names:
        flag_name = f"{name}_QCFlag"
        if flag_name in sub:
            flags = np.asarray(sub[flag_name].to_numpy(), dtype=int)
            n_records = flags.size
            n_flagged = int((~np.isin(flags, GOOD_CODES)).sum())
        else:
            n_records = sub.sizes["time"]
            n_flagged = 0
        rows.append(
            {
                "variable": name,
                "records": n_records,
                "flagged": n_flagged,
                "flagged_pct": f"{100 * n_flagged / n_records:.1f}%"
                if n_records
                else "0%",
            }
        )
    return rows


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
              .q-table thead th {
                color: #5C4742;
                background: #C4BBAF !important;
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
            ui.label("NiceGUI + ECharts demo").classes(
                "text-sm text-white opacity-70"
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
                    ):
                        ui.label("Controls").classes("text-lg font-semibold")
                        controls_close_button = ui.button(icon="chevron_left").props(
                            "flat dense round"
                        ).style(
                            f"color: {TERRACOTTA_CLAY} !important;"
                        ).tooltip("Close controls")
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
                                    ui.icon("event").classes("cursor-pointer").on(
                                        "click", lambda: start_menu.open()
                                    )
                                with ui.menu() as start_menu:
                                    ui.date().bind_value(start_date)
                            with ui.input(label="End", value=max_date) as end_date:
                                with end_date.add_slot("append"):
                                    ui.icon("event").classes("cursor-pointer").on(
                                        "click", lambda: end_menu.open()
                                    )
                                with ui.menu() as end_menu:
                                    ui.date().bind_value(end_date)
                        show_flagged = ui.checkbox(
                            "Show QC-flagged values from L1", value=False
                        ).classes("text-sm")
                        update_button = ui.button("Update plot").classes(
                            "w-full fluxui-primary-button"
                        ).style(
                            f"background: {TERRACOTTA_CLAY} !important; "
                            "color: #ffffff !important;"
                        )

                        ui.separator()
                        ui.label("QC summary for the selected range").classes(
                            "text-sm font-semibold"
                        )
                        summary_table = ui.table(
                            columns=[
                                {
                                    "name": "variable",
                                    "label": "Variable",
                                    "field": "variable",
                                },
                                {
                                    "name": "records",
                                    "label": "Records",
                                    "field": "records",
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
                            row_key="variable",
                        ).classes("w-full text-xs")

                        ui.label(
                            "Flag codes: "
                            + ", ".join(
                                f"{code}={label}"
                                for code, label in FLAG_MEANINGS.items()
                            )
                        ).classes("text-xs text-gray-500")

            with main_workspace.after:
                with ui.column().classes(
                    "w-full h-full gap-0 min-w-0 bg-white relative"
                ):
                    plot_area = ui.column().classes(
                        "w-full flex-1 min-h-0 overflow-hidden"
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

        with workspace.after:
            with ui.column().classes("w-full h-full gap-0 border-t-2").style(
                f"border-color: {TERRACOTTA_CLAY}; "
                f"background: linear-gradient(180deg, #ffffff 0%, {SILVER} 180%);"
            ):
                with ui.row().classes(
                    "w-full items-center justify-between gap-2 p-2 border-b"
                ):
                    with ui.row().classes("items-center gap-2"):
                        ui.label("Config").classes("text-lg font-semibold")
                        ui.label(
                            "Applied bounds describe the loaded dataset; drafts "
                            "apply after an L2 run."
                        ).classes("text-xs text-gray-500")
                    range_collapse_button = ui.button(icon="expand_more").props(
                        "flat dense round"
                    ).style(f"color: {TERRACOTTA_CLAY} !important;").tooltip(
                        "Collapse range checks"
                    )
                applied_status = ui.label().classes(
                    "text-sm text-gray-500 px-2 pt-2"
                )
                range_editor = ui.column().classes(
                    "w-full flex-1 gap-2 overflow-auto p-2"
                ).style("min-height: 0;")
                with ui.row().classes(
                    "w-full items-center gap-2 border-t p-2"
                ):
                    save_ranges_button = ui.button("Save draft").props(
                        "outline"
                    ).style(
                        f"color: {TERRACOTTA_CLAY} !important; "
                        f"border-color: {TERRACOTTA_CLAY};"
                    )
                    apply_ranges_button = ui.button("Save & apply").classes(
                        "fluxui-primary-button"
                    ).style(
                        f"background: {TERRACOTTA_CLAY} !important; "
                        "color: #ffffff !important;"
                    )
                    range_job_status = ui.label().classes("text-sm")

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
        range_drafts: dict[str, dict[str, Any]] = {}

        def render_range_editor(selected: str | list[str] | None) -> None:
            range_editor.clear()
            if applied_ranges is None:
                applied_status.set_text(
                    "Applied bounds were not recorded for this dataset. "
                    "Run L2 to record them."
                )
            else:
                applied_status.set_text("Applied bounds are recorded for this dataset.")

            overrides = provider.load_l2_config(site)
            variables = selected_range_check_variables(
                selected, resolved_config, applied_ranges
            )
            grid_style = (
                "min-width: 900px; display: grid; "
                "grid-template-columns: minmax(7rem, 1fr) "
                "minmax(10rem, 1.5fr) 7rem 7rem "
                "minmax(9rem, 1.2fr) 11rem; "
                "align-items: center; column-gap: 8px;"
            )
            with range_editor:
                if not selected:
                    ui.label("Select variables to see their range checks.").classes(
                        "text-sm text-gray-500"
                    )
                elif not variables:
                    ui.label("No range checks for the selected variables.").classes(
                        "text-sm text-gray-500"
                    )
                else:
                    with ui.card().classes("w-full p-2").style(grid_style):
                        ui.label("Variable").classes(
                            "text-xs font-semibold text-gray-500"
                        )
                        ui.label("Applied bounds").classes(
                            "text-xs font-semibold text-gray-500"
                        )
                        ui.label("Range bounds").classes(
                            "text-xs font-semibold text-gray-500"
                        ).style("grid-column: span 2;")
                        ui.label("Source").classes(
                            "text-xs font-semibold text-gray-500"
                        )
                        ui.label("Action").classes(
                            "text-xs font-semibold text-gray-500"
                        )
                for variable in variables:
                    fields = resolved_config.get(variable, {}).get("fields", {})
                    range_info = fields.get("range_check")
                    current = range_info["value"] if range_info else None
                    default = range_info.get("default_value") if range_info else None
                    site_range = (overrides.get(variable) or {}).get("range_check")
                    applied = (applied_ranges or {}).get(variable)
                    if current is None and site_range is None and applied is None:
                        continue

                    draft = range_drafts.get(variable)
                    if draft is not None:
                        use_default = draft["use_default"]
                        initial = (
                            default
                            if use_default
                            else {
                                "lower": draft.get("lower"),
                                "upper": draft.get("upper"),
                            }
                        )
                        source = (
                            "default"
                            if use_default and default is not None
                            else "none"
                            if use_default
                            else "site"
                        )
                    elif current is None:
                        initial = site_range
                        source = "site" if initial else "none"
                        use_default = source != "site"
                    else:
                        initial = current
                        source = range_info["source"]
                        use_default = source != "site"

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
                            "Site override"
                            if source == "site"
                            else "No range check"
                        )
                    else:
                        source_label_text = (
                            "Site override"
                            if source == "site"
                            else "Fluxcore default"
                        )

                    state: dict[str, Any] = {
                        "use_default": use_default,
                    }
                    with ui.card().classes("w-full p-2").style(grid_style):
                        ui.label(variable).classes("font-semibold")
                        if applied is None:
                            ui.label("Not recorded").classes(
                                "text-xs text-gray-500"
                            )
                        else:
                            ui.label(
                                f"[{applied['lower']}, {applied['upper']}] "
                                f"({applied['source']})"
                            ).classes("text-xs text-gray-500 whitespace-nowrap")

                        lower_input = ui.number(
                            label="Lower",
                            value=initial.get("lower") if initial else None,
                        ).props("dense").classes("w-full")
                        upper_input = ui.number(
                            label="Upper",
                            value=initial.get("upper") if initial else None,
                        ).props("dense").classes("w-full")
                        if source != "site":
                            lower_input.disable()
                            upper_input.disable()
                        source_label = ui.label(source_label_text).classes(
                            "text-sm whitespace-nowrap"
                        )
                        state["lower"] = lower_input
                        state["upper"] = upper_input

                        def persist_draft(
                            variable_name: str = variable,
                            row_state: dict[str, Any] = state,
                        ) -> None:
                            range_drafts[variable_name] = {
                                "use_default": row_state["use_default"],
                                "lower": row_state["lower"].value,
                                "upper": row_state["upper"].value,
                            }

                        def persist_input_change(
                            _event: Any,
                            save_draft: Any = persist_draft,
                        ) -> None:
                            save_draft()

                        lower_input.on_value_change(persist_input_change)
                        upper_input.on_value_change(persist_input_change)

                        if state["use_default"]:
                            override_button = ui.button(
                                "Override for site"
                            ).props("dense").classes("w-full").style(
                                f"background: {TERRACOTTA_CLAY} !important; "
                                "color: #ffffff !important;"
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
                                }

                            override_button.on_click(enable_override)

                        else:
                            reset_button = ui.button(
                                "Use Fluxcore default"
                                if default is not None
                                else "Remove site override"
                            ).props("dense").classes("w-full").style(
                                f"background: {TERRACOTTA_CLAY} !important; "
                                "color: #ffffff !important;"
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

        def save_range_draft() -> bool:
            try:
                changes = range_draft_changes(range_drafts)
                if not changes:
                    return True
                config = update_range_overrides(
                    provider.load_l2_config(site), changes
                )
                revision = provider.save_l2_config(site, config, draft=True)
            except (OSError, TypeError, ValueError) as exc:
                ui.notify(str(exc), type="warning")
                return False

            range_drafts.clear()
            range_job_status.set_text(f"Draft saved ({revision}).")
            return True

        def save_ranges() -> None:
            nonlocal resolved_config
            if not range_drafts:
                ui.notify("No range changes to save", type="info")
                return
            if save_range_draft():
                ui.notify("Range-check draft saved. Run L2 to apply it.")
                resolved_config = provider.resolved_l2_config(site)
                render_range_editor(var_select.value or [])

        save_ranges_button.on_click(save_ranges)

        def apply_ranges() -> None:
            if not save_range_draft():
                return
            try:
                job_id = provider.submit_run(site, "L2", "build")
            except ValueError as exc:
                ui.notify(f"Could not start L2 run: {exc}", type="negative")
                return
            range_job_status.set_text("L2 run queued.")

            def poll_job() -> None:
                nonlocal l1, l2, meta, resolved_config, applied_ranges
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
                refresh()
                range_job_status.set_text("L2 run complete; dataset refreshed.")
                ui.notify("L2 range checks applied.")

            ui.timer(1.0, poll_job, once=True)

        apply_ranges_button.on_click(apply_ranges)

        def refresh() -> None:
            variable = var_select.value
            render_range_editor([variable] if variable else [])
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

            options = build_chart_options(
                l2, l1, meta, [variable], start, end, bool(show_flagged.value)
            )
            plot_area.clear()
            with plot_area:
                ui.echart(dict(options)).classes("w-full h-full").style(
                    "min-height: 320px;"
                )

            summary_table.rows = summary_rows(l2, [variable], start, end)
            summary_table.update()

        update_button.on_click(refresh)
        refresh()

    ui.run(port=port, reload=reload, show=False, title="L2 time series")
