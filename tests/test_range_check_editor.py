"""Tests for range-check and date-window configuration helpers."""

import unittest
from datetime import datetime

from fluxui.config_logic import (
    check_settings_differ,
    current_date_windows,
    date_window_row_state,
    datetime_local_input_value,
    dependency_draft_changes,
    dependency_settings_differ,
    effective_dependency_checks,
    range_draft_changes,
    saved_date_windows,
    selected_check_variables,
    update_absolute_corrections,
    update_dependency_checks,
    update_exclude_dates,
    update_range_enabled,
    update_range_overrides,
)
from fluxui.exclusion_editor import (
    _ABSOLUTE_WINDOW_LABELS,
    _EXCLUSION_WINDOW_LABELS,
    applied_window_help,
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


class TestAppliedWindowHelp(unittest.TestCase):
    def test_reports_missing_metadata_for_absolute_corrections(self) -> None:
        self.assertEqual(
            applied_window_help([], None, _ABSOLUTE_WINDOW_LABELS),
            "Replaces values by their absolute value within each window. "
            "Bounds are inclusive local times without timezone offsets. "
            "A blank bound is unbounded; if both are blank, every record "
            "is corrected. Corrections run before linear and wind-direction "
            "corrections and before all checks.\n\n"
            "Applied correction details were not recorded for this dataset.",
        )

    def test_reports_no_applied_exclusions(self) -> None:
        self.assertEqual(
            applied_window_help([], {}, _EXCLUSION_WINDOW_LABELS),
            "Bounds are inclusive local times without timezone offsets. "
            "A blank bound is unbounded; if both are blank, all dates "
            "are excluded.\n\n"
            "No date exclusions were applied to the loaded dataset.",
        )

    def test_formats_applied_windows_with_comments_and_blank_bounds(self) -> None:
        windows = [
            {
                "start": datetime(2025, 1, 1, 10, 30),
                "end": None,
                "comment": "calibration",
            },
            {"start": None, "end": "2025-02-01T00:00"},
            {"start": "", "end": ""},
        ]
        self.assertEqual(
            applied_window_help(windows, {}, _EXCLUSION_WINDOW_LABELS),
            "Bounds are inclusive local times without timezone offsets. "
            "A blank bound is unbounded; if both are blank, all dates "
            "are excluded.\n\n"
            "Applied to the loaded dataset:\n"
            "1. 2025-01-01 10:30:00 to unbounded — calibration\n"
            "2. unbounded to 2025-02-01T00:00\n"
            "3. unbounded to unbounded",
        )


class TestSavedDateWindows(unittest.TestCase):
    def test_returns_saved_windows_for_field(self) -> None:
        saved = [{"start": "2025-01-01", "end": "2025-01-02"}]
        self.assertEqual(
            saved_date_windows(
                "Fco2",
                "absolute",
                {"Fco2": {"absolute": saved}},
            ),
            saved,
        )

    def test_returns_empty_for_missing_variable_or_field(self) -> None:
        self.assertEqual(saved_date_windows("Fco2", "exclude_dates", {}), [])
        self.assertEqual(
            saved_date_windows("Fco2", "exclude_dates", {"Fco2": {}}),
            [],
        )

    def test_returns_empty_for_empty_or_none_saved_value(self) -> None:
        self.assertEqual(
            saved_date_windows("Fco2", "absolute", {"Fco2": {"absolute": []}}),
            [],
        )
        self.assertEqual(
            saved_date_windows("Fco2", "absolute", {"Fco2": {"absolute": None}}),
            [],
        )
        self.assertEqual(saved_date_windows("Fco2", "absolute", {"Fco2": None}), [])


class TestCurrentDateWindows(unittest.TestCase):
    def test_prefers_draft_windows_including_empty_drafts(self) -> None:
        overrides = {
            "Fco2": {
                "exclude_dates": [{"start": "2025-01-01", "end": "2025-01-02"}]
            }
        }
        self.assertEqual(
            current_date_windows(
                "Fco2",
                "exclude_dates",
                {"Fco2": []},
                overrides,
            ),
            [],
        )

    def test_falls_back_to_saved_windows(self) -> None:
        saved = [{"start": "2025-01-01", "end": "2025-01-02"}]
        self.assertEqual(
            current_date_windows(
                "Fco2",
                "exclude_dates",
                {},
                {"Fco2": {"exclude_dates": saved}},
            ),
            saved,
        )

    def test_returns_empty_without_draft_or_saved_windows(self) -> None:
        self.assertEqual(
            current_date_windows("Fco2", "absolute", {}, {}),
            [],
        )


class TestDateWindowRowState(unittest.TestCase):
    def test_draft_state_uses_draft_source_label(self) -> None:
        draft = [{"start": "2025-01-01", "end": None, "enabled": True}]
        state = date_window_row_state(
            "Fco2",
            "exclude_dates",
            {"Fco2": draft},
            {
                "Fco2": {
                    "exclude_dates": [{"start": "2024-01-01", "end": None}]
                }
            },
            None,
            _EXCLUSION_WINDOW_LABELS,
        )
        self.assertEqual(state["initial_windows"], draft)
        self.assertEqual(state["applied_windows"], [])
        self.assertEqual(state["source_text"], "Site override (draft)")

    def test_saved_state_copies_initial_windows(self) -> None:
        saved = [{"start": "2025-01-01", "end": None}]
        state = date_window_row_state(
            "Fco2",
            "absolute",
            {},
            {"Fco2": {"absolute": saved}},
            {"Fco2": [{"start": "2025-01-02", "end": None}]},
            _ABSOLUTE_WINDOW_LABELS,
        )
        self.assertEqual(state["initial_windows"], saved)
        self.assertIsNot(state["initial_windows"], saved)
        self.assertIsNot(state["initial_windows"][0], saved[0])
        self.assertEqual(
            state["applied_windows"], [{"start": "2025-01-02", "end": None}]
        )
        self.assertEqual(state["source_text"], "Site config")

    def test_missing_saved_state_uses_no_site_label(self) -> None:
        state = date_window_row_state(
            "Fco2",
            "exclude_dates",
            {},
            {},
            None,
            _EXCLUSION_WINDOW_LABELS,
        )
        self.assertEqual(state["initial_windows"], [])
        self.assertEqual(state["source_text"], "No site override")


class TestAppliedCheckComparison(unittest.TestCase):
    def test_equivalent_checks_ignore_source_comments_and_window_order(self) -> None:
        self.assertFalse(
            check_settings_differ(
                {"lower": -2, "upper": 30},
                [
                    {
                        "start": "2025-01-01T00:00",
                        "end": "2025-01-02T12:30:00",
                        "comment": "updated reason",
                    },
                    {"start": "2025-02-01", "end": None},
                ],
                {
                    "lower": -2.0,
                    "upper": 30.0,
                    "source": "default",
                },
                [
                    {"start": "2025-02-01T00:00:00", "end": None},
                    {
                        "start": "2025-01-01",
                        "end": "2025-01-02 12:30:00",
                        "comment": "original reason",
                    },
                ],
            )
        )

    def test_reports_range_and_exclusion_changes(self) -> None:
        applied_range = {"lower": -2.0, "upper": 30.0}
        applied_windows = [{"start": "2025-01-01", "end": "2025-01-02"}]

        self.assertTrue(
            check_settings_differ(
                {"lower": -3.0, "upper": 30.0},
                applied_windows,
                applied_range,
                applied_windows,
            )
        )
        self.assertTrue(
            check_settings_differ(
                applied_range,
                [{"start": "2025-01-01", "end": "2025-01-03"}],
                applied_range,
                applied_windows,
            )
        )

    def test_reports_added_or_removed_checks(self) -> None:
        self.assertTrue(
            check_settings_differ(
                {"lower": -2.0, "upper": 30.0},
                [],
                None,
                [],
            )
        )
        self.assertTrue(
            check_settings_differ(
                None,
                [],
                None,
                [{"start": None, "end": None}],
            )
        )
        self.assertFalse(check_settings_differ(None, [], None, []))

    def test_disabled_windows_do_not_affect_applied_comparison(self) -> None:
        """A disabled window is not part of the effective check behavior."""
        disabled = {"start": "2025-01-01", "end": None, "enabled": False}
        self.assertFalse(check_settings_differ(None, [disabled], None, []))
        self.assertTrue(
            check_settings_differ(None, [{**disabled, "enabled": True}], None, [])
        )

    def test_reports_absolute_correction_changes(self) -> None:
        """Absolute corrections are compared separately from checks."""
        applied = [{"start": "2025-01-01", "end": "2025-01-02"}]
        self.assertFalse(
            check_settings_differ(
                None,
                [],
                None,
                [],
                current_corrections=applied,
                applied_corrections=applied,
            )
        )
        self.assertTrue(
            check_settings_differ(
                None,
                [],
                None,
                [],
                current_corrections=[{"start": "2025-01-01", "end": None}],
                applied_corrections=applied,
            )
        )
        self.assertFalse(
            check_settings_differ(
                None,
                [],
                None,
                [],
                current_corrections=[
                    {**applied[0], "comment": "draft reason", "enabled": True}
                ],
                applied_corrections=applied,
            )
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
            "Fco2": {"use_default": False, "lower": -40.004, "upper": 40.01},
            "Fe": {"use_default": True, "lower": -100.0, "upper": 600.0},
        }

        self.assertEqual(
            range_draft_changes(drafts),
            {
                "Fco2": {"lower": -40.004, "upper": 40.01},
                "Fe": None,
            },
        )


class TestRangeOverrideUpdates(unittest.TestCase):
    def test_range_switch_is_independent_of_bounds_override(self) -> None:
        """Disabling keeps any site bounds; enabling removes only the switch."""
        config = {"Fco2": {"dependency_check": ["Ta_2m"]}}
        disabled = update_range_enabled(config, {"Fco2": {"enabled": False}})
        self.assertEqual(
            disabled,
            {"Fco2": {"dependency_check": ["Ta_2m"], "range_check_enabled": False}},
        )
        self.assertEqual(
            update_range_enabled(disabled, {"Fco2": {"enabled": True}}), config
        )
        self.assertNotIn("range_check_enabled", config["Fco2"])

    def test_override_inherited_range_without_mutating_original(self) -> None:
        config = {"Fco2": {"dependency_check": ["Ta_2m"]}}
        updated = update_range_overrides(
            config, {"Fco2": {"lower": -40.004, "upper": 40.006}}
        )

        self.assertEqual(
            updated,
            {
                "Fco2": {
                    "dependency_check": ["Ta_2m"],
                    "range_check": {"lower": -40.004, "upper": 40.006},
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


class TestDependencyCheckUpdates(unittest.TestCase):
    def test_site_override_and_default_reset_preserve_other_fields(self) -> None:
        config = {
            "Fco2": {
                "range_check": {"lower": -40.0, "upper": 40.0},
                "dependency_check": ["Ta_2m"],
            }
        }

        updated = update_dependency_checks(
            config, {"Fco2": ["Ta_2m", "RH_2m"], "Fe": ["Fco2"]}
        )
        self.assertEqual(
            updated["Fco2"],
            {
                "range_check": {"lower": -40.0, "upper": 40.0},
                "dependency_check": ["Ta_2m", "RH_2m"],
            },
        )
        self.assertEqual(config["Fco2"]["dependency_check"], ["Ta_2m"])
        self.assertEqual(
            update_dependency_checks(updated, {"Fco2": None}),
            {
                "Fco2": {"range_check": {"lower": -40.0, "upper": 40.0}},
                "Fe": {"dependency_check": ["Fco2"]},
            },
        )

    def test_empty_duplicate_and_self_dependencies_are_rejected(self) -> None:
        for dependencies in ([], ["Ta_2m", "Ta_2m"], ["Fco2"]):
            with self.subTest(dependencies=dependencies), self.assertRaises(
                ValueError
            ):
                update_dependency_checks({"Fco2": {}}, {"Fco2": dependencies})

    def test_draft_changes_and_effective_inherited_values(self) -> None:
        resolved = {
            "Fco2": {
                "fields": {
                    "dependency_check": {
                        "value": ["Ta_2m"],
                        "default_value": ["Ta_2m", "RH_2m"],
                    }
                }
            }
        }
        self.assertEqual(
            dependency_draft_changes(
                {
                    "Fco2": {
                        "use_default": False,
                        "dependencies": ["Ta_2m", "RH_2m"],
                    }
                }
            ),
            {"Fco2": ["Ta_2m", "RH_2m"]},
        )
        self.assertEqual(
            dependency_draft_changes(
                {"Fco2": {"use_default": True, "dependencies": []}}
            ),
            {"Fco2": None},
        )
        self.assertEqual(
            effective_dependency_checks(
                "Fco2", resolved, {"Fco2": {"dependency_check": ["Ta_2m"]}}, {}
            ),
            ["Ta_2m"],
        )
        self.assertEqual(
            effective_dependency_checks(
                "Fco2",
                resolved,
                {"Fco2": {"dependency_check": ["Ta_2m"]}},
                {"Fco2": {"use_default": True, "dependencies": []}},
            ),
            ["Ta_2m", "RH_2m"],
        )
        self.assertFalse(
            dependency_settings_differ(["Ta_2m", "RH_2m"], ["RH_2m", "Ta_2m"])
        )
        self.assertTrue(dependency_settings_differ(["Ta_2m"], ["RH_2m"]))


class TestExcludeDateUpdates(unittest.TestCase):
    def test_disabled_windows_keep_their_settings(self) -> None:
        """Disabling a window preserves its bounds and comment for later reuse."""
        updated = update_exclude_dates(
            {},
            {"Fco2": [{"start": "2025-01-01", "comment": "bad", "enabled": False}]},
        )
        window = updated["Fco2"]["exclude_dates"][0]
        self.assertEqual(window["start"], "2025-01-01 00:00:00")
        self.assertEqual(window["comment"], "bad")
        self.assertIs(window["enabled"], False)
        enabled = update_exclude_dates(
            updated, {"Fco2": [{**window, "enabled": True}]}
        )
        self.assertNotIn("enabled", enabled["Fco2"]["exclude_dates"][0])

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


class TestAbsoluteCorrectionUpdates(unittest.TestCase):
    def test_add_multiple_windows_and_normalize_optional_comments(self) -> None:
        config = {"Fco2": {"range_check": {"lower": -40.0, "upper": 40.0}}}

        updated = update_absolute_corrections(
            config,
            {
                "Fco2": [
                    {
                        "start": "2025-01-01T00:00",
                        "end": "2025-01-02T12:30",
                        "comment": "  signed values  ",
                    },
                    {"start": "", "end": None, "comment": ""},
                ]
            },
        )

        self.assertEqual(
            updated,
            {
                "Fco2": {
                    "range_check": {"lower": -40.0, "upper": 40.0},
                    "absolute": [
                        {
                            "start": "2025-01-01 00:00:00",
                            "end": "2025-01-02 12:30:00",
                            "comment": "signed values",
                        },
                        {
                            "start": None,
                            "end": None,
                            "comment": None,
                        },
                    ],
                }
            },
        )
        self.assertNotIn("absolute", config["Fco2"])

    def test_disabled_correction_keeps_its_settings(self) -> None:
        updated = update_absolute_corrections(
            {},
            {
                "Fco2": [
                    {
                        "start": "2025-01-01",
                        "end": None,
                        "comment": "bad period",
                        "enabled": False,
                    }
                ]
            },
        )
        window = updated["Fco2"]["absolute"][0]
        self.assertEqual(window["start"], "2025-01-01 00:00:00")
        self.assertEqual(window["comment"], "bad period")
        self.assertIs(window["enabled"], False)

        enabled = update_absolute_corrections(
            updated, {"Fco2": [{**window, "enabled": True}]}
        )
        self.assertNotIn("enabled", enabled["Fco2"]["absolute"][0])

    def test_remove_corrections_preserves_other_checks(self) -> None:
        config = {
            "Fco2": {
                "range_check": {"lower": -40.0, "upper": 40.0},
                "absolute": [{"start": None, "end": None}],
            }
        }

        updated = update_absolute_corrections(config, {"Fco2": []})

        self.assertEqual(
            updated, {"Fco2": {"range_check": config["Fco2"]["range_check"]}}
        )

    def test_invalid_or_reversed_bounds_are_rejected(self) -> None:
        for window in (
            {"start": "not-a-date", "end": None},
            {"start": "2025-02-01", "end": "2025-01-01"},
        ):
            with self.subTest(window=window), self.assertRaises(ValueError):
                update_absolute_corrections({"Fco2": {}}, {"Fco2": [window]})


if __name__ == "__main__":
    unittest.main()
