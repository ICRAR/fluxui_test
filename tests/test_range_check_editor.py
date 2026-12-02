"""Tests for preparing site-specific range-check overrides."""

import unittest

from fluxui.app import (
    datetime_local_input_value,
    range_draft_changes,
    selected_check_variables,
    update_exclude_dates,
    update_range_overrides,
)


class TestDateTimeLocalInputValue(unittest.TestCase):
    def test_formats_supported_values_without_timezone_offsets(self) -> None:
        self.assertEqual(datetime_local_input_value(None), "")
        self.assertEqual(datetime_local_input_value(""), "")
        self.assertEqual(
            datetime_local_input_value("2025-01-01"),
            "2025-01-01T00:00:00",
        )
        self.assertEqual(
            datetime_local_input_value("2025-01-01 10:30:45+08:00"),
            "2025-01-01T10:30:45",
        )


class TestRangeEditorSelection(unittest.TestCase):
    def test_selected_variables_are_shown_even_without_existing_checks(self) -> None:
        self.assertEqual(
            selected_check_variables(["Fco2", "Fco2", "Ta_2m"]),
            ["Fco2", "Ta_2m"],
        )
        self.assertEqual(selected_check_variables("Fco2"), ["Fco2"])
        self.assertEqual(selected_check_variables([]), [])
        self.assertEqual(selected_check_variables(None), [])

    def test_draft_changes_include_hidden_variable_edits(self) -> None:
        drafts = {
            "Fco2": {"use_default": False, "lower": -40.0, "upper": 40.0},
            "Fe": {"use_default": True, "lower": -100.0, "upper": 600.0},
        }

        self.assertEqual(
            range_draft_changes(drafts),
            {
                "Fco2": {"lower": -40.0, "upper": 40.0},
                "Fe": None,
            },
        )


class TestRangeOverrideUpdates(unittest.TestCase):
    def test_override_inherited_range_without_mutating_original(self) -> None:
        config = {"Fco2": {"dependency_check": ["Ta_2m"]}}
        updated = update_range_overrides(
            config, {"Fco2": {"lower": -40.0, "upper": 40.0}}
        )

        self.assertEqual(
            updated,
            {
                "Fco2": {
                    "dependency_check": ["Ta_2m"],
                    "range_check": {"lower": -40.0, "upper": 40.0},
                }
            },
        )
        self.assertNotIn("range_check", config["Fco2"])

    def test_use_default_removes_only_site_range_override(self) -> None:
        config = {
            "Fco2": {
                "range_check": {"lower": -40.0, "upper": 40.0},
                "dependency_check": ["Ta_2m"],
            }
        }

        updated = update_range_overrides(config, {"Fco2": None})

        self.assertEqual(updated, {"Fco2": {"dependency_check": ["Ta_2m"]}})

    def test_invalid_bounds_are_rejected(self) -> None:
        for bounds in (
            {"lower": 5.0, "upper": 5.0},
            {"lower": 10.0, "upper": 5.0},
            {"lower": float("-inf"), "upper": 5.0},
            {"lower": 0.0, "upper": float("nan")},
        ):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                update_range_overrides({"Fco2": {}}, {"Fco2": bounds})


class TestExcludeDateUpdates(unittest.TestCase):
    def test_add_multiple_windows_and_normalize_optional_comments(self) -> None:
        config = {"Fco2": {"range_check": {"lower": -40.0, "upper": 40.0}}}

        updated = update_exclude_dates(
            config,
            {
                "Fco2": [
                    {
                        "start": "2025-01-01T00:00",
                        "end": "2025-01-02T12:30",
                        "comment": "  sensor failure  ",
                    },
                    {"start": "", "end": "2025-02-01T00:00", "comment": ""},
                ]
            },
        )

        self.assertEqual(
            updated,
            {
                "Fco2": {
                    "range_check": {"lower": -40.0, "upper": 40.0},
                    "exclude_dates": [
                        {
                            "start": "2025-01-01 00:00:00",
                            "end": "2025-01-02 12:30:00",
                            "comment": "sensor failure",
                        },
                        {
                            "start": None,
                            "end": "2025-02-01 00:00:00",
                            "comment": None,
                        },
                    ],
                }
            },
        )
        self.assertNotIn("exclude_dates", config["Fco2"])

    def test_remove_exclusions_preserves_other_checks(self) -> None:
        config = {
            "Fco2": {
                "range_check": {"lower": -40.0, "upper": 40.0},
                "exclude_dates": [{"start": None, "end": None}],
            }
        }

        updated = update_exclude_dates(config, {"Fco2": []})

        self.assertEqual(
            updated, {"Fco2": {"range_check": config["Fco2"]["range_check"]}}
        )

    def test_invalid_or_reversed_bounds_are_rejected(self) -> None:
        for window in (
            {"start": "not-a-date", "end": None},
            {"start": "2025-02-01", "end": "2025-01-01"},
        ):
            with self.subTest(window=window), self.assertRaises(ValueError):
                update_exclude_dates({"Fco2": {}}, {"Fco2": [window]})


if __name__ == "__main__":
    unittest.main()
