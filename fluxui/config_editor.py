"""Bottom Config pane rendering and check-edit interactions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui
from nicegui.elements.checkbox import Checkbox
from nicegui.elements.column import Column
from nicegui.elements.input import Input
from nicegui.elements.label import Label
from nicegui.elements.select import Select

from .config_logic import (
    check_settings_differ,
    current_date_windows,
    date_window_row_state,
    dependency_settings_differ,
    effective_dependency_checks,
    selected_check_variables,
)
from .dependency_editor import render_dependency_row
from .exclusion_editor import (
    _ABSOLUTE_WINDOW_LABELS,
    _EXCLUSION_WINDOW_LABELS,
    render_date_window_rows,
)
from .provider import FluxProvider
from .range_editor import render_range_row
from .viewer_state import ViewerState


class ConfigEditor:
    """Own the rendering and draft interactions for the bottom Config pane."""

    def __init__(
        self,
        provider: FluxProvider,
        site: str,
        checks_editor: Column,
        applied_status: Label,
        state: ViewerState,
        variable_control: Select,
        start_control: Input,
        end_control: Input,
        show_flagged_control: Checkbox,
    ) -> None:
        self.provider = provider
        self.site = site
        self.checks_editor = checks_editor
        self.applied_status = applied_status
        self.state: ViewerState = state
        self.variable_control = variable_control
        self.start_control = start_control
        self.end_control = end_control
        self.show_flagged_control = show_flagged_control
        self.refresh_callback: Callable[..., None] = lambda **_kwargs: None

    def bind_refresh(self, callback: Callable[..., None]) -> None:
        """Connect the page-level refresh callback."""
        self.refresh_callback = callback

    def render(self, selected: str | list[str] | None) -> None:
        """Render all configured checks for the selected variable."""
        provider = self.provider
        site = self.site
        checks_editor = self.checks_editor
        applied_status = self.applied_status
        resolved_config = self.state.resolved_config
        applied_ranges = self.state.applied_ranges
        applied_exclusions = self.state.applied_exclusions
        applied_absolutes = self.state.applied_absolutes
        applied_summary = self.state.applied_summary
        range_drafts = self.state.range_drafts
        exclusion_drafts = self.state.exclusion_drafts
        absolute_drafts = self.state.absolute_drafts
        dependency_drafts = self.state.dependency_drafts
        overrides = self.state.overrides
        checks_editor.clear()
        dependency_details_missing = (
            applied_summary is not None
            and "dependency_checks" not in applied_summary
            and any(
                "dependency_check" in names
                for names in applied_summary["checks"].values()
            )
        )
        if (
            applied_ranges is None
            or applied_exclusions is None
            or applied_absolutes is None
            or dependency_details_missing
        ):
            applied_status.set_text(
                "Some applied check details were not recorded for this "
                "dataset. Run L2 to record them."
            )
            applied_status.set_visibility(True)
        else:
            applied_status.set_visibility(False)

        overrides = provider.load_l2_config(site)
        self.state.overrides = overrides
        variables = selected_check_variables(selected)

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

            differs = check_settings_differ(
                current_range,
                current_date_windows(
                    variable, "exclude_dates", exclusion_drafts, overrides
                ),
                applied_ranges.get(variable),
                applied_exclusions.get(variable, []),
                current_corrections=current_date_windows(
                    variable, "absolute", absolute_drafts, overrides
                ),
                applied_corrections=applied_absolutes.get(variable, []),
            )
            applied_dependencies = (
                applied_summary.get("dependency_checks")
                if applied_summary is not None
                else None
            )
            if applied_dependencies is not None:
                differs = differs or dependency_settings_differ(
                    effective_dependency_checks(
                        variable,
                        resolved_config,
                        overrides,
                        dependency_drafts,
                    ),
                    applied_dependencies.get(variable, []),
                )
            return differs

        with checks_editor:
            if not variables:
                ui.label("Select variables to see their L2 checks.").classes(
                    "text-sm text-gray-500"
                )
            else:
                table_frame = ui.column().classes(
                    "config-table w-full flex-1 min-h-0 gap-0 overflow-visible"
                )
                with table_frame:
                    with ui.row().classes(
                        "config-table-header w-full items-center shrink-0"
                    ):
                        ui.label("Enabled").classes("text-xs font-semibold")
                        ui.label("Type").classes("text-xs font-semibold")
                        ui.label("Settings").classes("text-xs font-semibold")
                        ui.label("Source").classes("text-xs font-semibold")
                        ui.label("Action").classes("text-xs font-semibold")

                    checks_scroll = ui.column().classes(
                        "config-table-scroll w-full flex-1 min-h-0 gap-0 "
                        "overflow-y-auto "
                        "overflow-x-hidden"
                    )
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
                            exclusion_state = date_window_row_state(
                                variable, "exclude_dates", exclusion_drafts,
                                overrides, applied_exclusions,
                                _EXCLUSION_WINDOW_LABELS,
                            )
                            absolute_state = date_window_row_state(
                                variable, "absolute", absolute_drafts,
                                overrides, applied_absolutes,
                                _ABSOLUTE_WINDOW_LABELS,
                            )
                            initial_dependencies = effective_dependency_checks(
                                variable,
                                resolved_config,
                                overrides,
                                dependency_drafts,
                            )
                            initial_windows = exclusion_state["initial_windows"]
                            initial_absolutes = absolute_state["initial_windows"]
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
                            base_caption_parts = list(caption_parts)
                            if initial_dependencies:
                                caption_parts.append("Dependency check")
                            if not caption_parts:
                                caption_parts.append("No checks configured")

                            base_caption = " · ".join(caption_parts)
                            indicator_state: dict[str, Any] = {
                                "variable": variable,
                                "base_caption_parts": base_caption_parts,
                                "expansion": None,
                            }

                            def update_group_caption(
                                state: dict[str, Any] = indicator_state,
                            ) -> None:
                                caption_parts = list(state["base_caption_parts"])
                                if effective_dependency_checks(
                                    state["variable"],
                                    resolved_config,
                                    overrides,
                                    dependency_drafts,
                                ):
                                    caption_parts.append("Dependency check")
                                if not caption_parts:
                                    caption_parts.append("No checks configured")
                                caption = " · ".join(caption_parts)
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
                            )
                            indicator_state["expansion"] = expansion
                            with expansion:
                                render_date_window_rows(
                                    self,
                                    variable,
                                    absolute_drafts,
                                    initial_absolutes,
                                    absolute_state["applied_windows"],
                                    applied_absolutes,
                                    absolute_state["source_text"],
                                    update_group_caption,
                                    _ABSOLUTE_WINDOW_LABELS,
                                )
                                if has_range:
                                    render_range_row(
                                        self, variable, update_group_caption
                                    )
                                render_date_window_rows(
                                    self,
                                    variable,
                                    exclusion_drafts,
                                    initial_windows,
                                    exclusion_state["applied_windows"],
                                    applied_exclusions,
                                    exclusion_state["source_text"],
                                    update_group_caption,
                                    _EXCLUSION_WINDOW_LABELS,
                                )
                                render_dependency_row(
                                    self, variable, update_group_caption
                                )
