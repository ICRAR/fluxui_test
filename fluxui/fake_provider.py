"""In-memory provider used by tests; no real data or fluxcore needed."""

from __future__ import annotations

import io
from typing import Any

import numpy as np
import pandas as pd
import xarray as xr

from .provider import AppliedQCSummary, annual_subset
from .types import AppliedRange

FAKE_QC_FLAG_CODES = {
    "missing": 1,
    "range_check": 2,
    "exclude_dates": 6,
    "flag_check": 9,
    "corrected": 10,
    "dependency_check": 23,
    "mad_filter": 24,
}


class FakeProvider:
    """Minimal FluxProvider implementation for unit tests."""

    def __init__(self) -> None:
        self.config: dict[str, Any] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self._applied_ranges: dict[str, dict[str, Any]] | None = None
        self._applied_exclusions: dict[str, list[dict[str, Any]]] | None = None
        self._applied_absolutes: dict[str, list[dict[str, Any]]] | None = None
        self._applied_summary: AppliedQCSummary | None = None
        self._dataset_revision = 0

    def list_sites(self) -> list[str]:
        return ["TestSite"]

    def load_l2_config(self, site: str) -> dict[str, Any]:
        return dict(self.config)

    def resolved_l2_config(self, site: str) -> dict[str, dict[str, Any]]:
        default_range = {"lower": -2.0, "upper": 30.0}
        site_range = self.config.get("Fco2", {}).get("range_check")
        fields: dict[str, dict[str, Any]] = {
            "range_check": {
                "value": site_range or default_range,
                "source": "site" if site_range else "default",
                "default_value": default_range,
            }
        }
        exclusions = self.config.get("Fco2", {}).get("exclude_dates")
        if exclusions:
            fields["exclude_dates"] = {"value": exclusions, "source": "site"}
        corrections = self.config.get("Fco2", {}).get("absolute")
        if corrections:
            fields["absolute"] = {"value": corrections, "source": "site"}
        dependencies = self.config.get("Fco2", {}).get("dependency_check")
        if dependencies is not None:
            fields["dependency_check"] = {
                "value": dependencies,
                "source": "site",
                "default_value": None,
                "default_source": None,
            }
        return {
            "Fco2": {
                "fields": fields
            }
        }

    def applied_range_checks(self, site: str) -> dict[str, AppliedRange] | None:
        if self._applied_ranges is None:
            return None
        return {
            name: AppliedRange(
                lower=float(spec["lower"]),
                upper=float(spec["upper"]),
                source=str(spec["source"]),
            )
            for name, spec in self._applied_ranges.items()
        }

    def applied_exclude_dates(
        self, site: str
    ) -> dict[str, list[dict[str, Any]]] | None:
        if self._applied_exclusions is None:
            return None
        return {
            name: [dict(window) for window in windows]
            for name, windows in self._applied_exclusions.items()
        }

    def applied_absolute_corrections(
        self, site: str
    ) -> dict[str, list[dict[str, Any]]] | None:
        if self._applied_absolutes is None:
            return None
        return {
            name: [dict(window) for window in windows]
            for name, windows in self._applied_absolutes.items()
        }

    def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
        if self._applied_summary is None:
            return None
        summary: AppliedQCSummary = {
            "dataset_id": self._applied_summary["dataset_id"],
            "checks": {
                name: list(checks)
                for name, checks in self._applied_summary["checks"].items()
            },
            "flag_codes": dict(self._applied_summary["flag_codes"]),
        }
        if "dependency_checks" in self._applied_summary:
            summary["dependency_checks"] = {
                name: list(dependencies)
                for name, dependencies in self._applied_summary[
                    "dependency_checks"
                ].items()
            }
        return summary

    def save_l2_config(self, site: str, cfg: dict[str, Any], draft: bool = True) -> str:
        self.config = dict(cfg)
        return f"{site}:revision-1"

    def submit_run(self, site: str, level: str = "L2", mode: str = "build") -> str:
        job_id = "job-1"
        self.jobs[job_id] = {
            "job_id": job_id,
            "site": site,
            "level": level,
            "mode": mode,
            "status": "done",
            "error": None,
        }
        range_check = self.config.get("Fco2", {}).get(
            "range_check", {"lower": -2.0, "upper": 30.0}
        )
        self._applied_ranges = {}
        if self.config.get("Fco2", {}).get("range_check_enabled", True):
            self._applied_ranges["Fco2"] = {
                **range_check,
                "source": "site"
                if "range_check" in self.config.get("Fco2", {})
                else "default",
            }
        self._applied_exclusions = {
            variable: [
                {key: value for key, value in window.items() if key != "enabled"}
                for window in spec["exclude_dates"]
                if window.get("enabled", True)
            ]
            for variable, spec in self.config.items()
            if any(
                window.get("enabled", True) for window in spec.get("exclude_dates", [])
            )
        }
        self._applied_absolutes = {
            variable: [
                {key: value for key, value in window.items() if key != "enabled"}
                for window in spec["absolute"]
                if window.get("enabled", True)
            ]
            for variable, spec in self.config.items()
            if any(
                window.get("enabled", True) for window in spec.get("absolute", [])
            )
        }
        self._dataset_revision += 1
        checks: dict[str, list[str]] = {}
        for variable in set(self.config) | {"Fco2"}:
            spec = self.config.get(variable, {})
            checks[variable] = [
                check
                for check in FAKE_QC_FLAG_CODES
                if (
                    (check == "range_check" and variable in self._applied_ranges)
                    or (
                        check == "exclude_dates"
                        and variable in self._applied_exclusions
                    )
                    or (
                        check in {"flag_check", "dependency_check", "mad_filter"}
                        and spec.get(check) is not None
                    )
                )
            ]
        self._applied_summary = {
            "dataset_id": str(self._dataset_revision),
            "checks": checks,
            "flag_codes": dict(FAKE_QC_FLAG_CODES),
            "dependency_checks": {
                variable: list(spec["dependency_check"])
                for variable, spec in self.config.items()
                if spec.get("dependency_check") is not None
            },
        }
        return job_id

    def job_status(self, job_id: str) -> dict[str, Any]:
        return dict(self.jobs[job_id])

    def job_log(self, job_id: str) -> list[str]:
        return ["fake run complete"]

    def open_dataset(
        self,
        site: str,
        level: str,
        start: str | None = None,
        end: str | None = None,
    ) -> xr.Dataset:
        time = pd.date_range("2025-01-01", periods=10, freq="30min")
        ds = xr.Dataset(
            {
                "Fco2": ("time", np.arange(10, dtype=float)),
                "Fco2_QCFlag": ("time", np.zeros(10, dtype=int)),
            },
            coords={"time": time},
            attrs={
                "processing_level": level,
                "time_step": 30,
                **(
                    {"qc_summary_id": str(self._dataset_revision)}
                    if level == "L2"
                    else {}
                ),
            },
        )
        if start is not None or end is not None:
            ds = ds.sel(time=slice(start, end))
        return ds

    def export_nc(self, site: str, level: str, year: int) -> bytes:
        ds = annual_subset(self.open_dataset(site, level), site, level, year)
        buffer = io.BytesIO()
        ds.to_netcdf(buffer)
        return buffer.getvalue()
