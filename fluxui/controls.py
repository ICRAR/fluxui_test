"""Left-side controls pane for the viewer."""

from __future__ import annotations

from dataclasses import dataclass

from nicegui import ui
from nicegui.elements.button import Button
from nicegui.elements.checkbox import Checkbox
from nicegui.elements.column import Column
from nicegui.elements.input import Input
from nicegui.elements.label import Label
from nicegui.elements.select import Select
from nicegui.elements.table import Table


@dataclass
class ControlsPane:
    pane: Column
    close_button: Button
    variable: Select
    start_date: Input
    end_date: Input
    show_flagged: Checkbox
    show_pre_l2: Checkbox
    summary_records: Label
    summary_status: Label
    summary_table: Table


def render_controls_pane(
    options: dict[str, str],
    default_variable: str,
    default_start: str,
    default_end: str,
) -> ControlsPane:
    """Render variable, date, overlay, and QC-summary controls."""
    pane = ui.column().classes(
        "controls-pane w-full h-full gap-0 border-r-2"
    )
    with pane:
        with ui.row().classes(
            "pane-header w-full items-center justify-between p-3 border-b"
        ):
            ui.label("Controls").classes("text-lg font-semibold")
            close_button = (
                ui.button(icon="chevron_left")
                .props("flat dense round")
                .classes("pane-header-button")
                .tooltip("Close controls")
            )

        with ui.column().classes(
            "controls-content w-full flex-1 gap-3 overflow-y-auto "
            "py-3 pl-3 pr-4"
        ):
            variable = ui.select(
                options=options,
                value=default_variable,
                label="Variable",
            ).classes("w-full")
            ui.label("Date range").classes("text-sm text-gray-500")
            with ui.row().classes("w-full no-wrap gap-2"):
                with ui.input(label="Start", value=default_start) as start_date:
                    with start_date.add_slot("append"):
                        ui.icon("event").classes(
                            "date-picker-icon cursor-pointer"
                        ).on("click", lambda: start_menu.open())
                    with ui.menu() as start_menu:
                        ui.date().bind_value(start_date)
                with ui.input(label="End", value=default_end) as end_date:
                    with end_date.add_slot("append"):
                        ui.icon("event").classes(
                            "date-picker-icon cursor-pointer"
                        ).on("click", lambda: end_menu.open())
                    with ui.menu() as end_menu:
                        ui.date().bind_value(end_date)

            show_flagged = ui.checkbox(
                "Show QC-flagged values from L1", value=False
            ).classes("text-sm")
            show_pre_l2 = ui.checkbox(
                "Show pre-L2 data (usable L1)", value=False
            ).classes("text-sm")

            ui.separator()
            ui.label("QC summary for the selected range").classes(
                "text-sm font-semibold"
            )
            summary_records = ui.label().classes("text-xs text-gray-600")
            ui.label(
                "Counts show the final recorded QC cause; "
                "date exclusions are grouped."
            ).classes("text-xs text-gray-600")
            summary_status = ui.label().classes("text-xs text-gray-600")
            summary_table = (
                ui.table(
                    columns=[
                        {"name": "check", "label": "Check", "field": "check"},
                        {
                            "name": "flagged",
                            "label": "Flagged",
                            "field": "flagged",
                        },
                        {
                            "name": "flagged_pct",
                            "label": "%",
                            "field": "flagged_pct",
                        },
                    ],
                    rows=[],
                    row_key="id",
                )
                .props('table-header-class="bg-grey-2 text-grey-8" dense flat')
                .classes("w-full text-xs qc-summary-table")
            )

    return ControlsPane(
        pane=pane,
        close_button=close_button,
        variable=variable,
        start_date=start_date,
        end_date=end_date,
        show_flagged=show_flagged,
        show_pre_l2=show_pre_l2,
        summary_records=summary_records,
        summary_status=summary_status,
        summary_table=summary_table,
    )
