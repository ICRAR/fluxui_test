"""Tests for preparing site-specific range-check overrides."""

import unittest

from fluxui.app import (
    range_draft_changes,
    selected_range_check_variables,
    update_range_overrides,
)


class TestRangeEditorSelection(unittest.TestCase):
    def test_only_selected_configured_or_applied_checks_are_listed(self) -> None:
        resolved = {
            "Fco2": {"fields": {"range_check": {"value": {"lower": -50, "upper": 50}}}},
            "Ta_2m": {"fields": {"dependency_check": {"value": ["Ta"]}}},
        }
        applied = {"Fe": {"lower": -100, "upper": 600, "source": "default"}}

        self.assertEqual(
            selected_range_check_variables(
                ["Fco2", "Ta_2m", "Fe"], resolved, applied
            ),
            ["Fco2", "Fe"],
        )
        self.assertEqual(selected_range_check_variables([], resolved, applied), [])
        self.assertEqual(
            selected_range_check_variables("Fco2", resolved, applied), ["Fco2"]
        )
        self.assertEqual(selected_range_check_variables(None, resolved, applied), [])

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


if __name__ == "__main__":
    unittest.main()
