"""Small shared NiceGUI widgets used by viewer panes."""

from __future__ import annotations

from nicegui import ui
from nicegui.elements.button import Button

from .theme import TERRACOTTA_CLAY


def add_help_button(
    title: str,
    description: str,
    tooltip_text: str | None = None,
) -> None:
    """Render a focusable help icon with a tooltip and touch-friendly dialog."""
    with ui.dialog() as dialog, ui.card():
        ui.label(title).classes("font-semibold")
        ui.label(description).classes("whitespace-pre-line")
        ui.button("Close", on_click=dialog.close)

    button = ui.button(icon="info_outline").props("flat round dense").style(
        f"color: {TERRACOTTA_CLAY} !important;"
    )
    button.props(f'aria-label="{title} help"')
    button.tooltip(tooltip_text or description)
    button.on_click(dialog.open)


def add_action_button(icon: str, label: str) -> Button:
    """Render a compact, accessible icon button for a check-row action."""
    button = (
        ui.button(icon=icon)
        .props("flat round dense")
        .style(
            f"justify-self: start; color: {TERRACOTTA_CLAY} !important;"
        )
    )
    button.props(f'aria-label="{label}"')
    button.tooltip(label)
    return button
