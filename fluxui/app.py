"""NiceGUI demo: L2 time-series viewer for fluxcore.

Run from the project root:

    python -m fluxui

or, after installing the package:

    fluxui

The UI talks to a FluxProvider only; it does not load fluxcore processing
functions or TERN pipeline code directly.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
from nicegui import ui

from .chart import (
    CHECK_LABELS as CHECK_LABELS,
)
from .chart import (
    FALLBACK_GOOD_CODES as FALLBACK_GOOD_CODES,
)
from .chart import (
    ChartOptions as ChartOptions,
)
from .chart import (
    build_chart_options,
    build_qc_summary,
    chart_data_bounds,
    provider_applied_qc_summary,
    variable_metadata,
    variable_options,
)
from .chart_interactions import (
    range_drag_javascript,
    range_line_position_javascript,
)
from .chart_interactions import (
    range_visibility_javascript as range_visibility_javascript,
)
from .config_editor import ConfigEditor
from .config_logic import (
    check_settings_differ as check_settings_differ,
)
from .config_logic import (
    datetime_local_input_value as datetime_local_input_value,
)
from .config_logic import (
    drag_edit_bounds,
    dragged_range_draft,
    graph_range_bounds,
    splitter_toggle_state,
)
from .config_logic import (
    effective_range_bounds as effective_range_bounds,
)
from .config_logic import (
    needs_range_chart_refresh as needs_range_chart_refresh,
)
from .config_logic import (
    range_draft_changes as range_draft_changes,
)
from .config_logic import (
    range_draft_has_bounds as range_draft_has_bounds,
)
from .config_logic import (
    selected_check_variables as selected_check_variables,
)
from .config_logic import (
    update_exclude_dates as update_exclude_dates,
)
from .config_logic import (
    update_range_enabled as update_range_enabled,
)
from .config_logic import (
    update_range_overrides as update_range_overrides,
)
from .config_pane import render_config_pane
from .controls import render_controls_pane
from .provider import AppliedQCSummaryProvider, FluxProvider
from .styles import VIEWER_STYLES
from .theme import (
    ESPRESSO,
    MAUVE_BARK,
    SILVER,
    TERRACOTTA_CLAY,
)
from .theme import (
    EUCALYPTUS as EUCALYPTUS,
)
from .theme import (
    RANGE_GREEN as RANGE_GREEN,
)
from .theme import (
    TAUPE as TAUPE,
)
from .ui_common import (
    add_action_button as add_action_button,
)
from .ui_common import (
    add_help_button as add_help_button,
)


def run(provider: FluxProvider, port: int = 8091, *, reload: bool = False) -> None:
    """Build the NiceGUI page and start the server."""

    @ui.page("/")
    def index() -> None:
        sites = provider.list_sites()
        if not sites:
            with ui.column().classes("p-6"):
                ui.label("No sites found").classes("text-xl text-red")
                ui.label(
                    "Set FLUXUI_CONFIG_ROOT to the site_configs clone "
                    "(the folder containing operational/*.yml)."
                ).classes("text-sm text-gray-500")
            return

        site = "Calperum" if "Calperum" in sites else sites[0]
        try:
            l2 = provider.open_dataset(site, "L2")
        except Exception as exc:  # noqa: BLE001 - show a readable page error
            with ui.column().classes("p-6"):
                ui.label(f"Could not load L2 data for {site}").classes(
                    "text-xl text-red"
                )
                ui.label(str(exc)).classes("text-sm text-gray-500")
            return

        try:
            l1 = provider.open_dataset(site, "L1")
        except Exception:  # noqa: BLE001 - L1 overlay is optional
            l1 = None

        meta = variable_metadata(l2)
        summary_supported = isinstance(provider, AppliedQCSummaryProvider)
        times = pd.to_datetime(l2["time"].values)
        min_date = times.min().date().isoformat()
        max_date = times.max().date().isoformat()
        default_start = (
            max(
                (times.max() - pd.Timedelta(days=365)).to_pydatetime(),
                times.min().to_pydatetime(),
            )
            .date()
            .isoformat()
        )
        default_var = "Fco2" if "Fco2" in meta else next(iter(variable_options(meta)))
        time_step = int(l2.attrs.get("time_step", 30))
        level = l2.attrs.get("processing_level", "L2")

        ui.add_head_html(
            VIEWER_STYLES
        )

        with ui.header().classes("items-center justify-between").style(
            f"height: 64px; display: flex; align-items: center; "
            "padding-top: 0; padding-bottom: 0; "
            f"background: {ESPRESSO}; color: #ffffff;"
        ):
            with ui.column().classes("gap-0"):
                ui.label(f"{site} {level} time series").classes("text-2xl font-bold")
                ui.label(
                    f"{level} · {l2.sizes['time']} records · "
                    f"{min_date} → {max_date} · {time_step}-minute timestep"
                ).classes("text-sm text-white opacity-70")
            with ui.row().classes("items-center gap-3"):
                range_job_status = ui.label().classes(
                    "text-sm text-white opacity-80"
                )
                apply_ranges_button = ui.button("Save & Run").classes(
                    "fluxui-primary-button"
                ).style(
                    f"background: {TERRACOTTA_CLAY} !important; "
                    "color: #ffffff !important;"
                )

        # reverse=True makes the value control workspace.after (Config), so
        # zero hides Config and expands the graph rather than the other way around.
        workspace = ui.splitter(
            horizontal=True, reverse=True, value=250, limits=(250, 600)
        ).props("unit=px").classes("w-full h-full").style(
            "height: 100%; min-height: 0;"
        )
        with workspace.before:
            main_workspace = ui.splitter(
                value=310, limits=(310, 700)
            ).props("unit=px").classes("w-full h-full")
            with main_workspace.before:
                controls = render_controls_pane(
                    variable_options(meta),
                    default_var,
                    default_start,
                    max_date,
                )
                controls_pane = controls.pane
                controls_close_button = controls.close_button
                var_select = controls.variable
                start_date = controls.start_date
                end_date = controls.end_date
                show_flagged = controls.show_flagged
                summary_records = controls.summary_records
                summary_status = controls.summary_status
                summary_table = controls.summary_table

            with main_workspace.after:
                with ui.column().classes(
                    "w-full h-full gap-0 min-w-0 bg-white relative"
                ):
                    plot_area = ui.column().classes(
                        "w-full flex-1 min-h-0 overflow-hidden"
                    )
                    ui.label("Time").classes(
                        "absolute z-10 text-xs text-gray-700"
                    ).style(
                        "right: 17px; bottom: 60px;"
                    )
                    controls_edge_tab = ui.button("Controls").props(
                        "dense flat unelevated no-caps"
                    ).classes("absolute z-10 rounded-r border-r-2").style(
                        "left: 0; top: 5px; height: 96px; width: 32px; "
                        f"background: {SILVER}; color: {MAUVE_BARK}; "
                        f"color: {MAUVE_BARK} !important; "
                        f"border-color: {MAUVE_BARK}; "
                        "writing-mode: vertical-rl; text-orientation: mixed;"
                    )
                    config_edge_tab = ui.button("Config").props(
                        "dense flat unelevated no-caps"
                    ).classes("absolute z-10 rounded-t border-t-2").style(
                        "left: 5px; bottom: 0; width: 96px; height: 32px; "
                        f"background: {SILVER}; color: {MAUVE_BARK}; "
                        f"color: {MAUVE_BARK} !important; "
                        f"border-color: {MAUVE_BARK};"
                    )

                    ui.icon("info_outline").classes(
                        "absolute z-10 top-2 left-3 cursor-help"
                    ).style(f"color: {TERRACOTTA_CLAY};").tooltip(
                        "Line series show L2 values (QC-flagged records are masked "
                        "to NaN). Red points, when enabled, show the pre-QC L1 "
                        "values that L2 rejected. Green dashed lines show the "
                        "range-check lower and upper bounds; drag them to adjust "
                        "the rule."
                    )

        with workspace.after:
            config_pane = render_config_pane()
            range_collapse_button = config_pane.collapse_button
            applied_status = config_pane.applied_status
            checks_editor = config_pane.checks_editor

        def toggle_left_pane() -> None:
            next_value, next_limits = splitter_toggle_state(
                main_workspace.value, 310, (310, 700)
            )
            controls_pane.style["min-width"] = (
                "310px" if next_value > 0 else "0"
            )
            main_workspace.props["limits"] = next_limits
            main_workspace.set_value(next_value)
            controls_edge_tab.set_visibility(next_value == 0)
            plot_area.classes(
                add="pl-8" if next_value == 0 else None,
                remove="pl-8" if next_value > 0 else None,
            )

        def toggle_bottom_pane() -> None:
            next_value, next_limits = splitter_toggle_state(
                workspace.value, 250, (250, 600)
            )
            collapsed = next_value == 250
            workspace.props["limits"] = next_limits
            workspace.set_value(next_value)
            config_edge_tab.set_visibility(not collapsed)
            plot_area.classes(
                add="pb-8" if next_value == 0 else None,
                remove="pb-8" if next_value > 0 else None,
            )

        controls_close_button.on_click(toggle_left_pane)
        controls_edge_tab.on_click(toggle_left_pane)
        config_edge_tab.on_click(toggle_bottom_pane)
        range_collapse_button.on_click(toggle_bottom_pane)
        controls_edge_tab.set_visibility(False)
        config_edge_tab.set_visibility(False)


        resolved_config = provider.resolved_l2_config(site)
        applied_ranges = provider.applied_range_checks(site)
        applied_exclusions = provider.applied_exclude_dates(site)
        applied_summary = provider_applied_qc_summary(provider, site)
        range_drafts: dict[str, dict[str, Any]] = {}
        exclusion_drafts: dict[str, list[dict[str, Any]]] = {}
        range_visibility: dict[str, bool] = {}
        chart_ref: dict[str, Any] = {}
        chart_has_range_graphics: dict[str, bool] = {}
        overrides = provider.load_l2_config(site)

        config_editor = ConfigEditor(
            provider, site, checks_editor, applied_status, l2, l1,
            resolved_config, applied_ranges, applied_exclusions, applied_summary,
            range_drafts, exclusion_drafts, range_visibility, overrides,
            chart_ref, chart_has_range_graphics, var_select, start_date, end_date,
            show_flagged,
        )

        def render_checks(selected: str | list[str] | None) -> None:
            config_editor.render(selected)

        def handle_l2_reloaded(
            new_l2: Any,
            new_l1: Any,
            new_meta: dict[str, dict[str, Any]],
            new_resolved_config: dict[str, dict[str, Any]],
            new_applied_ranges: dict[str, dict[str, Any]] | None,
            new_applied_exclusions: dict[str, list[dict[str, Any]]] | None,
            new_applied_summary: Any,
            new_overrides: dict[str, Any],
        ) -> None:
            nonlocal l1, l2, meta, resolved_config, overrides
            nonlocal applied_ranges, applied_exclusions, applied_summary
            l2 = new_l2
            l1 = new_l1
            meta = new_meta
            resolved_config = new_resolved_config
            applied_ranges = new_applied_ranges
            applied_exclusions = new_applied_exclusions
            applied_summary = new_applied_summary
            overrides = new_overrides

        def apply_ranges() -> None:
            config_editor.apply(range_job_status, handle_l2_reloaded)

        apply_ranges_button.on_click(apply_ranges)

        def refresh(*, rebuild_checks: bool = False) -> None:
            variable = var_select.value
            if rebuild_checks:
                render_checks([variable] if variable else [])
            start = start_date.value
            end = end_date.value
            if not variable:
                ui.notify("Select a variable", type="warning")
                return
            if not start or not end:
                ui.notify("Select both start and end dates", type="warning")
                return
            if start > end:
                ui.notify(
                    "Start date must be on or before the end date", type="warning"
                )
                return

            range_bounds = graph_range_bounds(
                variable,
                applied_ranges,
                range_drafts,
                resolved_config,
                overrides,
            )
            data_bounds = chart_data_bounds(
                l2,
                l1,
                [variable],
                start,
                end,
                bool(show_flagged.value),
                applied=applied_summary,
            )
            options = build_chart_options(
                l2,
                l1,
                meta,
                [variable],
                start,
                end,
                bool(show_flagged.value),
                applied=applied_summary,
                range_bounds=range_bounds,
                range_visible=range_visibility.get(variable, True),
            )
            plot_area.clear()
            with plot_area:
                chart = ui.echart(dict(options)).classes("w-full h-full").style(
                    "min-height: 0;"
                )
                chart_ref[variable] = chart
                chart_has_range_graphics[variable] = range_bounds is not None

                def handle_range_drag(event: Any) -> None:
                    payload = event.args
                    name = payload.get("name")
                    value = payload.get("value")
                    dragged_variable = payload.get("variable")
                    chart_id = payload.get("chart_id")
                    if (
                        dragged_variable != variable
                        or name not in {"lower", "upper"}
                        or chart_id != chart.id
                        or chart_ref.get(variable) is not chart
                    ):
                        return
                    try:
                        new_value = round(float(value), 2)
                    except (TypeError, ValueError):
                        return
                    graph_bounds = graph_range_bounds(
                        variable,
                        applied_ranges,
                        range_drafts,
                        resolved_config,
                        overrides,
                    )
                    edit_bounds = drag_edit_bounds(
                        variable,
                        graph_bounds,
                        resolved_config,
                        overrides,
                        range_drafts,
                    )
                    if graph_bounds is None or edit_bounds is None:
                        return
                    try:
                        draft_bounds = dragged_range_draft(
                            name, new_value, edit_bounds
                        )
                    except ValueError:
                        ui.notify(
                            "Range lower bound must be less than the upper bound",
                            type="warning",
                        )
                        ui.run_javascript(
                            range_line_position_javascript(
                                chart.id,
                                name,
                                graph_bounds[name],
                                graph_bounds,
                                data_bounds,
                                range_visibility.get(variable, True),
                            )
                        )
                        return
                    range_drafts[variable] = {
                        "use_default": False,
                        **draft_bounds,
                        "enabled": range_drafts.get(variable, {}).get(
                            "enabled", True
                        ),
                    }
                    render_checks([variable])
                    ui.run_javascript(
                        range_line_position_javascript(
                            chart.id,
                            name,
                            new_value,
                            draft_bounds,
                            data_bounds,
                            range_visibility.get(variable, True),
                        )
                    )

                chart.on(
                    "range_drag",
                    handle_range_drag,
                    args=["name", "value", "variable", "chart_id"],
                )

            if range_bounds is not None:
                ui.run_javascript(
                    range_drag_javascript(
                        chart.id,
                        range_bounds,
                        data_bounds,
                        range_visibility.get(variable, True),
                    )
                )
            else:
                ui.run_javascript(
                    "window.__fluxuiRangeObserver?.disconnect(); "
                    "window.__fluxuiRangeObserver = undefined;"
                )

            summary_available = (
                applied_summary is not None
                and l2.attrs.get("qc_summary_id") == applied_summary["dataset_id"]
            )
            if not summary_supported:
                summary_status.set_text(
                    "This provider does not report per-check QC details; "
                    "showing the total only."
                )
            elif not summary_available:
                summary_status.set_text(
                    "Applied-check details unavailable or invalid for this "
                    "dataset. Run L2 to record them."
                )
            elif f"{variable}_QCFlag" not in l2:
                summary_status.set_text("QC flags are unavailable for this variable.")
            else:
                summary_status.set_text("")
            record_counts, rows = build_qc_summary(
                l2, [variable], start, end, applied_summary
            )
            summary_records.set_text(
                f"Records in selected range: {record_counts[variable]}"
            )
            summary_table.rows = rows
            summary_table.update()

        def handle_config_saved(
            new_resolved_config: dict[str, dict[str, Any]],
            new_overrides: dict[str, Any],
        ) -> None:
            nonlocal resolved_config, overrides
            resolved_config = new_resolved_config
            overrides = new_overrides

        config_editor.bind_refresh(refresh, handle_config_saved)
        var_select.on_value_change(lambda _event: refresh(rebuild_checks=True))
        start_date.on_value_change(lambda _event: refresh())
        end_date.on_value_change(lambda _event: refresh())
        show_flagged.on_value_change(lambda _event: refresh())
        refresh(rebuild_checks=True)

    ui.run(port=port, reload=reload, show=False, title="L2 time series")
