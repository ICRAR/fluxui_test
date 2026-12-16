"""Tests for Config pane persistence and L2 job orchestration."""

from __future__ import annotations

import unittest
from unittest import mock

from fluxui.config_service import ConfigService
from fluxui.fake_provider import FakeProvider
from fluxui.viewer_state import ViewerState


class JobStatus:
    def __init__(self) -> None:
        self.text = ""

    def set_text(self, text: str) -> None:
        self.text = text


class TestConfigService(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = FakeProvider()
        self.state = ViewerState(
            l2=self.provider.open_dataset("TestSite", "L2"),
            l1=self.provider.open_dataset("TestSite", "L1"),
            meta={},
            resolved_config=self.provider.resolved_l2_config("TestSite"),
            applied_ranges=None,
            applied_exclusions=None,
            applied_summary=None,
            overrides={},
        )
        self.refreshes: list[bool] = []
        self.service = ConfigService(
            self.provider,
            "TestSite",
            self.state,
            lambda **kwargs: self.refreshes.append(
                bool(kwargs.get("rebuild_checks"))
            ),
        )
        self.job_status = JobStatus()

    def test_save_draft_persists_and_refreshes_editor_state(self) -> None:
        self.state.range_drafts["Fco2"] = {
            "use_default": False,
            "lower": -5.0,
            "upper": 5.0,
            "enabled": True,
        }

        self.assertTrue(self.service.save_draft(self.job_status))

        self.assertEqual(self.state.range_drafts, {})
        self.assertEqual(
            self.provider.load_l2_config("TestSite")["Fco2"]["range_check"],
            {"lower": -5.0, "upper": 5.0},
        )
        self.assertEqual(self.refreshes, [True])
        self.assertTrue(self.job_status.text.startswith("Draft saved"))

    def test_apply_updates_shared_dataset_state_after_job(self) -> None:
        self.state.range_drafts["Fco2"] = {
            "use_default": False,
            "lower": -10.0,
            "upper": 10.0,
            "enabled": True,
        }

        with mock.patch(
            "fluxui.config_service.ui.timer",
            side_effect=lambda _interval, callback, once: callback(),
        ):
            self.service.apply(self.job_status)

        self.assertIsNotNone(self.state.applied_ranges)
        assert self.state.applied_ranges is not None
        self.assertEqual(
            self.state.applied_ranges["Fco2"],
            {"lower": -10.0, "upper": 10.0, "source": "site"},
        )
        self.assertEqual(self.refreshes, [True, True])
        self.assertEqual(
            self.job_status.text,
            "L2 run complete; dataset refreshed.",
        )

    def test_absolute_only_draft_is_saved_without_changing_applied_state(self) -> None:
        self.state.applied_absolutes = {"Fco2": []}
        self.state.absolute_drafts["Fco2"] = [
            {"start": "2025-01-01", "end": "", "comment": "draft", "enabled": False}
        ]

        self.assertTrue(self.service.save_draft(self.job_status))

        self.assertEqual(self.state.absolute_drafts, {})
        self.assertEqual(self.state.applied_absolutes, {"Fco2": []})
        self.assertEqual(
            self.provider.load_l2_config("TestSite")["Fco2"]["absolute"],
            [{
                "start": "2025-01-01 00:00:00",
                "end": None,
                "comment": "draft",
                "enabled": False,
            }],
        )

    def test_apply_refreshes_absolute_corrections_from_built_dataset(self) -> None:
        self.state.absolute_drafts["Fco2"] = [
            {"start": "", "end": "2025-01-01", "enabled": True},
            {"start": "2025-02-01", "end": "", "enabled": False},
        ]
        with mock.patch(
            "fluxui.config_service.ui.timer",
            side_effect=lambda _interval, callback, once: callback(),
        ):
            self.service.apply(self.job_status)

        self.assertEqual(
            self.state.applied_absolutes,
            {"Fco2": [{
                "start": None,
                "end": "2025-01-01 00:00:00",
                "comment": None,
            }]},
        )
        self.assertEqual(
            len(self.provider.load_l2_config("TestSite")["Fco2"]["absolute"]), 2
        )


if __name__ == "__main__":
    unittest.main()
