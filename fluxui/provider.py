"""Provider contract for the fluxui demo.

The UI depends only on this Protocol. The local demo implements it with
LocalProvider; a hosted deployment can later supply a TERN-backed provider
without changing the UI.
"""

from __future__ import annotations

from typing import Any, NotRequired, Protocol, TypedDict, runtime_checkable

import xarray as xr

from .types import AppliedRange


class AppliedQCSummary(TypedDict):
    """Checks and flag codes recorded for one specific L2 dataset."""

    dataset_id: str
    checks: dict[str, list[str]]
    flag_codes: dict[str, int]
    dependency_checks: NotRequired[dict[str, list[str]]]


def annual_subset(
    dataset: xr.Dataset, site: str, level: str, year: int
) -> xr.Dataset:
    """Select records from one calendar year or report that none exist."""
    subset = dataset.isel(time=dataset["time"].dt.year == year)
    if subset.sizes.get("time", 0) == 0:
        raise ValueError(f"No {level} records for {site} in {year}")
    return subset


class FluxProvider(Protocol):
    """The seam between the UI and the processing/storage layer.

    Providers may additionally implement AppliedQCSummaryProvider; the UI
    treats that as an optional capability so older providers still work.
    """

    def list_sites(self) -> list[str]:
        """Return site names the user may open."""
        ...

    def load_l2_config(self, site: str) -> dict[str, Any]:
        """Return the site's saved L2 QC overrides as a mapping."""
        ...

    def resolved_l2_config(self, site: str) -> dict[str, dict[str, Any]]:
        """Return effective checks per variable, tagged by source."""
        ...

    def applied_range_checks(self, site: str) -> dict[str, AppliedRange] | None:
        """Return the checks recorded for the built L2 dataset, if available."""
        ...

    def applied_exclude_dates(
        self, site: str
    ) -> dict[str, list[dict[str, Any]]] | None:
        """Return date exclusions recorded for the built L2 dataset, if available."""
        ...

    def applied_absolute_corrections(
        self, site: str
    ) -> dict[str, list[dict[str, Any]]] | None:
        """Return absolute corrections recorded for the built L2 dataset."""
        ...

    def save_l2_config(self, site: str, cfg: dict[str, Any], draft: bool = True) -> str:
        """Save L2 QC config; return a revision id."""
        ...

    def submit_run(self, site: str, level: str, mode: str = "build") -> str:
        """Submit an asynchronous run; return a job id."""
        ...

    def job_status(self, job_id: str) -> dict[str, Any]:
        """Return the current job state."""
        ...

    def job_log(self, job_id: str) -> list[str]:
        """Return the job's log lines."""
        ...

    def open_dataset(
        self,
        site: str,
        level: str,
        start: str | None = None,
        end: str | None = None,
    ) -> xr.Dataset:
        """Open a read-only dataset for plotting."""
        ...

    def export_nc(self, site: str, level: str, year: int) -> bytes:
        """Return a calendar year's NetCDF export, or raise if it has no records."""
        ...


@runtime_checkable
class AppliedQCSummaryProvider(Protocol):
    """Optional capability: per-check QC metadata for the built L2 dataset."""

    def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
        """Return the checks and flag codes recorded for the built dataset."""
        ...
