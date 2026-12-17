"""Tests for the viewer's chart options and QC summary."""

import json
import subprocess
import unittest
from pathlib import Path
from typing import cast

import numpy as np
import pandas as pd
import xarray as xr
from nicegui import ui

import fluxui.app as app_module
from fluxui.chart import (
    ChartOptions,
    build_chart_options,
    chart_data_bounds,
    variable_metadata,
)
from fluxui.config_logic import (
    drag_edit_bounds,
    dragged_range_draft,
    effective_range_bounds,
    graph_range_bounds,
    needs_range_chart_refresh,
    range_draft_has_bounds,
    splitter_toggle_state,
)
from fluxui.fake_provider import FakeProvider
from fluxui.provider import AppliedQCSummary, FluxProvider
from fluxui.qc_summary import build_qc_summary, provider_applied_qc_summary
from fluxui.range_chart import RangeChart
from fluxui.styles import VIEWER_CSS, VIEWER_CSS_PATH
from fluxui.theme import PRE_L2_BLUE, QC_FLAG_RED, RANGE_GREEN, TERRACOTTA_CLAY
from fluxui.viewer_state import ViewerState


class TestViewerStyles(unittest.TestCase):
    def test_static_styles_are_loaded_from_the_packaged_stylesheet(self) -> None:
        self.assertTrue(VIEWER_CSS_PATH.is_file())
        self.assertIn(
            f"--fluxui-terracotta: {TERRACOTTA_CLAY}", VIEWER_CSS
        )
        self.assertIn(f"--fluxui-pre-l2-blue: {PRE_L2_BLUE}", VIEWER_CSS)
        self.assertIn(f"--fluxui-qc-flag-red: {QC_FLAG_RED}", VIEWER_CSS)
        self.assertNotIn(TERRACOTTA_CLAY, VIEWER_CSS_PATH.read_text())

        app_source = Path(app_module.__file__).read_text()
        self.assertIn("ui.add_css(VIEWER_CSS)", app_source)
        self.assertNotIn("<style", app_source)


class TestSplitterToggleState(unittest.TestCase):
    def test_viewer_state_is_shared_between_owners(self) -> None:
        state = ViewerState(
            l2=xr.Dataset(),
            l1=None,
            meta={},
            resolved_config={},
            applied_ranges={},
            applied_exclusions={},
            applied_summary=None,
            overrides={},
        )
        first_reference = state.range_drafts
        second_reference = state.range_drafts

        first_reference["Fco2"] = {
            "use_default": False,
            "lower": -5,
            "upper": 5,
        }

        self.assertIs(first_reference, second_reference)
        self.assertEqual(second_reference["Fco2"].get("upper"), 5)

    def test_app_keeps_compatibility_exports(self) -> None:
        for name in (
            "ChartOptions",
            "CHECK_LABELS",
            "FALLBACK_GOOD_CODES",
            "RANGE_GREEN",
            "EUCALYPTUS",
            "TAUPE",
            "build_chart_options",
            "effective_range_bounds",
            "check_settings_differ",
            "range_draft_changes",
            "update_range_overrides",
            "update_range_enabled",
            "update_exclude_dates",
            "add_action_button",
            "add_help_button",
        ):
            with self.subTest(name=name):
                self.assertTrue(hasattr(app_module, name))

    def test_open_reverse_pane_collapses_to_zero(self) -> None:
        self.assertEqual(splitter_toggle_state(250, 250, (250, 600)), (0, [0, 600]))

    def test_collapsed_reverse_pane_restores_minimum_size(self) -> None:
        self.assertEqual(splitter_toggle_state(0, 250, (250, 600)), (250, [250, 600]))


class TestChartAxisLimits(unittest.TestCase):
    def setUp(self) -> None:
        time = pd.date_range("2025-01-01", periods=7, freq="30min")
        # Codes 0 and 10 are usable; code 2 marks rejected L2 records.
        self.l2 = xr.Dataset(
            {
                "Fco2": ("time", [1.0, 2.0, np.nan, np.nan, np.nan, np.nan, np.nan]),
                "Fco2_QCFlag": ("time", [0, 10, 2, 2, 2, 2, 2]),
            },
            coords={"time": time},
        )
        # Large usable L1 values must not affect the rejected-value overlay.
        self.l1 = xr.Dataset(
            {
                "Fco2": (
                    "time",
                    [1000.0, -1000.0, 100.0, -50.0, np.nan, np.inf, -np.inf],
                )
            },
            coords={"time": time},
        )

    def chart(self, show_flagged: bool, l1: xr.Dataset | None) -> ChartOptions:
        return build_chart_options(
            self.l2,
            l1,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            show_flagged,
        )

    def assert_axis_limits(
        self, options: ChartOptions, expected_min: float, expected_max: float
    ) -> None:
        axis = options["yAxis"]
        if "min" not in axis or "max" not in axis:
            self.fail("Expected both y-axis limits")
        self.assertAlmostEqual(axis["min"], expected_min)
        self.assertAlmostEqual(axis["max"], expected_max)

    def test_limits_without_overlay_use_only_l2(self) -> None:
        # Hidden L1 values must not affect the axis.
        options = self.chart(False, self.l1)
        axis = options["yAxis"]
        axis_min = axis.get("min")
        axis_max = axis.get("max")
        self.assertIsNotNone(axis_min)
        self.assertIsNotNone(axis_max)
        assert axis_min is not None
        assert axis_max is not None
        self.assertAlmostEqual(axis_min, 0.95)
        self.assertAlmostEqual(axis_max, 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_options_are_accepted_by_nicegui(self) -> None:
        options = self.chart(True, self.l1)
        chart = ui.echart(dict(options))
        self.assertEqual(chart.options, options)

    def test_axis_formatter_preserves_fractional_ticks(self) -> None:
        inputs = [1.1, 1.2, 2.0, 0.30000000000000004, -0.126]
        module_path = (
            Path(__file__)
            .parents[1]
            .joinpath("fluxui", "range_math.js")
            .resolve()
        )
        script = (
            f"const module = await import({json.dumps(module_path.as_uri())}); "
            f"console.log(JSON.stringify({json.dumps(inputs)}"
            ".map(module.formatAxisValue)));"
        )
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            text=True,
            capture_output=True,
            check=True,
        )

        self.assertEqual(
            json.loads(result.stdout),
            ["1.1", "1.2", "2", "0.3", "-0.13"],
        )

    def test_zoom_keeps_masked_points_connected_only_to_real_neighbors(self) -> None:
        options = self.chart(False, self.l1)
        self.assertTrue(
            all(item["filterMode"] == "none" for item in options["dataZoom"])
        )

    def test_no_finite_values_have_no_axis_limits(self) -> None:
        self.l2["Fco2"][:] = np.nan
        options = self.chart(False, None)
        self.assertNotIn("min", options["yAxis"])
        self.assertNotIn("max", options["yAxis"])
        self.assertEqual(
            options["series"][0]["data"][0], ["2025-01-01T00:00:00", None]
        )

    def test_limits_include_only_finite_flagged_overlay_values(self) -> None:
        # Only finite, rejected L1 values expand the axis and appear as points.
        options = self.chart(True, self.l1)
        # The visible range [-50, 100] receives 5% padding on each side.
        self.assert_axis_limits(options, -57.5, 107.5)
        self.assertEqual(
            options["series"][1]["data"],
            [["2025-01-01T01:00:00", 100.0], ["2025-01-01T01:30:00", -50.0]],
        )

    def test_pre_l2_overlay_is_opt_in_and_expands_axis_limits(self) -> None:
        options = self.chart(False, self.l1)
        self.assertEqual(len(options["series"]), 1)

        options = build_chart_options(
            self.l2,
            self.l1,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            False,
            show_pre_l2=True,
        )

        self.assertEqual(len(options["series"]), 2)
        self.assertEqual(options["series"][0]["name"], "Fco2 (pre-L2)")
        pre_series = options["series"][0]
        assert pre_series["type"] == "line"
        self.assertEqual(pre_series["lineStyle"]["color"], PRE_L2_BLUE)
        self.assertEqual(
            options["series"][0]["data"][:2],
            [
                ["2025-01-01T00:00:00", 1000.0],
                ["2025-01-01T00:30:00", -1000.0],
            ],
        )
        self.assertEqual(
            options["series"][0]["data"][4:],
            [
                ["2025-01-01T02:00:00", None],
                ["2025-01-01T02:30:00", None],
                ["2025-01-01T03:00:00", None],
            ],
        )
        self.assert_axis_limits(options, -1100.0, 1100.0)
        self.assertEqual(
            chart_data_bounds(
                self.l2,
                self.l1,
                ["Fco2"],
                "2025-01-01",
                "2025-01-01",
                False,
                show_pre_l2=True,
            ),
            (-1000.0, 1000.0),
        )

    def test_pre_l2_overlay_does_not_require_flagged_overlay(self) -> None:
        options = build_chart_options(
            self.l2,
            self.l1,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            True,
            show_pre_l2=True,
        )

        self.assertEqual(
            [series["name"] for series in options["series"]],
            ["Fco2 (pre-L2)", "Fco2 ()", "Fco2 (QC-flagged)"],
        )
        flagged_series = options["series"][-1]
        assert flagged_series["type"] == "scatter"
        self.assertEqual(flagged_series["itemStyle"]["color"], QC_FLAG_RED)

    def test_pre_l2_overlay_reveals_date_exclusion_but_hides_qc_outlier(
        self,
    ) -> None:
        self.l2["Fco2_QCFlag"].values[:] = [0, 10, 16, 2, 2, 2, 2]
        self.l2["Fco2_QCFlag"].attrs.update(
            {
                "flag_values": [0, 2, 10, 16],
                "flag_meanings": "good range_check corrected exclude_dates",
            }
        )
        options = build_chart_options(
            self.l2,
            self.l1,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            False,
            show_pre_l2=True,
        )

        self.assertEqual(
            options["series"][0]["data"][:4],
            [
                ["2025-01-01T00:00:00", 1000.0],
                ["2025-01-01T00:30:00", -1000.0],
                ["2025-01-01T01:00:00", 100.0],
                ["2025-01-01T01:30:00", None],
            ],
        )
        self.assertEqual(
            chart_data_bounds(
                self.l2,
                self.l1,
                ["Fco2"],
                "2025-01-01",
                "2025-01-01",
                False,
                show_pre_l2=True,
            ),
            (-1000.0, 1000.0),
        )

    def test_overlay_bounds_use_declared_usable_codes(self) -> None:
        """Declared corrected codes must decide overlay bounds, not code 10."""
        l2 = self.l2.copy(deep=True)
        l2["Fco2_QCFlag"].values[:] = [0, 11, 2, 2, 2, 2, 2]
        l2["Fco2_QCFlag"].attrs.update(
            {"flag_values": [0, 2, 11], "flag_meanings": "good range_check corrected"}
        )
        # Code 11 is corrected, so the -1000 L1 value is not rejected.
        self.assertEqual(
            chart_data_bounds(
                l2,
                self.l1,
                ["Fco2"],
                "2025-01-01",
                "2025-01-01",
                True,
            ),
            (-50.0, 100.0),
        )

    def test_flag_attrs_define_flagged_overlay(self) -> None:
        """Declared QC codes, not hard-coded ones, decide overlay points."""
        l2 = self.l2.copy(deep=True)
        l2["Fco2_QCFlag"].values[:] = [0, 11, 2, 2, 2, 2, 2]
        l2["Fco2_QCFlag"].attrs.update(
            {"flag_values": [0, 2, 11], "flag_meanings": "good range_check corrected"}
        )
        options = build_chart_options(
            l2,
            self.l1,
            variable_metadata(l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            True,
        )
        # Code 11 is corrected/usable, so only code 2 contributes overlay points.
        self.assertEqual(
            options["series"][1]["data"],
            [["2025-01-01T01:00:00", 100.0], ["2025-01-01T01:30:00", -50.0]],
        )

    def test_summary_codes_define_flagged_overlay_without_attrs(self) -> None:
        """The summary's corrected code drives the overlay when attrs are absent."""
        l2 = self.l2.copy(deep=True)
        l2["Fco2_QCFlag"].values[:] = [0, 11, 2, 2, 2, 2, 2]
        l2.attrs["qc_summary_id"] = "build-1"
        applied: AppliedQCSummary = {
            "dataset_id": "build-1",
            "checks": {"Fco2": ["range_check"]},
            "flag_codes": {"missing": 1, "corrected": 11, "range_check": 2},
        }
        options = build_chart_options(
            l2,
            self.l1,
            variable_metadata(l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            True,
            applied=applied,
        )
        self.assertEqual(
            options["series"][1]["data"],
            [["2025-01-01T01:00:00", 100.0], ["2025-01-01T01:30:00", -50.0]],
        )

    def test_missing_l1_keeps_l2_limits(self) -> None:
        # The overlay remains optional when no L1 dataset is available.
        options = self.chart(True, None)
        self.assert_axis_limits(options, 0.95, 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_no_finite_flagged_values_keeps_l2_limits(self) -> None:
        # Missing and infinite rejected values produce no points or axis changes.
        self.l1["Fco2"][2:4] = np.nan
        options = self.chart(True, self.l1)
        axis = options["yAxis"]
        axis_min = axis.get("min")
        axis_max = axis.get("max")
        self.assertIsNotNone(axis_min)
        self.assertIsNotNone(axis_max)
        assert axis_min is not None
        assert axis_max is not None
        self.assertAlmostEqual(axis_min, 0.95)
        self.assertAlmostEqual(axis_max, 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_limits_when_only_flagged_values_are_finite(self) -> None:
        # Flagged L1 values can set the axis even when L2 has no finite values.
        self.l2["Fco2"][:] = np.nan
        options = self.chart(True, self.l1)
        self.assert_axis_limits(options, -57.5, 107.5)

    def test_extra_l1_timestamp_is_ignored(self) -> None:
        # An unmatched extreme value must not expand the axis.
        extra = xr.Dataset(
            {"Fco2": ("time", [10000.0])},
            coords={"time": pd.to_datetime(["2025-01-01 03:30"])},
        )
        options = self.chart(True, xr.concat([self.l1, extra], dim="time"))
        self.assertEqual(
            options["series"][1]["data"],
            [["2025-01-01T01:00:00", 100.0], ["2025-01-01T01:30:00", -50.0]],
        )
        self.assert_axis_limits(options, -57.5, 107.5)

    def test_missing_l1_timestamp_is_not_plotted(self) -> None:
        # A missing L1 timestamp must not plot or shift another value into its place.
        l1 = self.l1.isel(time=[0, 1, 3, 4, 5, 6])
        options = self.chart(True, l1)
        self.assertEqual(
            options["series"][1]["data"], [["2025-01-01T01:30:00", -50.0]]
        )
        self.assert_axis_limits(options, -52.6, 4.6)

    def test_shifted_l1_timestamps_are_matched_by_time(self) -> None:
        # Equal array lengths must not be mistaken for matching timestamps.
        shifted = self.l1.assign_coords(time=self.l1.time + np.timedelta64(30, "m"))
        options = self.chart(True, shifted)
        self.assertEqual(
            options["series"][1]["data"],
            [
                ["2025-01-01T01:00:00", -1000.0],
                ["2025-01-01T01:30:00", 100.0],
                ["2025-01-01T02:00:00", -50.0],
            ],
        )
        self.assert_axis_limits(options, -1055.0, 155.0)


class TestRangeCheckGraph(unittest.TestCase):
    def setUp(self) -> None:
        time = pd.date_range("2025-01-01", periods=2, freq="30min")
        self.l2 = xr.Dataset(
            {
                "Fco2": ("time", [1.0, 2.0]),
                "Fco2_QCFlag": ("time", [0, 0]),
            },
            coords={"time": time},
        )

    def test_chart_has_draggable_lower_and_upper_green_lines(self) -> None:
        options = build_chart_options(
            self.l2,
            None,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            False,
            range_bounds={"lower": -5.0, "upper": 10.0},
            range_visible=True,
        )

        graphic = options.get("graphic")
        self.assertIsNotNone(graphic)
        assert graphic is not None
        elements = graphic[0]["elements"]
        self.assertEqual(
            [element["id"] for element in elements],
            ["range-lower", "range-upper"],
        )
        self.assertTrue(
            all(element["draggable"] == "vertical" for element in elements)
        )
        self.assertTrue(all(":ondrag" not in element for element in elements))
        self.assertTrue(
            all(
                element["children"][0]["shape"]["width"] == 1
                and element["children"][1]["shape"]["x2"] == 1
                for element in elements
            )
        )
        self.assertTrue(
            all(
                element["children"][1]["style"]["stroke"] == RANGE_GREEN
                for element in elements
            )
        )
        self.assert_axis_limits_include(options, -5.0, 10.0)

    def assert_axis_limits_include(
        self, options: ChartOptions, lower: float, upper: float
    ) -> None:
        axis_min = options["yAxis"].get("min")
        axis_max = options["yAxis"].get("max")
        self.assertIsNotNone(axis_min)
        self.assertIsNotNone(axis_max)
        assert axis_min is not None
        assert axis_max is not None
        self.assertLessEqual(axis_min, lower)
        self.assertGreaterEqual(axis_max, upper)

    def test_drafts_take_precedence_over_resolved_range(self) -> None:
        resolved = {
            "Fco2": {
                "fields": {
                    "range_check": {
                        "value": {"lower": -10.0, "upper": 10.0},
                        "default_value": {"lower": -5.0, "upper": 5.0},
                    }
                }
            }
        }
        self.assertEqual(
            effective_range_bounds(
                "Fco2",
                resolved,
                {},
                {
                    "Fco2": {
                        "use_default": False,
                        "lower": -3.004,
                        "upper": 7.006,
                    }
                },
            ),
            {"lower": -3.004, "upper": 7.006},
        )
        self.assertEqual(
            effective_range_bounds(
                "Fco2",
                resolved,
                {},
                {"Fco2": {"use_default": True, "lower": -3, "upper": 7}},
            ),
            {"lower": -5.0, "upper": 5.0},
        )

    def test_resolved_bounds_preserve_sub_cent_precision(self) -> None:
        resolved = {
            "Fco2": {
                "fields": {
                    "range_check": {
                        "value": {"lower": 1.001, "upper": 1.004},
                    }
                }
            }
        }

        self.assertEqual(
            effective_range_bounds("Fco2", resolved, {}, {}),
            {"lower": 1.001, "upper": 1.004},
        )

    def test_draft_preserves_untouched_sub_cent_bound(self) -> None:
        self.assertEqual(
            effective_range_bounds(
                "Fco2",
                {},
                {},
                {
                    "Fco2": {
                        "use_default": False,
                        "lower": 1.001,
                        "upper": 1.01,
                        "edited_bound": "upper",
                    }
                },
            ),
            {"lower": 1.001, "upper": 1.01},
        )

    def test_incomplete_bound_draft_does_not_trigger_chart_update(self) -> None:
        self.assertFalse(
            range_draft_has_bounds(
                {"use_default": False, "lower": -25.0, "upper": None}
            )
        )
        self.assertTrue(
            range_draft_has_bounds(
                {"use_default": False, "lower": -25.0, "upper": 30.0}
            )
        )

    def test_first_valid_range_requires_chart_graphic_install(self) -> None:
        self.assertTrue(
            needs_range_chart_refresh(
                False, {"lower": -25.0, "upper": 30.0}
            )
        )
        self.assertFalse(
            needs_range_chart_refresh(
                True, {"lower": -25.0, "upper": 30.0}
            )
        )
        self.assertFalse(needs_range_chart_refresh(False, None))

    def test_live_axis_expansion_anchors_dragged_line_to_pointer(self) -> None:
        chart = RangeChart(
            dict(
                build_chart_options(
                self.l2,
                None,
                variable_metadata(self.l2),
                ["Fco2"],
                "2025-01-01",
                "2025-01-01",
                False,
                    range_bounds={"lower": -5.0, "upper": 10.0},
                )
            ),
            {"lower": -5.0, "upper": 10.0},
            (1.0, 2.0),
            True,
            "Fco2",
        )
        source = (
            Path(__file__)
            .parents[1]
            .joinpath("fluxui", "range_chart.js")
            .read_text(encoding="utf-8")
        )

        self.assertEqual(chart._props["range-bounds"], {"lower": -5.0, "upper": 10.0})
        self.assertIn("expandAtEdge(group, boundName)", source)
        self.assertNotIn('from "./range_', source)
        logic_source = (
            Path(__file__)
            .parents[1]
            .joinpath("fluxui", "range_chart_logic.js")
            .read_text(encoding="utf-8")
        )
        self.assertIn("component.chart.setOption({", logic_source)
        self.assertIn("yAxis: { min, max }", logic_source)
        self.assertIn("expandAtEdge(this, group, boundName)", source)
        self.assertNotIn("__fluxuiRange", source)

    def test_range_component_updates_without_resetting_data_zoom(self) -> None:
        chart = RangeChart(
            {},
            {"lower": -5.0, "upper": 10.0},
            (-1.0, 2.0),
            True,
            "Fco2",
        )

        chart.update_range(
            {"lower": -4.0, "upper": 11.0},
            (-1.0, 2.0),
            True,
        )

        self.assertEqual(chart._props["range-bounds"]["upper"], 11.0)
        self.assertNotIn("dataZoom", chart._props)
        source = Path(__file__).parents[1].joinpath("fluxui", "range_chart.js")
        self.assertIn("updateRange", source.read_text(encoding="utf-8"))

    def test_range_chart_logic_syncs_visibility_and_emits_drag(self) -> None:
        module_path = (
            Path(__file__)
            .parents[1]
            .joinpath("fluxui", "range_chart_logic.js")
            .resolve()
        )
        script = f"""
        const module = await import({json.dumps(module_path.as_uri())});
        const emitted = [];
        const groups = [
          {{parent: {{id: 'range-lower'}}}},
          {{parent: {{id: 'range-upper'}}}}
        ];
        for (const item of groups) {{
          item.parent.show = () => item.parent.visible = true;
          item.parent.hide = () => item.parent.visible = false;
        }}
        let option;
        let displayList = groups;
        const chart = {{
          getModel: () => ({{getComponent: () => ({{coordinateSystem: {{
            getRect: () => ({{x: 3, width: 200}})
          }}}})}}),
          convertToPixel: (_axis, value) => 100 - value,
          convertFromPixel: (_axis, value) => 100 - value,
          setOption: value => {{
            option = value;
          }},
          getZr: () => ({{storage: {{getDisplayList: () => displayList}}}})
        }};
        const component = {{
          chart,
          rangeBounds: {{lower: -5, upper: 10}},
          rangeDataBounds: [-1, 2],
          rangeVisible: false,
          dragging: false,
          rangeVariable: 'Fco2',
          chartId: 42,
          cancelExpansion: () => {{}},
          onRangeDrag: () => {{}},
          finishRangeDrag: (group, name) =>
            module.finishRangeDrag(component, group, name),
          $emit: (name, payload) => emitted.push({{name, payload}})
        }};
        module.syncRange(component);
        displayList = [];
        component.rangeVisible = true;
        module.syncRange(component);
        module.finishRangeDrag(component, {{y: 72}}, 'range-upper');
        console.log(JSON.stringify({{
          option,
          visibility: groups.map(item => item.parent.visible),
          emitted,
          bounds: component.rangeBounds
        }}));
        """
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            text=True,
            capture_output=True,
            check=True,
        )
        state = json.loads(result.stdout)

        self.assertEqual(state["visibility"], [True, True])
        self.assertEqual(state["option"]["graphic"][0]["elements"][0]["left"], 3)
        self.assertEqual(
            state["emitted"][0],
            {
                "name": "rangeDrag",
                "payload": {
                    "name": "upper",
                    "value": 28.0,
                    "variable": "Fco2",
                    "chartId": 42,
                },
            },
        )
        self.assertEqual(state["bounds"]["upper"], 28.0)

    def test_range_chart_logic_updates_edge_bounds(self) -> None:
        module_path = (
            Path(__file__)
            .parents[1]
            .joinpath("fluxui", "range_chart_logic.js")
            .resolve()
        )
        script = f"""
        const module = await import({json.dumps(module_path.as_uri())});
        const options = [];
        const axis = {{min: -25, max: 50}};
        const chart = {{
          getOption: () => ({{yAxis: [axis]}}),
          convertToPixel: (_axis, value) => 100 - value,
          setOption: value => options.push(value)
        }};
        const component = {{
          chart,
          dragging: true,
          lastExpansion: 0,
          pointerY: -10,
          expansionFrame: null,
          expansionTimer: null,
          rangeBounds: {{lower: -25, upper: 50}}
        }};
        global.cancelAnimationFrame = () => {{}};
        global.requestAnimationFrame = callback => {{
          callback();
          return 1;
        }};
        global.performance = {{now: () => 1000}};
        module.expandAtEdge(component, {{id: 'range-upper'}}, 'upper');
        console.log(JSON.stringify(options.at(-1)));
        """
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            text=True,
            capture_output=True,
            check=True,
        )
        option = json.loads(result.stdout)

        self.assertGreater(option["yAxis"]["max"], 50)
        self.assertEqual(option["yAxis"]["min"], -25)

    def test_hidden_ranges_clear_axis_limits_without_data(self) -> None:
        chart = RangeChart({}, {"lower": -5.0, "upper": 10.0}, None, False, "Fco2")

        self.assertIsNone(chart._props["range-data-bounds"])
        self.assertFalse(chart._props["range-visible"])

    def test_range_math_helpers_cover_axis_and_pixel_conversion(self) -> None:
        module_path = (
            Path(__file__)
            .parents[1]
            .joinpath("fluxui", "range_math.js")
            .resolve()
        )
        script = f"""
        const module = await import({json.dumps(module_path.as_uri())});
        const bounds = module.axisBounds([-10, 40], {{lower: -25, upper: 50}}, true);
        const value = module.valueAtPixel(-25, 75, 0, 100, 25);
        const pixel = module.pixelAtValue(-25, 75, 0, 100, value);
        const expansion = module.expandAxisAtPixel(-25, 75, 0, 100, -5);
        console.log(JSON.stringify({{bounds, value, pixel, expansion}}));
        """
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            text=True,
            capture_output=True,
            check=True,
        )
        values = json.loads(result.stdout)

        self.assertLess(values["bounds"]["min"], -25)
        self.assertGreater(values["bounds"]["max"], 50)
        self.assertAlmostEqual(values["value"], 50.0)
        self.assertAlmostEqual(values["pixel"], 25.0)
        self.assertEqual(values["expansion"]["direction"], "upper")
        self.assertGreater(values["expansion"]["max"], 75)

    def test_graph_uses_applied_bounds_after_draft_is_cleared(self) -> None:
        resolved = {
            "Fco2": {
                "fields": {
                    "range_check": {
                        "value": {"lower": -40.0, "upper": 40.0},
                        "default_value": {"lower": -25.0, "upper": 100.0},
                    }
                }
            }
        }
        saved_override = {
            "Fco2": {"range_check": {"lower": -40.0, "upper": 40.0}}
        }
        applied = {
            "Fco2": {
                "lower": -25.0,
                "upper": 100.0,
                "source": "default",
            }
        }

        self.assertEqual(
            graph_range_bounds(
                "Fco2", applied, {}, resolved, saved_override
            ),
            {"lower": -25.0, "upper": 100.0},
        )
        self.assertEqual(
            effective_range_bounds("Fco2", resolved, saved_override, {}),
            {"lower": -40.0, "upper": 40.0},
        )
        self.assertEqual(
            graph_range_bounds(
                "Fco2",
                applied,
                {"Fco2": {"use_default": False, "lower": -30, "upper": 35}},
                resolved,
                saved_override,
            ),
            {"lower": -30.0, "upper": 35.0},
        )

    def test_graph_hides_saved_bounds_when_applied_metadata_is_missing(self) -> None:
        resolved = {
            "Fco2": {
                "fields": {
                    "range_check": {
                        "value": {"lower": -40.0, "upper": 40.0},
                    }
                }
            }
        }
        overrides = {
            "Fco2": {"range_check": {"lower": -40.0, "upper": 40.0}}
        }

        self.assertIsNone(
            graph_range_bounds("Fco2", None, {}, resolved, overrides)
        )
        self.assertEqual(
            graph_range_bounds(
                "Fco2",
                None,
                {"Fco2": {"use_default": False, "lower": -30, "upper": 30}},
                resolved,
                overrides,
            ),
            {"lower": -30.0, "upper": 30.0},
        )

    def test_editor_bound_preserves_saved_other_side_for_a_graph_drag(self) -> None:
        saved = {
            "Fco2": {
                "fields": {
                    "range_check": {
                        "value": {"lower": -40.0, "upper": 40.0},
                        "default_value": {"lower": -25.0, "upper": 100.0},
                    }
                }
            }
        }
        overrides = {
            "Fco2": {"range_check": {"lower": -40.0, "upper": 40.0}}
        }

        self.assertEqual(
            effective_range_bounds("Fco2", saved, overrides, {}),
            {"lower": -40.0, "upper": 40.0},
        )
        edit_bounds = drag_edit_bounds(
            "Fco2",
            {"lower": -25.0, "upper": 100.0},
            saved,
            overrides,
            {},
        )
        self.assertIsNotNone(edit_bounds)
        assert edit_bounds is not None
        draft = dragged_range_draft("upper", 30.0, edit_bounds)
        self.assertEqual(draft, {"lower": -40.0, "upper": 30.0})

    def test_drag_uses_applied_bounds_when_configured_range_was_removed(self) -> None:
        self.assertEqual(
            drag_edit_bounds(
                "Fco2",
                {"lower": -25.0, "upper": 100.0},
                {},
                {},
                {},
            ),
            {"lower": -25.0, "upper": 100.0},
        )

    def test_hidden_range_bounds_exclude_axis_values(self) -> None:
        self.assertEqual(
            chart_data_bounds(
                self.l2,
                None,
                ["Fco2"],
                "2025-01-01",
                "2025-01-01",
                False,
            ),
            (1.0, 2.0),
        )

        options = build_chart_options(
            self.l2,
            None,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            False,
            range_bounds={"lower": -50.0, "upper": 100.0},
            range_visible=False,
        )

        axis = options["yAxis"]
        axis_min = axis.get("min")
        axis_max = axis.get("max")
        self.assertIsNotNone(axis_min)
        self.assertIsNotNone(axis_max)
        assert axis_min is not None
        assert axis_max is not None
        self.assertAlmostEqual(axis_min, 0.95)
        self.assertAlmostEqual(axis_max, 2.05)

    def test_visible_range_bounds_are_included_in_axis_values(self) -> None:
        options = build_chart_options(
            self.l2,
            None,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            False,
            range_bounds={"lower": -50.0, "upper": 100.0},
            range_visible=True,
        )

        self.assert_axis_limits_include(options, -50.0, 100.0)

    def test_range_bounds_are_hidden_by_default(self) -> None:
        options = build_chart_options(
            self.l2,
            None,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            False,
            range_bounds={"lower": -50.0, "upper": 100.0},
        )

        self.assert_axis_limits_include(options, 1.0, 2.0)

    def test_invalid_or_incomplete_draft_is_not_plotted(self) -> None:
        for draft in (
            {"use_default": False, "lower": None, "upper": 5},
            {"use_default": False, "lower": 5, "upper": 5},
        ):
            with self.subTest(draft=draft):
                self.assertIsNone(
                    effective_range_bounds("Fco2", {}, {}, {"Fco2": draft})
                )


class TestViewerDateRange(unittest.TestCase):
    def setUp(self) -> None:
        times = pd.to_datetime(
            [
                "2024-12-31 23:59:59",
                "2025-01-01 00:00:00",
                "2025-01-02 00:00:00",
                "2025-01-02 23:59:59",
                "2025-01-03 00:00:00",
            ]
        )
        self.l2 = xr.Dataset(
            {
                "Fco2": ("time", [0.0, 1.0, 2.0, 3.0, 4.0]),
                "Fco2_QCFlag": ("time", [2, 0, 10, 2, 2]),
            },
            coords={"time": times},
        )
        self.l1 = xr.Dataset(
            {"Fco2": ("time", [10.0, 11.0, 12.0, 13.0, 14.0])},
            coords={"time": times},
        )

    def test_chart_and_flagged_overlay_exclude_next_midnight(self) -> None:
        options = build_chart_options(
            self.l2,
            self.l1,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-02",
            True,
        )
        self.assertEqual(
            options["series"][0]["data"],
            [
                ["2025-01-01T00:00:00", 1.0],
                ["2025-01-02T00:00:00", 2.0],
                ["2025-01-02T23:59:59", 3.0],
            ],
        )
        self.assertEqual(
            options["series"][1]["data"], [["2025-01-02T23:59:59", 13.0]]
        )

    def test_summary_excludes_next_midnight(self) -> None:
        self.assertEqual(
            build_qc_summary(self.l2, ["Fco2"], "2025-01-01", "2025-01-02"),
            ({"Fco2": 3}, [{
                "id": "Fco2:total", "check": "Total", "variable": "Fco2",
                "flagged": 1, "flagged_pct": "33.3%",
            }]),
        )
        self.assertEqual(
            build_qc_summary(self.l2, ["Fco2"], "2025-01-01", "2025-01-01"),
            ({"Fco2": 1}, [{
                "id": "Fco2:total", "check": "Total", "variable": "Fco2",
                "flagged": 0, "flagged_pct": "0.0%",
            }]),
        )

    def test_no_records_in_selected_range(self) -> None:
        self.assertEqual(
            build_qc_summary(self.l2, ["Fco2"], "2025-01-04", "2025-01-04"),
            ({"Fco2": 0}, [{
                "id": "Fco2:total", "check": "Total", "variable": "Fco2",
                "flagged": 0, "flagged_pct": "0%",
            }]),
        )
        options = build_chart_options(
            self.l2,
            self.l1,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-04",
            "2025-01-04",
            True,
        )
        self.assertNotIn("min", options["yAxis"])
        self.assertNotIn("max", options["yAxis"])
        self.assertEqual(options["series"][0]["data"], [])


class TestOptionalSummaryCapability(unittest.TestCase):
    """Per-check metadata is optional; older or failing providers still load."""

    def test_provider_without_the_method_returns_no_summary(self) -> None:
        """A provider implementing only the original contract is not rejected."""
        class LegacyProvider:
            """Implements the original FluxProvider contract only."""

            def list_sites(self) -> list[str]:
                return ["TestSite"]

        provider = cast(FluxProvider, LegacyProvider())
        self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

    def test_provider_errors_in_summary_are_treated_as_unavailable(self) -> None:
        """Malformed or unreadable metadata must not abort page setup."""
        class BrokenProvider:
            def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
                raise ValueError("invalid metadata")

        provider = cast(FluxProvider, BrokenProvider())
        self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

        class UnreadableProvider:
            def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
                raise OSError("unreadable metadata")

        provider = cast(FluxProvider, UnreadableProvider())
        self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

        class MissingCodeProvider:
            def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
                raise KeyError("range_check")

        provider = cast(FluxProvider, MissingCodeProvider())
        self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

        class MalformedProvider:
            def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
                raise TypeError("summary is not a mapping")

        provider = cast(FluxProvider, MalformedProvider())
        self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

    def test_inconsistent_summary_is_treated_as_unavailable(self) -> None:
        """A check without a recorded code would make build_qc_summary fail."""
        class MismatchedProvider:
            def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
                return {
                    "dataset_id": "build-1",
                    "checks": {"Fco2": ["range_check"]},
                    "flag_codes": {"missing": 1, "corrected": 10},
                }

        provider = cast(FluxProvider, MismatchedProvider())
        self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

    def test_malformed_summary_is_treated_as_unavailable(self) -> None:
        """Invalid shapes and codes are rejected before the UI consumes them."""
        class SummaryProvider:
            def __init__(self, summary: object) -> None:
                self.summary = summary

            def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
                return cast(AppliedQCSummary | None, self.summary)

        for summary in (
            [],
            {"dataset_id": "build-1", "checks": {}, "flag_codes": {"corrected": 10}},
            {
                "dataset_id": "build-1",
                "checks": {"Fco2": ["range_check"]},
                "flag_codes": {"missing": 1, "corrected": 10, "range_check": "2"},
            },
            {
                "dataset_id": "build-1",
                "checks": {"Fco2": ["missing"]},
                "flag_codes": {"missing": 1, "corrected": 10},
            },
        ):
            with self.subTest(summary=summary):
                provider = cast(FluxProvider, SummaryProvider(summary))
                self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

    def test_supporting_provider_returns_its_summary(self) -> None:
        """Summary metadata only exists once a run has recorded it."""
        provider = FakeProvider()
        self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))
        provider.submit_run("TestSite")
        summary = provider_applied_qc_summary(provider, "TestSite")
        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertIn("Fco2", summary["checks"])


class TestCheckSummary(unittest.TestCase):
    """Per-check counts attribute each record to its final recorded QC cause."""

    def setUp(self) -> None:
        # Codes cover usable data, missing, every applied check, and an
        # unrecognised flag that should be reported as "Other QC flags".
        self.dataset = xr.Dataset(
            {
                "Fco2": ("time", np.ones(7)),
                "Fco2_QCFlag": ("time", [0, 10, 2, 6, 1, 23, 99]),
            },
            coords={"time": pd.date_range("2025-01-01", periods=7, freq="h")},
            attrs={"qc_summary_id": "build-1"},
        )
        self.applied: AppliedQCSummary = {
            "dataset_id": "build-1",
            "checks": {
                "Fco2": [
                    "range_check", "exclude_dates", "dependency_check", "mad_filter"
                ]
            },
            "flag_codes": {
                "missing": 1, "range_check": 2, "exclude_dates": 6,
                "corrected": 10, "dependency_check": 23, "mad_filter": 24,
            },
        }

    def test_final_cause_counts_include_zero_missing_and_unknown_codes(self) -> None:
        """Every applied check gets a row, including checks with no flags."""
        counts, rows = build_qc_summary(
            self.dataset, ["Fco2"], "2025-01-01", "2025-01-01", self.applied
        )
        self.assertEqual(counts, {"Fco2": 7})
        self.assertEqual(
            [(row["check"], row["flagged"]) for row in rows],
            [
                ("Total", 5),
                ("Range check", 1),
                ("Date exclusions", 1),
                ("Dependency check", 1),
                ("MAD filter", 0),
                ("Missing", 1),
                ("Other QC flags", 1),
            ],
        )
        self.assertEqual(rows[1]["flagged_pct"], "14.3%")
        self.assertEqual(len({row["id"] for row in rows}), len(rows))

    def test_flag_attrs_take_precedence_over_summary_codes(self) -> None:
        """The loaded QCFlag encoding outranks a stale summary code."""
        dataset = self.dataset.copy(deep=True)
        dataset["Fco2_QCFlag"].values[:] = [0, 11, 2, 0, 0, 0, 0]
        dataset["Fco2_QCFlag"].attrs.update(
            {"flag_values": [0, 2, 11], "flag_meanings": "good range_check corrected"}
        )
        stale: AppliedQCSummary = {
            "dataset_id": "build-1",
            "checks": {"Fco2": ["range_check"]},
            "flag_codes": {"missing": 1, "corrected": 10, "range_check": 2},
        }
        counts, rows = build_qc_summary(
            dataset, ["Fco2"], "2025-01-01", "2025-01-01", stale
        )
        self.assertEqual(counts, {"Fco2": 7})
        self.assertEqual(
            [(row["check"], row["flagged"]) for row in rows],
            [("Total", 1), ("Range check", 1)],
        )

    def test_summary_corrected_code_is_used_without_attrs(self) -> None:
        """Without flag attrs, the summary's corrected code defines usability."""
        dataset = self.dataset.copy(deep=True)
        dataset["Fco2_QCFlag"].values[:] = [0, 11, 2, 0, 0, 0, 0]
        applied: AppliedQCSummary = {
            "dataset_id": "build-1",
            "checks": {"Fco2": ["range_check"]},
            "flag_codes": {"missing": 1, "corrected": 11, "range_check": 2},
        }
        counts, rows = build_qc_summary(
            dataset, ["Fco2"], "2025-01-01", "2025-01-01", applied
        )
        self.assertEqual(counts, {"Fco2": 7})
        self.assertEqual(
            [(row["check"], row["flagged"]) for row in rows],
            [("Total", 1), ("Range check", 1)],
        )

    def test_unexpected_check_code_is_reported_as_unavailable(self) -> None:
        """A malformed summary must not raise while indexing a missing code."""
        applied: AppliedQCSummary = {
            "dataset_id": "build-1",
            "checks": {"Fco2": ["range_check", "flag_check"]},
            "flag_codes": {"missing": 1, "corrected": 10, "range_check": 2},
        }
        counts, rows = build_qc_summary(
            self.dataset, ["Fco2"], "2025-01-01", "2025-01-01", applied
        )
        self.assertEqual(counts, {"Fco2": 7})
        self.assertEqual(
            [(row["check"], row["flagged"]) for row in rows],
            [
                ("Total", 5),
                ("Range check", 1),
                ("Flag check", "N/A"),
                ("Missing", 1),
                ("Other QC flags", 3),
            ],
        )

    def test_absent_required_code_does_not_raise(self) -> None:
        """An absent missing code must not break totals or other counts."""
        applied: AppliedQCSummary = {
            "dataset_id": "build-1",
            "checks": {"Fco2": ["range_check"]},
            "flag_codes": {"corrected": 10, "range_check": 2},
        }
        counts, rows = build_qc_summary(
            self.dataset, ["Fco2"], "2025-01-01", "2025-01-01", applied
        )
        self.assertEqual(counts, {"Fco2": 7})
        self.assertEqual(
            [(row["check"], row["flagged"]) for row in rows],
            [
                ("Total", 5),
                ("Range check", 1),
                ("Other QC flags", 4),
            ],
        )

    def test_missing_or_mismatched_metadata_shows_only_total(self) -> None:
        """Metadata from another build must not describe the loaded dataset."""
        mismatched: AppliedQCSummary = {**self.applied, "dataset_id": "another-build"}
        for applied in (None, mismatched):
            with self.subTest(applied=applied):
                _, rows = build_qc_summary(
                    self.dataset, ["Fco2"], "2025-01-01", "2025-01-01", applied
                )
                self.assertEqual(
                    [(row["check"], row["flagged"]) for row in rows], [("Total", 5)]
                )

    def test_missing_flags_are_not_reported_as_zero(self) -> None:
        """Without a QC flag variable, counts are unknown rather than zero."""
        dataset = self.dataset.drop_vars("Fco2_QCFlag")
        counts, rows = build_qc_summary(
            dataset, ["Fco2"], "2025-01-01", "2025-01-01", self.applied
        )
        self.assertEqual(len(rows), 5)
        self.assertEqual(counts, {"Fco2": 7})
        self.assertTrue(all(row["flagged"] == "N/A" for row in rows))

    def test_empty_range_keeps_applied_check_rows(self) -> None:
        """A range with no records still lists each applied check at zero."""
        counts, rows = build_qc_summary(
            self.dataset, ["Fco2"], "2025-01-02", "2025-01-02", self.applied
        )
        self.assertEqual(len(rows), 5)
        self.assertEqual(counts, {"Fco2": 0})
        self.assertTrue(all(row["flagged"] == 0 for row in rows))

    def test_record_counts_remain_per_variable(self) -> None:
        """Counts are keyed per variable so multi-variable rows stay distinct."""
        dataset = self.dataset.assign(Fe=("time", np.ones(7)))
        counts, rows = build_qc_summary(
            dataset, ["Fco2", "Fe"], "2025-01-01", "2025-01-01", self.applied
        )
        self.assertEqual(counts, {"Fco2": 7, "Fe": 7})
        self.assertEqual(rows[-1]["check"], "Fe: Total")
        self.assertEqual(rows[-1]["flagged"], "N/A")


if __name__ == "__main__":
    unittest.main()
