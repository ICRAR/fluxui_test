"""Date-exclusion row rendering for the Config pane."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from nicegui import ui

from .config_logic import datetime_local_input_value
from .ui_common import add_action_button, add_help_button
from .ui_types import ExclusionRowControls
from .viewer_state import ExclusionDraft

if TYPE_CHECKING:
    from .config_editor import ConfigEditor


def applied_exclusion_help(
    editor: ConfigEditor, windows: list[dict[str, Any]]
) -> str:
    applied_exclusions = editor.state.applied_exclusions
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
    editor: ConfigEditor,
    variable: str,
    initial_windows: Sequence[Mapping[str, Any]],
    applied_windows: list[dict[str, Any]],
    source_text: str,
    update_group_caption: Callable[[], None],
    grid_style: str,
) -> None:
    exclusion_drafts = editor.state.exclusion_drafts
    var_select = editor.variable_control
    window_widgets: list[ExclusionRowControls] = []
    date_help = applied_exclusion_help(editor, applied_windows)

    def persist_exclusion_draft(
        variable_name: str,
        controls: list[ExclusionRowControls],
    ) -> None:
        exclusion_drafts[variable_name] = [
            ExclusionDraft(
                start=item.start.value,
                end=item.end.value,
                comment=str(item.comment.value or ""),
                enabled=bool(item.enabled.value),
            )
            for item in controls
        ]
        update_group_caption()

    def add_exclusion_window(
        _event: Any,
        variable_name: str = variable,
        widgets: list[ExclusionRowControls] = window_widgets,
    ) -> None:
        persist_exclusion_draft(variable_name, widgets)
        exclusion_drafts[variable_name].append(
            ExclusionDraft(
                start="",
                end="",
                comment="",
                enabled=True,
            )
        )
        editor.render(var_select.value or [])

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
                    _event: object,
                    variable_name: str = variable,
                    widgets: list[ExclusionRowControls] = window_widgets,
                ) -> None:
                    persist_exclusion_draft(variable_name, widgets)

                controls = ExclusionRowControls(
                    start_input,
                    end_input,
                    comment_input,
                    enabled_checkbox,
                )
                window_widgets.append(controls)
                start_input.on_value_change(persist_exclusion_change)
                end_input.on_value_change(persist_exclusion_change)
                comment_input.on_value_change(
                    persist_exclusion_change
                )
                enabled_checkbox.on_value_change(persist_exclusion_change)

                def remove_exclusion_window(
                    _event: object,
                    index: int = window_index,
                    variable_name: str = variable,
                    widgets: list[ExclusionRowControls] = window_widgets,
                ) -> None:
                    widgets.pop(index)
                    persist_exclusion_draft(variable_name, widgets)
                    editor.render(var_select.value or [])

                remove_button.on_click(remove_exclusion_window)
                if window_index == len(initial_windows) - 1:
                    add_button = add_action_button(
                        "add", f"Add exclusion window for {variable}"
                    )
                    add_button.on_click(add_exclusion_window)
