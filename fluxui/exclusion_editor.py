"""Date-window row rendering for the Config pane."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from nicegui import ui

from .config_logic import DateWindowLabels, datetime_local_input_value
from .ui_common import add_action_button, add_help_button
from .ui_types import DateWindowRowControls
from .viewer_state import DateWindowDraft

if TYPE_CHECKING:
    from .config_editor import ConfigEditor


_EXCLUSION_WINDOW_LABELS: DateWindowLabels = {
    "title": "Date exclusions",
    "empty_text": "No exclusion windows",
    "help_tooltip": "Date exclusion behavior and applied windows",
    "help_description": (
        "Bounds are inclusive local times without timezone offsets. "
        "A blank bound is unbounded; if both are blank, all dates "
        "are excluded."
    ),
    "missing_applied_help": (
        "Applied exclusion details were not recorded for this dataset."
    ),
    "empty_applied_help": "No date exclusions were applied to the loaded dataset.",
    "draft_source_text": "Site override (draft)",
    "site_source_text": "Site override",
    "no_source_text": "No site override",
    "enable_aria": "Enable exclusion window {index} for {variable}",
    "enable_tooltip": "Enable or disable this exclusion window on the next L2 run.",
    "add_aria": "Add exclusion window for {variable}",
    "remove_aria": "Remove exclusion window {index} for {variable}",
}

_ABSOLUTE_WINDOW_LABELS: DateWindowLabels = {
    "title": "Absolute correction",
    "empty_text": "No absolute corrections",
    "help_tooltip": "Absolute-correction behavior and applied windows",
    "help_description": (
        "Replaces values by their absolute value within each window. "
        "Bounds are inclusive local times without timezone offsets. "
        "A blank bound is unbounded; if both are blank, every record "
        "is corrected. Corrections run before linear and wind-direction "
        "corrections and before all checks."
    ),
    "missing_applied_help": (
        "Applied correction details were not recorded for this dataset."
    ),
    "empty_applied_help": "No absolute correction was applied to the loaded dataset.",
    "draft_source_text": "Site config (draft)",
    "site_source_text": "Site config",
    "no_source_text": "No site config",
    "enable_aria": "Enable absolute correction window {index} for {variable}",
    "enable_tooltip": "Enable or disable this absolute correction on the next L2 run.",
    "add_aria": "Add absolute correction for {variable}",
    "remove_aria": "Remove absolute correction window {index} for {variable}",
}


def applied_window_help(
    windows: list[dict[str, Any]],
    applied_metadata: dict[str, Any] | None,
    labels: DateWindowLabels,
) -> str:
    description = labels["help_description"]
    if applied_metadata is None:
        return description + "\n\n" + labels["missing_applied_help"]
    if not windows:
        return description + "\n\n" + labels["empty_applied_help"]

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


def render_date_window_rows(
    editor: ConfigEditor,
    variable: str,
    drafts: dict[str, list[DateWindowDraft]],
    initial_windows: Sequence[Mapping[str, Any]],
    applied_windows: list[dict[str, Any]],
    applied_metadata: dict[str, Any] | None,
    source_text: str,
    update_group_caption: Callable[[], None],
    labels: DateWindowLabels,
) -> None:
    var_select = editor.variable_control
    window_widgets: list[DateWindowRowControls] = []
    date_help = applied_window_help(applied_windows, applied_metadata, labels)
    add_label = labels["add_aria"].format(variable=variable)

    def persist_window_draft(
        variable_name: str,
        controls: list[DateWindowRowControls],
    ) -> None:
        drafts[variable_name] = [
            DateWindowDraft(
                start=item.start.value,
                end=item.end.value,
                comment=str(item.comment.value or ""),
                enabled=bool(item.enabled.value),
            )
            for item in controls
        ]
        update_group_caption()

    def add_window(
        _event: Any,
        variable_name: str = variable,
        widgets: list[DateWindowRowControls] = window_widgets,
    ) -> None:
        persist_window_draft(variable_name, widgets)
        drafts[variable_name].append(
            DateWindowDraft(
                start="",
                end="",
                comment="",
                enabled=True,
            )
        )
        editor.render(var_select.value or [])

    if not initial_windows:
        with ui.card().classes("config-grid-row w-full px-2 py-1"):
            ui.label("")
            with ui.row().classes("items-center no-wrap gap-1"):
                ui.label(labels["title"]).classes(
                    "text-sm whitespace-nowrap"
                )
                add_help_button(
                    labels["title"],
                    date_help,
                    tooltip_text=labels["help_tooltip"],
                )
            ui.label(labels["empty_text"]).classes(
                "text-sm text-gray-500"
            )
            ui.label(source_text).classes("text-sm whitespace-nowrap")
            add_button = add_action_button("add", add_label)
            add_button.on_click(add_window)
        return

    for window_index, window in enumerate(initial_windows):
        with ui.card().classes("config-grid-row w-full px-2 py-1"):
            enabled_checkbox = ui.checkbox(
                value=window.get("enabled", True)
            ).props(
                'aria-label="'
                + labels["enable_aria"].format(
                    index=window_index + 1, variable=variable
                )
                + '"'
            )
            enabled_checkbox.tooltip(labels["enable_tooltip"])
            with ui.row().classes("items-center no-wrap gap-1"):
                ui.label(labels["title"]).classes(
                    "text-sm whitespace-nowrap"
                )
                add_help_button(
                    labels["title"],
                    date_help,
                    tooltip_text=labels["help_tooltip"],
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
                    "config-datetime-input flex-1 config-input"
                )
                end_input = ui.input(
                    "End",
                    value=datetime_local_input_value(
                        window.get("end")
                    ),
                ).props("type=datetime-local step=any dense").classes(
                    "config-datetime-input flex-1 config-input"
                )
                comment_input = ui.input(
                    "Comment",
                    value=str(window.get("comment") or ""),
                ).props("dense").classes(
                    "config-comment-input flex-1 config-input"
                )
            ui.label(source_text).classes("text-sm whitespace-nowrap")
            with ui.row().classes("items-center no-wrap"):
                remove_button = add_action_button(
                    "delete_outline",
                    labels["remove_aria"].format(
                        index=window_index + 1, variable=variable
                    ),
                )

                def persist_window_change(
                    _event: object,
                    variable_name: str = variable,
                    widgets: list[DateWindowRowControls] = window_widgets,
                ) -> None:
                    persist_window_draft(variable_name, widgets)

                controls = DateWindowRowControls(
                    start_input,
                    end_input,
                    comment_input,
                    enabled_checkbox,
                )
                window_widgets.append(controls)
                start_input.on_value_change(persist_window_change)
                end_input.on_value_change(persist_window_change)
                comment_input.on_value_change(
                    persist_window_change
                )
                enabled_checkbox.on_value_change(persist_window_change)

                def remove_window(
                    _event: object,
                    index: int = window_index,
                    variable_name: str = variable,
                    widgets: list[DateWindowRowControls] = window_widgets,
                ) -> None:
                    widgets.pop(index)
                    persist_window_draft(variable_name, widgets)
                    editor.render(var_select.value or [])

                remove_button.on_click(remove_window)
                if window_index == len(initial_windows) - 1:
                    add_button = add_action_button("add", add_label)
                    add_button.on_click(add_window)
