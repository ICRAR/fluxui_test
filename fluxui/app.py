"""NiceGUI demo: L2 time-series viewer for fluxcore.

Run from the project root:

    python -m fluxui

or, after installing the package:

    fluxui

The UI talks to a FluxProvider only; it does not load fluxcore processing
functions or TERN pipeline code directly.
"""

from __future__ import annotations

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
    lineStyle: dict[str, float]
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


def _select_date_range(ds: xr.Dataset, start: str, end: str) -> xr.Dataset:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end) + pd.Timedelta(days=1)
    times = pd.DatetimeIndex(ds["time"].to_numpy())
    return ds.isel(time=(times >= start_ts) & (times < end_ts))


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
                "lineStyle": {"width": 1.5},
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

        with ui.header().classes("items-center justify-between"):
            with ui.column().classes("gap-0"):
                ui.label(f"{site} {level} time series").classes("text-2xl font-bold")
                ui.label(
                    f"{level} · {l2.sizes['time']} records · "
                    f"{min_date} → {max_date} · {time_step}-minute timestep"
                ).classes("text-sm text-gray-400")
            ui.label("NiceGUI + ECharts demo").classes("text-sm text-gray-400")

        with ui.row().classes("w-full no-wrap gap-4"):
            with ui.card().classes("w-[380px] shrink-0"):
                ui.label("Controls").classes("text-lg font-semibold")
                var_select = ui.select(
                    options=variable_options(meta),
                    value=default_var,
                    label="Variable",
                ).classes("w-full")
                ui.label("Date range").classes("text-sm text-gray-500")
                with ui.row().classes("w-full no-wrap gap-2"):
                    with ui.input(label="Start", value=default_start) as start_date:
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
                update_button = ui.button("Update plot").classes("w-full")

                ui.separator()
                ui.label("QC summary for the selected range").classes(
                    "text-sm font-semibold"
                )
                summary_table = ui.table(
                    columns=[
                        {"name": "variable", "label": "Variable", "field": "variable"},
                        {"name": "records", "label": "Records", "field": "records"},
                        {"name": "flagged", "label": "Flagged", "field": "flagged"},
                        {"name": "flagged_pct", "label": "%", "field": "flagged_pct"},
                    ],
                    rows=[],
                    row_key="variable",
                ).classes("w-full text-xs")

                ui.label(
                    "Flag codes: "
                    + ", ".join(
                        f"{code}={label}" for code, label in FLAG_MEANINGS.items()
                    )
                ).classes("text-xs text-gray-500")

            with ui.card().classes("flex-1 min-w-0"):
                plot_area = ui.column().classes("w-full")
                ui.label(
                    "Line series show L2 values (QC-flagged records are masked to "
                    "NaN). Red points, when enabled, show the pre-QC L1 values that "
                    "L2 rejected."
                ).classes("text-xs text-gray-500")

        def refresh() -> None:
            variable = var_select.value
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
                ui.echart(dict(options)).classes("w-full").style("height: 62vh")

            summary_table.rows = summary_rows(l2, [variable], start, end)
            summary_table.update()

        update_button.on_click(refresh)
        refresh()

    ui.run(port=port, reload=reload, show=False, title="L2 time series")
