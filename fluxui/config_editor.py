"""Bottom Config pane rendering and check-edit interactions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import xarray as xr
from nicegui import ui

from .chart import (
    chart_data_bounds,
    provider_applied_qc_summary,
    variable_metadata,
)
from .chart_interactions import (
    range_line_position_javascript,
    range_visibility_javascript,
)
from .config_logic import (
    check_settings_differ,
    datetime_local_input_value,
    drag_edit_bounds,
    effective_range_bounds,
    graph_range_bounds,
    needs_range_chart_refresh,
    range_draft_changes,
    range_draft_has_bounds,
    selected_check_variables,
    update_exclude_dates,
    update_range_enabled,
    update_range_overrides,
)
from .provider import AppliedQCSummary, FluxProvider
from .theme import MAUVE_BARK, SILVER
from .ui_common import add_action_button, add_help_button


class ConfigEditor:
    """Own the rendering and draft interactions for the bottom Config pane."""

    def __init__(
        self, provider: FluxProvider, site: str, checks_editor: Any,
        applied_status: Any, l2: xr.Dataset, l1: xr.Dataset | None,
        resolved_config: dict[str, dict[str, Any]],
        applied_ranges: dict[str, dict[str, Any]] | None,
        applied_exclusions: dict[str, list[dict[str, Any]]] | None,
        applied_summary: AppliedQCSummary | None,
        range_drafts: dict[str, dict[str, Any]],
        exclusion_drafts: dict[str, list[dict[str, Any]]],
        range_visibility: dict[str, bool], overrides: dict[str, Any],
        chart_ref: dict[str, Any], chart_has_range_graphics: dict[str, bool],
        variable_control: Any, start_control: Any, end_control: Any,
        show_flagged_control: Any,
    ) -> None:
        self.provider = provider
        self.site = site
        self.checks_editor = checks_editor
        self.applied_status = applied_status
        self.l2 = l2
        self.l1 = l1
        self.resolved_config = resolved_config
        self.applied_ranges = applied_ranges
        self.applied_exclusions = applied_exclusions
        self.applied_summary = applied_summary
        self.range_drafts = range_drafts
        self.exclusion_drafts = exclusion_drafts
        self.range_visibility = range_visibility
        self.overrides = overrides
        self.chart_ref = chart_ref
        self.chart_has_range_graphics = chart_has_range_graphics
        self.variable_control = variable_control
        self.start_control = start_control
        self.end_control = end_control
        self.show_flagged_control = show_flagged_control
        self.refresh_callback: Callable[..., None] = lambda **_kwargs: None
        self.config_saved_callback: Callable[
            [dict[str, dict[str, Any]], dict[str, Any]], None
        ] = lambda _resolved, _overrides: None

    def bind_refresh(
        self,
        callback: Callable[..., None],
        config_saved_callback: Callable[
            [dict[str, dict[str, Any]], dict[str, Any]], None
        ],
    ) -> None:
        """Connect page-level refresh and saved-config state callbacks."""
        self.refresh_callback = callback
        self.config_saved_callback = config_saved_callback

    def save_draft(self, job_status: Any) -> bool:
        """Persist only the current Config pane drafts."""
        try:
            range_changes = range_draft_changes(self.range_drafts)
            if not range_changes and not self.exclusion_drafts:
                return True
            config = self.provider.load_l2_config(self.site)
            config = update_range_overrides(config, range_changes)
            config = update_range_enabled(config, self.range_drafts)
            config = update_exclude_dates(config, self.exclusion_drafts)
            revision = self.provider.save_l2_config(
                self.site, config, draft=True
            )
        except (OSError, TypeError, ValueError) as exc:
            ui.notify(str(exc), type="warning")
            return False

        self.range_drafts.clear()
        self.exclusion_drafts.clear()
        self.resolved_config = self.provider.resolved_l2_config(self.site)
        self.overrides = self.provider.load_l2_config(self.site)
        self.config_saved_callback(self.resolved_config, self.overrides)
        job_status.set_text(f"Draft saved ({revision}).")
        self.refresh_callback(rebuild_checks=True)
        return True

    def apply(
        self,
        job_status: Any,
        on_reloaded: Callable[..., None],
    ) -> None:
        """Save the draft, start L2, and refresh after a successful build."""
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

            self.l2 = l2
            self.l1 = l1
            self.resolved_config = self.provider.resolved_l2_config(self.site)
            self.applied_ranges = self.provider.applied_range_checks(self.site)
            self.applied_exclusions = self.provider.applied_exclude_dates(
                self.site
            )
            self.applied_summary = provider_applied_qc_summary(
                self.provider, self.site
            )
            self.overrides = self.provider.load_l2_config(self.site)
            on_reloaded(
                l2,
                l1,
                variable_metadata(l2),
                self.resolved_config,
                self.applied_ranges,
                self.applied_exclusions,
                self.applied_summary,
                self.overrides,
            )
            self.refresh_callback(rebuild_checks=True)
            job_status.set_text("L2 run complete; dataset refreshed.")
            ui.notify("L2 checks applied.")

        ui.timer(1.0, poll_job, once=True)

    def render(self, selected: str | list[str] | None) -> None:
        """Render all configured checks for the selected variable."""
        provider = self.provider
        site = self.site
        checks_editor = self.checks_editor
        applied_status = self.applied_status
        l2 = self.l2
        l1 = self.l1
        resolved_config = self.resolved_config
        applied_ranges = self.applied_ranges
        applied_exclusions = self.applied_exclusions
        applied_summary = self.applied_summary
        range_drafts = self.range_drafts
        exclusion_drafts = self.exclusion_drafts
        range_visibility = self.range_visibility
        overrides = self.overrides
        chart_ref = self.chart_ref
        chart_has_range_graphics = self.chart_has_range_graphics
        var_select = self.variable_control
        start_date = self.start_control
        end_date = self.end_control
        show_flagged = self.show_flagged_control
        refresh = self.refresh_callback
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
        self.overrides = overrides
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

        def render_range_row(
            variable: str,
            update_group_caption: Callable[[], None],
        ) -> None:
            fields = resolved_config.get(variable, {}).get("fields", {})
            range_info = fields.get("range_check")
            current = range_info["value"] if range_info else None
            default = range_info.get("default_value") if range_info else None
            applied = (applied_ranges or {}).get(variable)

            bounds = effective_range_bounds(
                variable, resolved_config, overrides, range_drafts
            )
            draft = range_drafts.get(variable)
            if draft is not None:
                use_default = draft["use_default"]
                source = (
                    "default"
                    if use_default and default is not None
                    else "none"
                    if use_default
                    else "site"
                )
            elif current is None:
                source = "site" if bounds is not None else "none"
                use_default = source != "site"
            else:
                source = range_info["source"]
                use_default = source != "site"
            initial = bounds

            if draft is not None:
                source_label_text = (
                    "Site override (draft)"
                    if not use_default
                    else "Fluxcore default (draft)"
                    if default is not None
                    else "No range check (draft)"
                )
            elif current is None:
                source_label_text = (
                    "Site override" if source == "site" else "No range check"
                )
            else:
                source_label_text = (
                    "Site override" if source == "site" else "Fluxcore default"
                )

            state: dict[str, Any] = {"use_default": use_default}
            enabled = (
                draft.get("enabled", True)
                if draft is not None
                else (overrides.get(variable) or {}).get(
                    "range_check_enabled", True
                )
            )
            range_help = (
                "Flags values below the lower bound or above the "
                "upper bound. Values equal to either bound are retained."
            )
            if applied_ranges is None:
                range_help += (
                    "\n\nApplied range details were not recorded for "
                    "this dataset."
                )
            elif applied is None:
                range_help += (
                    "\n\nNo range check was applied to the loaded dataset."
                )
            else:
                range_help += (
                    "\n\nApplied to the loaded dataset: "
                    f"[{applied['lower']}, {applied['upper']}] "
                    f"({applied['source']})."
                )
            with ui.card().classes("w-full px-2 py-1").style(
                f"{grid_style} min-width: 0; width: 100%; "
                "padding-left: 12px;"
            ):
                enabled_checkbox = ui.checkbox(value=enabled).props(
                    f'aria-label="Enable range check for {variable}"'
                )
                enabled_checkbox.tooltip(
                    "Enable or disable this range check on the next L2 run."
                )
                with ui.row().classes("items-center no-wrap gap-1"):
                    ui.label("Range check").classes("text-sm whitespace-nowrap")
                    add_help_button(
                        "Range check",
                        range_help,
                        tooltip_text="Range check behavior and applied bounds",
                    )

                with ui.row().classes("w-full items-center no-wrap gap-2"):
                    lower_input = ui.number(
                        label="Lower",
                        value=initial.get("lower") if initial else None,
                    ).props("dense step=0.01").classes("flex-1 config-input")
                    upper_input = ui.number(
                        label="Upper",
                        value=initial.get("upper") if initial else None,
                    ).props("dense step=0.01").classes("flex-1 config-input")
                if source != "site":
                    lower_input.disable()
                    upper_input.disable()
                source_label = ui.label(source_label_text).classes(
                    "text-sm whitespace-nowrap"
                )
                state["lower"] = lower_input
                state["upper"] = upper_input

                def persist_bound_change(
                    bound: str,
                    variable_name: str = variable,
                    row_state: dict[str, Any] = state,
                ) -> None:
                    other = "upper" if bound == "lower" else "lower"
                    edited_value = row_state[bound].value
                    other_value = row_state[other].value
                    if edited_value is not None:
                        edited_value = round(float(edited_value), 2)
                        if row_state[bound].value != edited_value:
                            row_state[bound].set_value(edited_value)
                    if other_value is not None:
                        other_value = float(other_value)
                    values = {bound: edited_value, other: other_value}
                    lower = values["lower"]
                    upper = values["upper"]
                    if (
                        lower is not None
                        and upper is not None
                        and lower >= upper
                    ):
                        ui.notify(
                            "Range lower bound must be less than the upper bound",
                            type="warning",
                        )
                        return
                    range_drafts[variable_name] = {
                        "use_default": row_state["use_default"],
                        "lower": lower,
                        "upper": upper,
                        "edited_bound": bound,
                        "enabled": enabled_checkbox.value,
                    }
                    update_group_caption()
                    if not range_draft_has_bounds(range_drafts[variable_name]):
                        return
                    # Bound-only edits update the active chart to preserve dataZoom.
                    chart = chart_ref.get(variable_name)
                    start = start_date.value
                    end = end_date.value
                    if chart is None or not start or not end:
                        refresh()
                        return
                    bounds = drag_edit_bounds(
                        variable_name,
                        graph_range_bounds(
                            variable_name,
                            applied_ranges,
                            range_drafts,
                            resolved_config,
                            overrides,
                        ),
                        resolved_config,
                        overrides,
                        range_drafts,
                    )
                    if bounds is None:
                        refresh()
                        return
                    if needs_range_chart_refresh(
                        chart_has_range_graphics.get(variable_name, False),
                        bounds,
                    ):
                        refresh()
                        return
                    ui.run_javascript(
                        range_line_position_javascript(
                            chart.id,
                            bound,
                            float(bounds[bound]),
                            bounds,
                            chart_data_bounds(
                                l2,
                                l1,
                                [variable_name],
                                start,
                                end,
                                bool(show_flagged.value),
                                applied=applied_summary,
                            ),
                            range_visibility.get(variable_name, True),
                        )
                    )

                def persist_draft(
                    variable_name: str = variable,
                    row_state: dict[str, Any] = state,
                ) -> None:
                    lower = row_state["lower"].value
                    upper = row_state["upper"].value
                    range_drafts[variable_name] = {
                        "use_default": row_state["use_default"],
                        "lower": lower,
                        "upper": upper,
                        "enabled": enabled_checkbox.value,
                    }
                    update_group_caption()
                    refresh()

                def persist_input_change(
                    _event: Any,
                    bound: str,
                ) -> None:
                    persist_bound_change(bound)

                lower_input.on_value_change(
                    lambda event: persist_input_change(event, "lower")
                )
                upper_input.on_value_change(
                    lambda event: persist_input_change(event, "upper")
                )
                enabled_checkbox.on_value_change(lambda _event: persist_draft())

                with ui.row().classes("items-center no-wrap gap-1"):
                    lines_visible = range_visibility.get(variable, True)
                    visibility_button = add_action_button(
                        "visibility" if lines_visible else "visibility_off",
                        (
                            "Hide range lines"
                            if lines_visible
                            else "Show range lines"
                        ),
                    )

                    def toggle_range_visibility(
                        _event: Any,
                        variable_name: str = variable,
                        button: Any = visibility_button,
                    ) -> None:
                        visible = not range_visibility.get(variable_name, True)
                        range_visibility[variable_name] = visible
                        button.set_icon(
                            "visibility" if visible else "visibility_off"
                        )
                        button.props(
                            f'aria-label="'
                            f'{"Hide" if visible else "Show"} range lines"'
                        )
                        button.tooltip(
                            "Hide range lines" if visible else "Show range lines"
                        )
                        chart = chart_ref.get(variable_name)
                        if chart is not None:
                            start = start_date.value
                            end = end_date.value
                            if not start or not end:
                                return
                            data_bounds = chart_data_bounds(
                                l2,
                                l1,
                                [variable_name],
                                start,
                                end,
                                bool(show_flagged.value),
                                applied=applied_summary,
                            )
                            bounds = graph_range_bounds(
                                variable_name,
                                applied_ranges,
                                range_drafts,
                                resolved_config,
                                overrides,
                            )
                            ui.run_javascript(
                                range_visibility_javascript(
                                    chart.id,
                                    visible,
                                    data_bounds,
                                    bounds,
                                )
                            )

                    visibility_button.on_click(toggle_range_visibility)

                    if state["use_default"]:
                        override_button = add_action_button(
                            "edit", "Override for site"
                        )

                        def enable_override(
                            _event: Any,
                            row_state: dict[str, Any] = state,
                            lower: Any = lower_input,
                            upper: Any = upper_input,
                            button: Any = override_button,
                            label: Any = source_label,
                            variable_name: str = variable,
                        ) -> None:
                            row_state["use_default"] = False
                            lower.enable()
                            upper.enable()
                            button.disable()
                            label.set_text("Site override (draft)")
                            range_drafts[variable_name] = {
                                "use_default": False,
                                "lower": lower.value,
                                "upper": upper.value,
                                "enabled": enabled_checkbox.value,
                            }
                            update_group_caption()
                            refresh()

                        override_button.on_click(enable_override)
                    else:
                        reset_label = (
                            "Use Fluxcore default"
                            if default is not None
                            else "Remove site override"
                        )
                        reset_button = add_action_button(
                            "restore"
                            if default is not None
                            else "delete_outline",
                            reset_label,
                        )

                        def reset_override(
                            _event: Any,
                            row_state: dict[str, Any] = state,
                            lower: Any = lower_input,
                            upper: Any = upper_input,
                            label: Any = source_label,
                            inherited: dict[str, Any] | None = default,
                            save_draft: Any = persist_draft,
                        ) -> None:
                            row_state["use_default"] = True
                            if inherited is not None:
                                lower.set_value(inherited["lower"])
                                upper.set_value(inherited["upper"])
                            else:
                                lower.set_value(None)
                                upper.set_value(None)
                            lower.disable()
                            upper.disable()
                            label.set_text(
                                "Fluxcore default (draft)"
                                if inherited is not None
                                else "No range check (draft)"
                            )
                            save_draft()

                        reset_button.on_click(reset_override)

        def applied_exclusion_help(
            windows: list[dict[str, Any]],
        ) -> str:
            description = (
                "Bounds are inclusive local times without timezone offsets. "
                "A blank bound is unbounded; if both are blank, all dates "
                "are excluded."
            )
            if applied_exclusions is None:
                return description + (
                    "\n\nApplied exclusion details were not recorded for "
                    "this dataset."
                )
            if not windows:
                return description + (
                    "\n\nNo date exclusions were applied to the loaded dataset."
                )

            details = []
            for index, window in enumerate(windows, start=1):
                start_value = window.get("start")
                end_value = window.get("end")
                start_text = (
                    start_value.isoformat(sep=" ")
                    if isinstance(start_value, datetime)
                    else str(start_value or "unbounded")
                )
                end_text = (
                    end_value.isoformat(sep=" ")
                    if isinstance(end_value, datetime)
                    else str(end_value or "unbounded")
                )
                detail = f"{index}. {start_text} to {end_text}"
                comment = window.get("comment")
                if comment:
                    detail += f" — {comment}"
                details.append(detail)
            return (
                description
                + "\n\nApplied to the loaded dataset:\n"
                + "\n".join(details)
            )

        def render_exclusion_rows(
            variable: str,
            initial_windows: list[dict[str, Any]],
            applied_windows: list[dict[str, Any]],
            source_text: str,
            update_group_caption: Callable[[], None],
        ) -> None:
            window_widgets: list[dict[str, Any]] = []
            date_help = applied_exclusion_help(applied_windows)

            def persist_exclusion_draft(
                variable_name: str,
                controls: list[dict[str, Any]],
            ) -> None:
                exclusion_drafts[variable_name] = [
                    {
                        "start": item["start"].value,
                        "end": item["end"].value,
                        "comment": item["comment"].value,
                        "enabled": item["enabled"].value,
                    }
                    for item in controls
                ]
                update_group_caption()

            def add_exclusion_window(
                _event: Any,
                variable_name: str = variable,
                widgets: list[dict[str, Any]] = window_widgets,
            ) -> None:
                persist_exclusion_draft(variable_name, widgets)
                exclusion_drafts[variable_name].append(
                    {"start": "", "end": "", "comment": "", "enabled": True}
                )
                self.render(var_select.value or [])

            if not initial_windows:
                with ui.card().classes("w-full px-2 py-1").style(
                    f"{grid_style} min-width: 0; width: 100%; "
                    "padding-left: 12px;"
                ):
                    ui.label("")
                    with ui.row().classes("items-center no-wrap gap-1"):
                        ui.label("Date exclusions").classes(
                            "text-sm whitespace-nowrap"
                        )
                        add_help_button(
                            "Date exclusions",
                            date_help,
                            tooltip_text=(
                                "Date exclusion behavior and applied windows"
                            ),
                        )
                    ui.label("No exclusion windows").classes(
                        "text-sm text-gray-500"
                    )
                    ui.label(source_text).classes("text-sm whitespace-nowrap")
                    add_button = add_action_button(
                        "add", f"Add exclusion window for {variable}"
                    )
                    add_button.on_click(add_exclusion_window)
                return

            for window_index, window in enumerate(initial_windows):
                with ui.card().classes("w-full px-2 py-1").style(
                    f"{grid_style} min-width: 0; width: 100%; "
                    "padding-left: 12px;"
                ):
                    enabled_checkbox = ui.checkbox(
                        value=window.get("enabled", True)
                    ).props(
                        f'aria-label="Enable exclusion window '
                        f'{window_index + 1} for {variable}"'
                    )
                    enabled_checkbox.tooltip(
                        "Enable or disable this exclusion window "
                        "on the next L2 run."
                    )
                    with ui.row().classes("items-center no-wrap gap-1"):
                        ui.label("Date exclusions").classes(
                            "text-sm whitespace-nowrap"
                        )
                        add_help_button(
                            "Date exclusions",
                            date_help,
                            tooltip_text=(
                                "Date exclusion behavior and applied windows"
                            ),
                        )
                    with ui.row().classes(
                        "w-full items-center no-wrap gap-2"
                    ):
                        start_input = ui.input(
                            "Start",
                            value=datetime_local_input_value(
                                window.get("start")
                            ),
                        ).props("type=datetime-local step=any dense").classes(
                            "flex-1 config-input"
                        ).style("min-width: 11rem")
                        end_input = ui.input(
                            "End",
                            value=datetime_local_input_value(
                                window.get("end")
                            ),
                        ).props("type=datetime-local step=any dense").classes(
                            "flex-1 config-input"
                        ).style("min-width: 11rem")
                        comment_input = ui.input(
                            "Reason",
                            value=str(window.get("comment") or ""),
                        ).props("dense").classes("flex-1 config-input").style(
                            "min-width: 9rem"
                        )
                    ui.label(source_text).classes("text-sm whitespace-nowrap")
                    with ui.row().classes("items-center no-wrap"):
                        remove_button = add_action_button(
                            "delete_outline",
                            f"Remove exclusion window {window_index + 1} "
                            f"for {variable}",
                        )

                        def persist_exclusion_change(
                            _event: Any,
                            variable_name: str = variable,
                            widgets: list[dict[str, Any]] = window_widgets,
                        ) -> None:
                            persist_exclusion_draft(variable_name, widgets)

                        controls = {
                            "start": start_input,
                            "end": end_input,
                            "comment": comment_input,
                            "enabled": enabled_checkbox,
                        }
                        window_widgets.append(controls)
                        start_input.on_value_change(persist_exclusion_change)
                        end_input.on_value_change(persist_exclusion_change)
                        comment_input.on_value_change(
                            persist_exclusion_change
                        )
                        enabled_checkbox.on_value_change(persist_exclusion_change)

                        def remove_exclusion_window(
                            _event: Any,
                            index: int = window_index,
                            variable_name: str = variable,
                            widgets: list[dict[str, Any]] = window_widgets,
                        ) -> None:
                            widgets.pop(index)
                            persist_exclusion_draft(variable_name, widgets)
                            self.render(var_select.value or [])

                        remove_button.on_click(remove_exclusion_window)
                        if window_index == len(initial_windows) - 1:
                            add_button = add_action_button(
                                "add", f"Add exclusion window for {variable}"
                            )
                            add_button.on_click(add_exclusion_window)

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
                                        variable, update_group_caption
                                    )
                                render_exclusion_rows(
                                    variable,
                                    initial_windows,
                                    applied_windows,
                                    source_text,
                                    update_group_caption,
                                )
