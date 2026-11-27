"""Tests for the viewer's chart and QC summary."""

import unittest

import pandas as pd
import xarray as xr

from fluxui.app import build_chart_options, summary_rows, variable_metadata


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
