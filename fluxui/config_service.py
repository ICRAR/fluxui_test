"""Persistence and L2 job orchestration for the Config pane."""

from __future__ import annotations

from collections.abc import Callable

from nicegui import ui

from .chart import variable_metadata
from .config_logic import (
    dependency_draft_changes,
    range_draft_changes,
    update_absolute_corrections,
    update_dependency_checks,
    update_exclude_dates,
    update_range_enabled,
    update_range_overrides,
)
from .provider import FluxProvider
from .qc_summary import provider_applied_qc_summary
from .types import JobStatusLabel
from .viewer_state import ViewerState


class ConfigService:
    """Own draft persistence and L2 job lifecycle independently of rendering."""

    def __init__(
        self,
        provider: FluxProvider,
        site: str,
        state: ViewerState,
        refresh: Callable[..., None],
    ) -> None:
        self.provider = provider
        self.site = site
        self.state = state
        self.refresh = refresh

    def save_draft(self, job_status: JobStatusLabel) -> bool:
        """Persist the current draft edits and refresh editor-derived state."""
        try:
            range_changes = range_draft_changes(self.state.range_drafts)
            dependency_changes = dependency_draft_changes(
                self.state.dependency_drafts
            )
            if (
                not range_changes
                and not dependency_changes
                and not self.state.exclusion_drafts
                and not self.state.absolute_drafts
            ):
                return True
            config = self.provider.load_l2_config(self.site)
            config = update_range_overrides(config, range_changes)
            config = update_range_enabled(config, self.state.range_drafts)
            config = update_dependency_checks(config, dependency_changes)
            config = update_exclude_dates(config, self.state.exclusion_drafts)
            config = update_absolute_corrections(config, self.state.absolute_drafts)
            revision = self.provider.save_l2_config(
                self.site, config, draft=True
            )
        except (OSError, TypeError, ValueError) as exc:
            ui.notify(str(exc), type="warning")
            return False

        self.state.range_drafts.clear()
        self.state.dependency_drafts.clear()
        self.state.exclusion_drafts.clear()
        self.state.absolute_drafts.clear()
        self.state.resolved_config = self.provider.resolved_l2_config(self.site)
        self.state.overrides = self.provider.load_l2_config(self.site)
        job_status.set_text(f"Draft saved ({revision}).")
        self.refresh(rebuild_checks=True)
        return True

    def apply(self, job_status: JobStatusLabel) -> None:
        """Save drafts, submit L2, and refresh shared state on success."""
        if not self.save_draft(job_status):
            return
        try:
            job_id = self.provider.submit_run(self.site, "L2", "build")
        except ValueError as exc:
            ui.notify(f"Could not start L2 run: {exc}", type="negative")
            return
        job_status.set_text("L2 run queued.")

        def poll_job() -> None:
            try:
                status = self.provider.job_status(job_id)
            except ValueError as exc:
                job_status.set_text(f"Could not read L2 job status: {exc}")
                ui.notify("Could not read L2 job status.", type="negative")
                return
            if status["status"] in {"queued", "running"}:
                job_status.set_text(f"L2 run {status['status']}...")
                ui.timer(1.0, poll_job, once=True)
                return
            if status["status"] != "done":
                job_status.set_text(
                    f"L2 run failed: {status.get('error') or 'Unknown error'}"
                )
                ui.notify("L2 run failed; see job status.", type="negative")
                return

            try:
                l2 = self.provider.open_dataset(self.site, "L2")
            except (FileNotFoundError, ValueError) as exc:
                job_status.set_text(f"Could not reload L2 data: {exc}")
                ui.notify("L2 finished, but the dataset could not be reloaded.")
                return
            try:
                l1 = self.provider.open_dataset(self.site, "L1")
            except Exception:  # noqa: BLE001 - L1 overlay is optional
                l1 = None

            self.state.l2 = l2
            self.state.l1 = l1
            self.state.meta = variable_metadata(l2)
            self.state.resolved_config = self.provider.resolved_l2_config(
                self.site
            )
            self.state.applied_ranges = self.provider.applied_range_checks(
                self.site
            )
            self.state.applied_exclusions = self.provider.applied_exclude_dates(
                self.site
            )
            self.state.applied_absolutes = (
                self.provider.applied_absolute_corrections(self.site)
            )
            self.state.applied_summary = provider_applied_qc_summary(
                self.provider, self.site
            )
            self.state.overrides = self.provider.load_l2_config(self.site)
            self.refresh(rebuild_checks=True)
            job_status.set_text("L2 run complete; dataset refreshed.")
            ui.notify("L2 checks applied.")

        ui.timer(1.0, poll_job, once=True)
