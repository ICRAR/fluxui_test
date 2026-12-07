"""In-memory provider used by tests; no real data or fluxcore needed."""

from __future__ import annotations

import io
from typing import Any

import numpy as np
import pandas as pd
import xarray as xr

from .provider import annual_subset


class FakeProvider:
    """Minimal FluxProvider implementation for unit tests."""

    def __init__(self) -> None:
        self.config: dict[str, Any] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self._applied_ranges: dict[str, dict[str, Any]] | None = None
        self._applied_exclusions: dict[str, list[dict[str, Any]]] | None = None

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
        return {
            "Fco2": {
                "fields": fields
            }
        }

    def applied_range_checks(self, site: str) -> dict[str, dict[str, Any]] | None:
        if self._applied_ranges is None:
            return None
        return {name: dict(spec) for name, spec in self._applied_ranges.items()}

    def applied_exclude_dates(
        self, site: str
    ) -> dict[str, list[dict[str, Any]]] | None:
        if self._applied_exclusions is None:
            return None
        return {
            name: [dict(window) for window in windows]
            for name, windows in self._applied_exclusions.items()
        }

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
            attrs={"processing_level": level, "time_step": 30},
        )
        if start is not None or end is not None:
            ds = ds.sel(time=slice(start, end))
        return ds

    def export_nc(self, site: str, level: str, year: int) -> bytes:
        ds = annual_subset(self.open_dataset(site, level), site, level, year)
        buffer = io.BytesIO()
        ds.to_netcdf(buffer)
        return buffer.getvalue()
