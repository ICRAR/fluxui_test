"""Applied-QC validation and final-cause summary construction."""

from __future__ import annotations

from typing import cast

import numpy as np
import pandas as pd
import xarray as xr

from .provider import AppliedQCSummary, AppliedQCSummaryProvider, FluxProvider

FALLBACK_GOOD_CODES = (0, 10)
CHECK_LABELS = {
    "range_check": "Range check",
    "exclude_dates": "Date exclusions",
    "flag_check": "Flag check",
    "dependency_check": "Dependency check",
    "mad_filter": "MAD filter",
}


def select_date_range(ds: xr.Dataset, start: str, end: str) -> xr.Dataset:
    """Select inclusive calendar dates while excluding next-day midnight."""
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end) + pd.Timedelta(days=1)
    times = pd.DatetimeIndex(ds["time"].to_numpy())
    return ds.isel(time=(times >= start_ts) & (times < end_ts))


def flag_codes_from_attrs(flag: xr.DataArray) -> dict[str, int] | None:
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


def qc_code_map(
    flag: xr.DataArray | None, applied: AppliedQCSummary | None
) -> dict[str, int]:
    """Return declared flag codes, filled in by the provider summary."""
    codes: dict[str, int] = {}
    if flag is not None:
        declared = flag_codes_from_attrs(flag)
        if declared is not None:
            codes.update(declared)
    if applied is not None:
        for name, code in applied["flag_codes"].items():
            codes.setdefault(name, code)
    return codes


def good_codes(codes: dict[str, int]) -> tuple[int, ...]:
    """Return usable QC codes, preferring the dataset's corrected code."""
    corrected = codes.get("corrected")
    if corrected is not None:
        return (codes.get("good", 0), corrected)
    return FALLBACK_GOOD_CODES


def _validate_applied_qc_summary(value: object) -> AppliedQCSummary | None:
    """Return a summary only when checks and flag codes are consistent."""
    if not isinstance(value, dict):
        return None
    dataset_id = value.get("dataset_id")
    checks = value.get("checks")
    flag_codes = value.get("flag_codes")
    dependency_checks = value.get("dependency_checks")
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
        or (
            "dependency_checks" in value
            and (
                not isinstance(dependency_checks, dict)
                or any(
                    not isinstance(variable, str)
                    or not isinstance(dependencies, list)
                    or not dependencies
                    or any(
                        not isinstance(dependency, str) or not dependency
                        for dependency in dependencies
                    )
                    or len(dependencies) != len(set(dependencies))
                    for variable, dependencies in dependency_checks.items()
                )
            )
        )
    ):
        return None
    return cast(AppliedQCSummary, value)


def provider_applied_qc_summary(
    provider: FluxProvider, site: str
) -> AppliedQCSummary | None:
    """Return applied QC metadata when available and valid."""
    if not isinstance(provider, AppliedQCSummaryProvider):
        return None
    try:
        summary = provider.applied_qc_summary(site)
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return _validate_applied_qc_summary(summary)


def build_qc_summary(
    l2: xr.Dataset,
    names: list[str],
    start: str,
    end: str,
    applied: AppliedQCSummary | None = None,
) -> tuple[dict[str, int], list[dict[str, int | str]]]:
    """Return record counts and final QC causes for selected variables."""
    sub = select_date_range(l2, start, end)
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

        codes = qc_code_map(flag_da, applied)
        usable_codes = good_codes(codes)
        append_row(
            name,
            "total",
            "Total",
            int((~np.isin(flags, usable_codes)).sum())
            if flags is not None
            else None,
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
            attributed_codes = [*usable_codes]
            if missing_code is not None:
                attributed_codes.append(missing_code)
            attributed_codes.extend(code for _, code in check_codes if code is not None)
            other = int((~np.isin(flags, attributed_codes)).sum())
            if other:
                append_row(name, "other", "Other QC flags", other, n_records)
    return record_counts, rows
