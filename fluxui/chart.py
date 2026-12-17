"""Pure chart data, ECharts options, and QC summary helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, NotRequired, TypedDict

import numpy as np
import pandas as pd
import xarray as xr

from .chart_interactions import _range_graphic_elements
from .provider import AppliedQCSummary
from .qc_summary import (
    CHECK_LABELS as CHECK_LABELS,
)
from .qc_summary import (
    FALLBACK_GOOD_CODES as FALLBACK_GOOD_CODES,
)
from .qc_summary import (
    good_codes as _good_codes,
)
from .qc_summary import (
    qc_code_map as _qc_code_map,
)
from .qc_summary import (
    select_date_range as _select_date_range,
)
from .theme import (
    ESPRESSO,
    PRE_L2_BLUE,
    QC_FLAG_RED,
    SILVER,
    TAUPE,
    TERRACOTTA_CLAY,
)
from .types import VariableMetadata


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


def variable_metadata(ds: xr.Dataset) -> dict[str, VariableMetadata]:
    """Describe each non-flag data variable from the dataset attributes."""
    meta: dict[str, VariableMetadata] = {}
    for name in map(str, ds.data_vars):
        if name.endswith("_QCFlag") or name == "crs":
            continue
        attrs = ds[name].attrs
        meta[name] = {
            "name": name,
            "long_name": str(attrs.get("long_name", name)),
            "units": str(attrs.get("units", "")),
            "flag_variable": f"{name}_QCFlag" if f"{name}_QCFlag" in ds else None,
        }
    return meta


def variable_options(meta: dict[str, VariableMetadata]) -> dict[str, str]:
    return {
        name: f"{name} — {item['long_name']} ({item['units']})"
        for name, item in sorted(meta.items())
    }


def _pre_l2_values(
    l2: xr.Dataset,
    l1: xr.Dataset,
    name: str,
    applied: AppliedQCSummary | None,
) -> np.ndarray:
    """Return aligned raw values, retaining exclusions but hiding QC failures."""
    values = np.asarray(
        l1[name].reindex(time=l2["time"]).to_numpy(), dtype=float
    ).copy()
    flag_name = f"{name}_QCFlag"
    if flag_name in l2:
        flag_da = l2[flag_name]
        flags = np.asarray(flag_da.to_numpy(), dtype=int)
        codes = _qc_code_map(flag_da, applied)
        pre_l2_codes = (*_good_codes(codes), codes.get("exclude_dates", 6))
        values[~np.isin(flags, pre_l2_codes)] = np.nan
    return values


def chart_data_bounds(
    l2: xr.Dataset,
    l1: xr.Dataset | None,
    names: list[str],
    start: str,
    end: str,
    show_flagged: bool,
    *,
    applied: AppliedQCSummary | None = None,
    show_pre_l2: bool = False,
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

        if show_pre_l2 and l1_sub is not None and name in l1_sub:
            pre_values = _pre_l2_values(l2_sub, l1_sub, name, applied)
            usable_pre = pre_values[np.isfinite(pre_values)]
            if usable_pre.size:
                finite.extend((float(usable_pre.min()), float(usable_pre.max())))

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
    meta: Mapping[str, VariableMetadata],
    names: list[str],
    start: str,
    end: str,
    show_flagged: bool,
    *,
    applied: AppliedQCSummary | None = None,
    range_bounds: dict[str, float] | None = None,
    range_visible: bool = False,
    show_pre_l2: bool = False,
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

        if show_pre_l2 and l1_sub is not None and name in l1_sub:
            pre_label = f"{name} (pre-L2)"
            pre_values = _pre_l2_values(l2_sub, l1_sub, name, applied)
            finite_pre = pre_values[np.isfinite(pre_values)]
            if finite_pre.size:
                finite_min.append(float(finite_pre.min()))
                finite_max.append(float(finite_pre.max()))
            pre_data: list[list[str | float | None]] = [
                [
                    times[i].isoformat(),
                    None if not np.isfinite(pre_values[i]) else float(pre_values[i]),
                ]
                for i in range(pre_values.size)
            ]
            series.append(
                {
                    "name": pre_label,
                    "type": "line",
                    "showSymbol": False,
                    "sampling": "lttb",
                    "connectNulls": False,
                    "lineStyle": {"width": 1.25, "color": PRE_L2_BLUE},
                    "itemStyle": {"color": PRE_L2_BLUE},
                    "data": pre_data,
                }
            )
            legend.append(pre_label)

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
                            "itemStyle": {"color": QC_FLAG_RED},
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
        "axisLabel": {},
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
