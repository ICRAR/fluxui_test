"""Tests for the viewer's chart options and QC summary."""

import unittest

import numpy as np
import pandas as pd
import xarray as xr

from fluxui.app import build_chart_options, summary_rows, variable_metadata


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

    def chart(self, show_flagged: bool, l1: xr.Dataset | None) -> dict:
        return build_chart_options(
            self.l2,
            l1,
            variable_metadata(self.l2),
            ["Fco2"],
            "2025-01-01",
            "2025-01-01",
            show_flagged,
        )

    def test_limits_without_overlay_use_only_l2(self) -> None:
        # Hidden L1 values must not affect the axis.
        options = self.chart(False, self.l1)
        self.assertAlmostEqual(options["yAxis"]["min"], 0.95)
        self.assertAlmostEqual(options["yAxis"]["max"], 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_limits_include_only_finite_flagged_overlay_values(self) -> None:
        # Only finite, rejected L1 values expand the axis and appear as points.
        options = self.chart(True, self.l1)
        # The visible range [-50, 100] receives 5% padding on each side.
        self.assertAlmostEqual(options["yAxis"]["min"], -57.5)
        self.assertAlmostEqual(options["yAxis"]["max"], 107.5)
        self.assertEqual(
            options["series"][1]["data"],
            [["2025-01-01T01:00:00", 100.0], ["2025-01-01T01:30:00", -50.0]],
        )

    def test_missing_l1_keeps_l2_limits(self) -> None:
        # The overlay remains optional when no L1 dataset is available.
        options = self.chart(True, None)
        self.assertAlmostEqual(options["yAxis"]["min"], 0.95)
        self.assertAlmostEqual(options["yAxis"]["max"], 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_no_finite_flagged_values_keeps_l2_limits(self) -> None:
        # Missing and infinite rejected values produce no points or axis changes.
        self.l1["Fco2"][2:4] = np.nan
        options = self.chart(True, self.l1)
        self.assertAlmostEqual(options["yAxis"]["min"], 0.95)
        self.assertAlmostEqual(options["yAxis"]["max"], 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_limits_when_only_flagged_values_are_finite(self) -> None:
        # Flagged L1 values can set the axis even when L2 has no finite values.
        self.l2["Fco2"][:] = np.nan
        options = self.chart(True, self.l1)
        self.assertAlmostEqual(options["yAxis"]["min"], -57.5)
        self.assertAlmostEqual(options["yAxis"]["max"], 107.5)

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
        self.assertAlmostEqual(options["yAxis"]["min"], -57.5)
        self.assertAlmostEqual(options["yAxis"]["max"], 107.5)

    def test_missing_l1_timestamp_is_not_plotted(self) -> None:
        # A missing L1 timestamp must not plot or shift another value into its place.
        l1 = self.l1.isel(time=[0, 1, 3, 4, 5, 6])
        options = self.chart(True, l1)
        self.assertEqual(
            options["series"][1]["data"], [["2025-01-01T01:30:00", -50.0]]
        )
        self.assertAlmostEqual(options["yAxis"]["min"], -52.6)
        self.assertAlmostEqual(options["yAxis"]["max"], 4.6)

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
        self.assertAlmostEqual(options["yAxis"]["min"], -1055.0)
        self.assertAlmostEqual(options["yAxis"]["max"], 155.0)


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
            summary_rows(self.l2, ["Fco2"], "2025-01-01", "2025-01-02"),
            [{"variable": "Fco2", "records": 3, "flagged": 1, "flagged_pct": "33.3%"}],
        )
        self.assertEqual(
            summary_rows(self.l2, ["Fco2"], "2025-01-01", "2025-01-01"),
            [{"variable": "Fco2", "records": 1, "flagged": 0, "flagged_pct": "0.0%"}],
        )

    def test_no_records_in_selected_range(self) -> None:
        self.assertEqual(
            summary_rows(self.l2, ["Fco2"], "2025-01-04", "2025-01-04"),
            [{"variable": "Fco2", "records": 0, "flagged": 0, "flagged_pct": "0%"}],
        )


if __name__ == "__main__":
    unittest.main()
