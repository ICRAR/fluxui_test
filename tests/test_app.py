"""Tests for the viewer's chart options."""

import unittest

import numpy as np
import pandas as pd
import xarray as xr

from fluxui.app import build_chart_options, variable_metadata


class TestChartAxisLimits(unittest.TestCase):
    def setUp(self) -> None:
        time = pd.date_range("2025-01-01", periods=7, freq="30min")
        self.l2 = xr.Dataset(
            {
                "Fco2": ("time", [1.0, 2.0, np.nan, np.nan, np.nan, np.nan, np.nan]),
                "Fco2_QCFlag": ("time", [0, 10, 2, 2, 2, 2, 2]),
            },
            coords={"time": time},
        )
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
        options = self.chart(False, self.l1)
        self.assertAlmostEqual(options["yAxis"]["min"], 0.95)
        self.assertAlmostEqual(options["yAxis"]["max"], 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_limits_include_only_finite_flagged_overlay_values(self) -> None:
        options = self.chart(True, self.l1)
        self.assertAlmostEqual(options["yAxis"]["min"], -57.5)
        self.assertAlmostEqual(options["yAxis"]["max"], 107.5)
        self.assertEqual(
            options["series"][1]["data"],
            [["2025-01-01T01:00:00", 100.0], ["2025-01-01T01:30:00", -50.0]],
        )

    def test_missing_l1_keeps_l2_limits(self) -> None:
        options = self.chart(True, None)
        self.assertAlmostEqual(options["yAxis"]["min"], 0.95)
        self.assertAlmostEqual(options["yAxis"]["max"], 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_no_finite_flagged_values_keeps_l2_limits(self) -> None:
        self.l1["Fco2"][2:4] = np.nan
        options = self.chart(True, self.l1)
        self.assertAlmostEqual(options["yAxis"]["min"], 0.95)
        self.assertAlmostEqual(options["yAxis"]["max"], 2.05)
        self.assertEqual(len(options["series"]), 1)

    def test_limits_when_only_flagged_values_are_finite(self) -> None:
        self.l2["Fco2"][:] = np.nan
        options = self.chart(True, self.l1)
        self.assertAlmostEqual(options["yAxis"]["min"], -57.5)
        self.assertAlmostEqual(options["yAxis"]["max"], 107.5)


if __name__ == "__main__":
    unittest.main()
