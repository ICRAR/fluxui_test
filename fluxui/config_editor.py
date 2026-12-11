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
    selected_check_variables,
)
from .exclusion_editor import render_exclusion_rows
from .provider import FluxProvider
from .range_editor import render_range_row
from .theme import MAUVE_BARK, SILVER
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
        range_drafts = self.state.range_drafts
        exclusion_drafts = self.state.exclusion_drafts
        overrides = self.state.overrides
        checks_editor.clear()
        if applied_ranges is None or applied_exclusions is None:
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
        grid_style = (
            "min-width: max(100%, 1200px); display: grid; "
            "grid-template-columns: 72px 175px minmax(36rem, 1fr) 160px 100px; "
            "align-items: center; column-gap: 8px;"
        )

        def variable_settings_differ(variable: str) -> bool:
            if applied_ranges is None or applied_exclusions is None:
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

            draft_windows = exclusion_drafts.get(variable)
            if draft_windows is not None:
                current_windows = draft_windows
            else:
                current_windows = (
                    (overrides.get(variable) or {}).get("exclude_dates") or []
                )
            return check_settings_differ(
                current_range,
                current_windows,
                applied_ranges.get(variable),
                applied_exclusions.get(variable, []),
            )




        with checks_editor:
            if not variables:
                ui.label("Select variables to see their L2 checks.").classes(
                    "text-sm text-gray-500"
                )
            else:
                table_frame = ui.column().classes(
                    "w-full flex-1 min-h-0 gap-0 overflow-visible"
                ).style("min-width: max(100%, 1200px);")
                with table_frame:
                    with ui.row().classes(
                        "w-full items-center shrink-0"
                    ).style(
                        f"{grid_style} min-height: 34px; padding-left: 12px; "
                        "background: color-mix(in srgb, #A5978B 72%, white); "
                        f"border-bottom: 1px solid {MAUVE_BARK}; "
                        f"color: {MAUVE_BARK};"
                    ):
                        ui.label("Enabled").classes("text-xs font-semibold")
                        ui.label("Type").classes("text-xs font-semibold")
                        ui.label("Settings").classes("text-xs font-semibold")
                        ui.label("Source").classes("text-xs font-semibold")
                        ui.label("Action").classes("text-xs font-semibold")

                    checks_scroll = ui.column().classes(
                        "w-full flex-1 min-h-0 gap-0 overflow-y-auto "
                        "overflow-x-hidden"
                    ).style("min-width: max(100%, 1200px);")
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
                            saved_windows = (overrides.get(variable) or {}).get(
                                "exclude_dates", []
                            ) or []
                            draft_windows = exclusion_drafts.get(variable)
                            initial_windows = (
                                draft_windows
                                if draft_windows is not None
                                else [dict(window) for window in saved_windows]
                            )
                            applied_windows = (applied_exclusions or {}).get(
                                variable, []
                            )
                            source_text = (
                                "Site override (draft)"
                                if draft_windows is not None
                                else "Site override"
                                if saved_windows
                                else "No site override"
                            )
                            caption_parts = []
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
                            else:
                                caption_parts.append("No checks configured")

                            base_caption = " · ".join(caption_parts)
                            indicator_state: dict[str, Any] = {
                                "variable": variable,
                                "base_caption": base_caption,
                                "expansion": None,
                            }

                            def update_group_caption(
                                state: dict[str, Any] = indicator_state,
                            ) -> None:
                                caption = state["base_caption"]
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
                            ).style(
                                "min-width: max(100%, 1200px); "
                                f"background: color-mix(in srgb, {SILVER} "
                                "18%, white); "
                                "border: 0; border-radius: 0;"
                            )
                            indicator_state["expansion"] = expansion
                            with expansion:
                                if has_range:
                                    render_range_row(
                                        self, variable, update_group_caption, grid_style
                                    )
                                render_exclusion_rows(
                                    self,
                                    variable,
                                    initial_windows,
                                    applied_windows,
                                    source_text,
                                    update_group_caption,
                                    grid_style,
                                )
