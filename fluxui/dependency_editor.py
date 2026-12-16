"""Dependency-check row rendering for the Config pane."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from nicegui import ui

from .config_logic import effective_dependency_checks
from .ui_common import add_action_button, add_help_button
from .viewer_state import DependencyDraft

if TYPE_CHECKING:
    from .config_editor import ConfigEditor


def _inherited_source_label(info: dict[str, Any]) -> str:
    source = info.get("default_source")
    if source == "default":
        return "Fluxcore default"
    if source == "derived":
        return "Derived dependency"
    return "No dependency check"


def render_dependency_row(
    editor: ConfigEditor,
    variable: str,
    update_group_caption: Callable[[], None],
) -> None:
    state = editor.state
    fields = state.resolved_config.get(variable, {}).get("fields", {})
    info = fields.get("dependency_check", {})
    defaults = list(info.get("default_value") or [])
    site_value = (state.overrides.get(variable) or {}).get("dependency_check")
    draft = state.dependency_drafts.get(variable)

    dependencies = effective_dependency_checks(
        variable,
        state.resolved_config,
        state.overrides,
        state.dependency_drafts,
    )
    selection_state = {"value": dependencies}
    ignore_next: list[str] | None = None
    if draft is not None:
        source_text = (
            f"{_inherited_source_label(info)} (draft)"
            if draft["use_default"]
            else "Site override (draft)"
        )
        has_site_override = not draft["use_default"]
    elif site_value is not None:
        source_text = "Site override"
        has_site_override = True
    else:
        source_text = _inherited_source_label(info)
        has_site_override = False

    options = {
        name: (
            f"{name} — {metadata['long_name']} ({metadata['units']})"
            if metadata["units"]
            else f"{name} — {metadata['long_name']}"
        )
        for name, metadata in sorted(state.meta.items())
        if name != variable
    }

    with ui.card().classes("config-grid-row w-full px-2 py-1"):
        ui.element("div")
        with ui.row().classes("items-center no-wrap gap-1"):
            ui.label("Dependency check").classes("text-sm whitespace-nowrap")
            add_help_button(
                "Dependency check",
                "Flags this variable wherever any selected dependency is "
                "flagged. If a dependency has no checks, missing values are "
                "treated as bad. Fluxcore resolves dependency chains in order.",
            )
        dependency_select = ui.select(
            options=options,
            value=dependencies,
            label="Depends on",
            multiple=True,
        ).props("use-chips dense").classes("w-full config-input")
        source_label = ui.label(source_text).classes(
            "text-sm whitespace-nowrap"
        )
        reset_label = (
            "Restore inherited dependencies"
            if defaults
            else "Remove site dependency override"
        )
        reset_button = add_action_button("restore", reset_label)
        if not has_site_override:
            reset_button.disable()

        def persist_dependencies(event: Any) -> None:
            nonlocal ignore_next
            selected = event.value
            if not isinstance(selected, list):
                selected = []
            selected = list(dict.fromkeys(str(value) for value in selected))
            if ignore_next is not None:
                ignored_value = ignore_next
                ignore_next = None
                if selected == ignored_value:
                    selection_state["value"] = selected
                    return
            if (
                not selected
                or variable in selected
                or any(value not in options for value in selected)
            ):
                ui.notify(
                    "Select one or more available dependencies other than "
                    "the variable itself.",
                    type="warning",
                )
                dependency_select.set_value(selection_state["value"])
                return

            selection_state["value"] = selected
            state.dependency_drafts[variable] = DependencyDraft(
                use_default=False,
                dependencies=selected,
            )
            source_label.set_text("Site override (draft)")
            reset_button.enable()
            update_group_caption()

        def restore_inherited_dependencies() -> None:
            nonlocal ignore_next
            selection_state["value"] = defaults
            ignore_next = defaults
            state.dependency_drafts[variable] = DependencyDraft(
                use_default=True,
                dependencies=defaults,
            )
            dependency_select.set_value(defaults)
            source_label.set_text(
                f"{_inherited_source_label(info)} (draft)"
            )
            reset_button.disable()
            update_group_caption()

        dependency_select.on_value_change(persist_dependencies)
        reset_button.on_click(
            lambda _event: restore_inherited_dependencies()
        )
