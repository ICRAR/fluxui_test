"""Range-check row rendering for the Config pane."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from nicegui import ui
from nicegui.elements.button import Button
from nicegui.elements.label import Label
from nicegui.elements.number import Number

from .chart import chart_data_bounds
from .config_logic import (
    drag_edit_bounds,
    effective_range_bounds,
    graph_range_bounds,
    needs_range_chart_refresh,
    range_draft_has_bounds,
)
from .ui_common import add_action_button, add_help_button
from .ui_types import RangeRowState
from .viewer_state import RangeDraft

if TYPE_CHECKING:
    from .config_editor import ConfigEditor


def render_range_row(
    editor: ConfigEditor,
    variable: str,
    update_group_caption: Callable[[], None],
) -> None:
    viewer_state = editor.state
    resolved_config = viewer_state.resolved_config
    applied_ranges = viewer_state.applied_ranges
    applied_summary = viewer_state.applied_summary
    range_drafts = viewer_state.range_drafts
    range_visibility = viewer_state.range_visibility
    overrides = viewer_state.overrides
    chart_ref = viewer_state.chart_ref
    chart_has_range_graphics = viewer_state.chart_has_range_graphics
    l2 = viewer_state.l2
    l1 = viewer_state.l1
    start_date = editor.start_control
    end_date = editor.end_control
    show_flagged = editor.show_flagged_control
    show_pre_l2 = editor.show_pre_l2_control
    refresh = editor.refresh_callback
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

    state = RangeRowState(use_default=use_default)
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
    with ui.card().classes("config-grid-row w-full px-2 py-1"):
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
            row_state: RangeRowState = state,
        ) -> None:
            other = "upper" if bound == "lower" else "lower"
            edited_control = lower_input if bound == "lower" else upper_input
            other_control = upper_input if bound == "lower" else lower_input
            edited_value = edited_control.value
            other_value = other_control.value
            if edited_value is not None:
                edited_value = round(float(edited_value), 2)
                if edited_control.value != edited_value:
                    edited_control.set_value(edited_value)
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
            range_drafts[variable_name] = RangeDraft(
                use_default=bool(row_state["use_default"]),
                lower=lower,
                upper=upper,
                edited_bound=bound,
                enabled=bool(enabled_checkbox.value),
            )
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
            chart.update_range(
                bounds,
                chart_data_bounds(
                    l2,
                    l1,
                    [variable_name],
                    start,
                    end,
                    bool(show_flagged.value),
                    applied=applied_summary,
                    show_pre_l2=bool(show_pre_l2.value),
                ),
                range_visibility.get(variable_name, True),
            )

        def persist_draft(
            variable_name: str = variable,
            row_state: RangeRowState = state,
        ) -> None:
            lower = lower_input.value
            upper = upper_input.value
            range_drafts[variable_name] = RangeDraft(
                use_default=bool(row_state["use_default"]),
                lower=lower,
                upper=upper,
                enabled=bool(enabled_checkbox.value),
            )
            update_group_caption()
            refresh()

        def persist_input_change(
            _event: object,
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
                _event: object,
                variable_name: str = variable,
                button: Button = visibility_button,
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
                        show_pre_l2=bool(show_pre_l2.value),
                    )
                    bounds = graph_range_bounds(
                        variable_name,
                        applied_ranges,
                        range_drafts,
                        resolved_config,
                        overrides,
                    )
                    if bounds is not None:
                        chart.update_range(bounds, data_bounds, visible)

            visibility_button.on_click(toggle_range_visibility)

            if state["use_default"]:
                override_button = add_action_button(
                    "edit", "Override for site"
                )

                def enable_override(
                    _event: object,
                    row_state: RangeRowState = state,
                    lower: Number = lower_input,
                    upper: Number = upper_input,
                    button: Button = override_button,
                    label: Label = source_label,
                    variable_name: str = variable,
                ) -> None:
                    row_state["use_default"] = False
                    lower.enable()
                    upper.enable()
                    button.disable()
                    label.set_text("Site override (draft)")
                    range_drafts[variable_name] = RangeDraft(
                        use_default=False,
                        lower=float(lower.value) if lower.value is not None else None,
                        upper=float(upper.value) if upper.value is not None else None,
                        enabled=bool(enabled_checkbox.value),
                    )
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
                    _event: object,
                    row_state: RangeRowState = state,
                    lower: Number = lower_input,
                    upper: Number = upper_input,
                    label: Label = source_label,
                    inherited: dict[str, float] | None = default,
                    save_draft: Callable[[], None] = persist_draft,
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
