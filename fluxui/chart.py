"""Pure chart data, ECharts options, and QC summary helpers."""

from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict, cast

import numpy as np
import pandas as pd
import xarray as xr

from .chart_interactions import _range_graphic_elements
from .provider import AppliedQCSummary, AppliedQCSummaryProvider, FluxProvider
from .theme import ESPRESSO, SILVER, TAUPE, TERRACOTTA_CLAY

FALLBACK_GOOD_CODES = (0, 10)
CHECK_LABELS = {
    "range_check": "Range check",
    "exclude_dates": "Date exclusions",
    "flag_check": "Flag check",
    "dependency_check": "Dependency check",
    "mad_filter": "MAD filter",
}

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
