"""Bottom configuration pane for L2 check editing."""

from __future__ import annotations

from dataclasses import dataclass

from nicegui import ui
from nicegui.elements.button import Button
from nicegui.elements.column import Column
from nicegui.elements.label import Label


@dataclass
class ConfigPane:
    pane: Column
    collapse_button: Button
    applied_status: Label
    checks_editor: Column


def render_config_pane() -> ConfigPane:
    """Render the bottom pane shell; its editor content is managed separately."""
    pane = ui.column().classes(
        "config-pane w-full h-full gap-0 border-t-2"
    )
    with pane:
        with ui.row().classes(
            "pane-header w-full items-center justify-between gap-2 p-2"
        ):
            ui.label("Config").classes("text-lg font-semibold")
            collapse_button = (
                ui.button(icon="expand_more")
                .props("flat dense round")
                .classes("pane-header-button")
                .tooltip("Collapse config pane")
            )
        applied_status = ui.label().classes("text-sm text-gray-500 px-2")
        checks_editor = ui.column().classes(
            "config-editor w-full flex-1 min-h-0 overflow-x-auto "
            "overflow-y-hidden "
            "gap-0 isolate"
        )

    return ConfigPane(
        pane=pane,
        collapse_button=collapse_button,
        applied_status=applied_status,
        checks_editor=checks_editor,
    )
