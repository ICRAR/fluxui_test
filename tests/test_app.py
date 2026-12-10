"""Tests for the viewer's chart options and QC summary."""

import unittest
from typing import cast

import numpy as np
import pandas as pd
import xarray as xr
from nicegui import ui

from fluxui.app import (
    ChartOptions,
    build_chart_options,
    build_qc_summary,
    provider_applied_qc_summary,
    splitter_toggle_state,
    variable_metadata,
)
from fluxui.fake_provider import FakeProvider
from fluxui.provider import AppliedQCSummary, FluxProvider


class TestSplitterToggleState(unittest.TestCase):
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
        self.assert_axis_limits(options, 0.95, 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_options_are_accepted_by_nicegui(self) -> None:
        options = self.chart(True, self.l1)
        chart = ui.echart(dict(options))
        self.assertEqual(chart.options, options)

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
        self.assert_axis_limits(options, 0.95, 2.05)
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
