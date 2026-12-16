"""Tests for the fluxui demo provider contract and YAML handling."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np
import pandas as pd
import xarray as xr
from fluxcore.services.metadata.qc_config_schema import (
    AbsoluteCorrectionSpec,
    ExcludeDatesSpec,
    FlagCheckSpec,
    MADFilterSpec,
    RangeCheckSpec,
    SiteQCConfig,
    VariableQCSpec,
)

from fluxui.fake_provider import FakeProvider
from fluxui.local_provider import (
    LocalProvider,
    _filter_enabled_windows,
    _load_ui_qc_config,
    _pop_window_enabled,
    export_netcdf,
)
from fluxui.qc_summary import build_qc_summary, provider_applied_qc_summary


class TestFakeProvider(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = FakeProvider()

    def test_list_sites(self) -> None:
        self.assertEqual(self.provider.list_sites(), ["TestSite"])

    def test_save_and_load_config(self) -> None:
        cfg = {"Fco2": {"range_check": {"lower": -1.0, "upper": 20.0}}}
        revision = self.provider.save_l2_config("TestSite", cfg, draft=True)
        self.assertEqual(revision, "TestSite:revision-1")
        self.assertEqual(self.provider.load_l2_config("TestSite"), cfg)
        range_check = self.provider.resolved_l2_config("TestSite")["Fco2"]["fields"][
            "range_check"
        ]
        self.assertEqual(range_check["source"], "site")
        self.assertEqual(range_check["value"], cfg["Fco2"]["range_check"])

    def test_submit_and_status(self) -> None:
        exclusions = [{"start": "2025-01-01", "end": None, "comment": "bad period"}]
        self.provider.save_l2_config(
            "TestSite", {"Fco2": {"exclude_dates": exclusions}}
        )
        job_id = self.provider.submit_run("TestSite", "L2", "build")
        status = self.provider.job_status(job_id)
        self.assertEqual(status["status"], "done")
        self.assertEqual(status["level"], "L2")
        self.assertEqual(self.provider.job_log(job_id), ["fake run complete"])
        self.assertEqual(
            self.provider.applied_range_checks("TestSite"),
            {"Fco2": {"lower": -2.0, "upper": 30.0, "source": "default"}},
        )
        self.assertEqual(
            self.provider.applied_exclude_dates("TestSite"),
            {"Fco2": exclusions},
        )
        self.assertEqual(
            self.provider.resolved_l2_config("TestSite")["Fco2"]["fields"][
                "exclude_dates"
            ]["value"],
            exclusions,
        )

    def test_duplicate_site_run_is_rejected_by_local_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            provider = LocalProvider(data_root=tmp)
            with mock.patch.object(threading, "Thread") as thread_cls:
                provider.submit_run("TestSite", "L2", "build")
                with self.assertRaisesRegex(ValueError, "already in progress"):
                    provider.submit_run("TestSite", "L2", "build")
            thread_cls.return_value.start.assert_called_once()

    def test_open_dataset(self) -> None:
        ds = self.provider.open_dataset("TestSite", "L2")
        self.assertIn("Fco2", ds.data_vars)
        self.assertIn("Fco2_QCFlag", ds.data_vars)
        self.assertEqual(ds.sizes["time"], 10)

    def test_disabled_checks_are_not_recorded_as_applied(self) -> None:
        """Applied metadata must describe enabled checks only."""
        self.provider.save_l2_config(
            "TestSite",
            {
                "Fco2": {
                    "range_check_enabled": False,
                    "exclude_dates": [
                        {"start": "2025-01-01", "enabled": False},
                        {"start": "2025-01-02", "enabled": True},
                    ],
                }
            },
        )
        self.provider.submit_run("TestSite")
        self.assertEqual(self.provider.applied_range_checks("TestSite"), {})
        self.assertEqual(
            self.provider.applied_exclude_dates("TestSite"),
            {"Fco2": [{"start": "2025-01-02"}]},
        )
        summary = self.provider.applied_qc_summary("TestSite")
        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertEqual(summary["checks"]["Fco2"], ["exclude_dates"])
        self.assertEqual(
            summary["dataset_id"],
            self.provider.open_dataset("TestSite", "L2").attrs["qc_summary_id"],
        )

    def test_absolute_corrections_are_resolved_and_recorded(self) -> None:
        """Applied metadata excludes disabled corrections but keeps enabled ones."""
        corrections = [
            {"start": "2025-01-01", "comment": "signed values"},
            {"start": "2025-01-02", "enabled": False},
        ]
        self.provider.save_l2_config(
            "TestSite", {"Fco2": {"absolute": corrections}}
        )
        self.provider.submit_run("TestSite", "L2", "build")
        self.assertEqual(
            self.provider.applied_absolute_corrections("TestSite"),
            {"Fco2": [{"start": "2025-01-01", "comment": "signed values"}]},
        )
        self.assertEqual(
            self.provider.resolved_l2_config("TestSite")["Fco2"]["fields"][
                "absolute"
            ]["value"],
            corrections,
        )

    def test_export_nc(self) -> None:
        data = self.provider.export_nc("TestSite", "L2", 2025)
        self.assertTrue(data.startswith(b"CDF"))


class TestAnnualExport(unittest.TestCase):
    def test_invalid_applied_range_metadata_is_reported(self) -> None:
        invalid_entries = (
            {"Fco2": {"lower": 1}},
            {"Fco2": {"lower": "bad", "upper": 2}},
            {"Fco2": {"lower": 1, "upper": float("inf")}},
            {"Fco2": {"lower": 2, "upper": 1}},
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            processed = root / "processed"
            processed.mkdir()
            path = processed / "TestSite_L2_variables.json"
            provider = LocalProvider(data_root=root)
            for entries in invalid_entries:
                with self.subTest(entries=entries):
                    path.write_text(
                        json.dumps({"range_checks": entries}),
                        encoding="utf-8",
                    )
                    with self.assertRaisesRegex(
                        ValueError, "Invalid applied range metadata"
                    ):
                        provider.applied_range_checks("TestSite")

    def test_missing_applied_range_metadata_remains_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            processed = root / "processed"
            processed.mkdir()
            path = processed / "TestSite_L2_variables.json"
            path.write_text("{}", encoding="utf-8")

            provider = LocalProvider(data_root=root)

            self.assertIsNone(provider.applied_range_checks("TestSite"))

    def test_open_dataset_does_not_reuse_file_after_atomic_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            processed = root / "processed"
            processed.mkdir()
            path = processed / "TestSite_L2.nc"
            original = xr.Dataset(
                {"Fco2": ("time", [5.0, 40.0])},
                coords={"time": pd.date_range("2025-01-01", periods=2)},
            )
            replacement = original.copy(deep=True)
            replacement["Fco2"][:] = [5.0, 20.0]
            original.to_netcdf(path)

            provider = LocalProvider(data_root=root)
            stale = provider.open_dataset("TestSite", "L2")
            self.assertIsInstance(stale["Fco2"].data, np.ndarray)
            replacement.to_netcdf(path.with_suffix(".tmp.nc"))
            path.with_suffix(".tmp.nc").replace(path)
            refreshed = provider.open_dataset("TestSite", "L2")

            self.assertEqual(float(stale["Fco2"].max()), 40.0)
            self.assertEqual(float(refreshed["Fco2"].max()), 20.0)

    def test_export_netcdf_uses_unique_temporary_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "result.nc"
            dataset = xr.Dataset(
                {"Fco2": ("time", [1.0])},
                coords={"time": pd.date_range("2025-01-01", periods=1)},
            )
            observed: list[Path] = []
            original = xr.Dataset.to_netcdf

            def capture(
                frame: xr.Dataset, path: str | Path, *args: Any, **kwargs: Any
            ) -> Any:
                observed.append(Path(path))
                return original(frame, path, *args, **kwargs)

            with mock.patch.object(xr.Dataset, "to_netcdf", capture):
                export_netcdf(dataset, output)
                export_netcdf(dataset, output)

            self.assertEqual(len(observed), 2)
            self.assertNotEqual(observed[0], observed[1])
            self.assertTrue(all(path.name.startswith("result.") for path in observed))

    def test_exports_only_requested_calendar_year(self) -> None:
        times = pd.to_datetime(
            [
                "2023-12-31 23:30",
                "2024-01-01 00:00",
                "2024-02-29 12:00",
                "2024-12-31 23:30",
                "2025-01-01 00:00",
                "2025-01-01 23:30",
            ]
        )
        dataset = xr.Dataset(
            {"value": ("time", range(len(times))), "station_height": 12.0},
            coords={"time": times},
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            processed = root / "processed"
            processed.mkdir()
            dataset.to_netcdf(processed / "TestSite_L2.nc")
            fake = FakeProvider()
            local = LocalProvider(data_root=root)
            with mock.patch.object(fake, "open_dataset", return_value=dataset):
                for provider in (local, fake):
                    for year, expected in ((2024, times[1:4]), (2025, times[4:])):
                        with self.subTest(provider=type(provider).__name__, year=year):
                            output = root / "export.nc"
                            output.write_bytes(
                                provider.export_nc("TestSite", "L2", year)
                            )
                            with xr.open_dataset(output) as exported:
                                self.assertEqual(
                                    list(pd.to_datetime(exported.time.values)),
                                    list(expected),
                                )
                                self.assertEqual(exported.station_height.dims, ())
                                self.assertEqual(exported.station_height.item(), 12.0)

    def test_next_year_only_raises_no_records(self) -> None:
        dataset = xr.Dataset(
            {"value": ("time", [1])},
            coords={"time": pd.to_datetime(["2025-01-01 00:00"])},
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            processed = root / "processed"
            processed.mkdir()
            dataset.to_netcdf(processed / "TestSite_L2.nc")
            fake = FakeProvider()
            local = LocalProvider(data_root=root)
            with mock.patch.object(fake, "open_dataset", return_value=dataset):
                for provider in (local, fake):
                    with self.subTest(provider=type(provider).__name__):
                        with self.assertRaisesRegex(
                            ValueError, "No L2 records for TestSite in 2024"
                        ):
                            provider.export_nc("TestSite", "L2", 2024)


class TestYamlCommentPreservation(unittest.TestCase):
    def test_save_preserves_header_only_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "# header comment\n# second header line\n"
                "site: TestSite\n"
                "variables: {}\n",
                encoding="utf-8",
            )

            from fluxui.local_provider import LocalProvider

            provider = LocalProvider(
                data_root=root, metadata_root=root / "site_metadata"
            )
            provider.save_l2_config(
                "TestSite",
                {
                    "Fco2": {
                        "range_check": {"lower": -1.0, "upper": 25.0},
                        "dependency_check": ["Ta_2m"],
                    }
                },
                draft=False,
            )

            text = config.read_text(encoding="utf-8")
            self.assertIn("# header comment", text)
            self.assertIn("# second header line", text)
            self.assertIn("lower: -1.0", text)
            self.assertIn("site: TestSite", text)
            self.assertIn("variables:", text)

    def test_save_preserves_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "# keep me\n"
                "site: TestSite\n"
                "paths: {}\n"
                "variables:\n"
                "  Fco2:\n"
                "    # range comment\n"
                "    range_check:\n"
                "      lower: -2.0\n"
                "      upper: 30.0\n"
                "    # absolute comment\n"
                "    absolute:\n"
                "      # window comment\n"
                "      - start: 2024-06-01 00:00:00\n"
                "        end: 2024-07-01 00:00:00\n"
                "        comment: signed values\n"
                "    dependency_check: [Ta_2m] # keep dependency comment\n",
                encoding="utf-8",
            )

            from fluxui.local_provider import LocalProvider

            provider = LocalProvider(
                data_root=root, metadata_root=root / "site_metadata"
            )
            provider.save_l2_config(
                "TestSite",
                {
                    "Fco2": {
                        "range_check": {"lower": -1.0, "upper": 25.0},
                        "absolute": [
                            {
                                "start": "2024-06-01 00:00:00",
                                "end": "2024-07-01 00:00:00",
                                "comment": "signed values",
                            }
                        ],
                        "dependency_check": ["Ta_2m"],
                    }
                },
                draft=False,
            )

            text = config.read_text(encoding="utf-8")
            self.assertIn("# keep me", text)
            self.assertIn("# range comment", text)
            self.assertIn("# absolute comment", text)
            self.assertIn("# window comment", text)
            self.assertIn("signed values", text)
            self.assertIn("site: TestSite", text)
            self.assertIn("paths: {}", text)
            self.assertIn("dependency_check:", text)
            self.assertIn("[Ta_2m] # keep dependency comment", text)
            self.assertIn("# keep dependency comment", text)
            self.assertIn("lower: -1.0", text)
            self.assertIn("upper: 25.0", text)

    def test_removing_absolute_window_keeps_remaining_comment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    absolute:\n"
                "      # first note\n"
                "      - start: '2025-01-01'\n"
                "        end: '2025-01-02'\n"
                "        comment: first\n"
                "      # second note\n"
                "      - start: '2025-02-01'\n"
                "        end: '2025-02-02'\n"
                "        comment: second\n",
                encoding="utf-8",
            )
            provider = LocalProvider(data_root=root)
            loaded = provider.load_l2_config("TestSite")
            del loaded["Fco2"]["absolute"][0]
            provider.save_l2_config("TestSite", loaded, draft=False)

            saved = config.read_text(encoding="utf-8")
            self.assertNotIn("# first note", saved)
            self.assertIn("# second note", saved)
            self.assertNotIn("2025-01-01", saved)
            self.assertIn("2025-02-01", saved)

    def test_reordering_absolute_windows_keeps_comments_with_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    absolute:\n"
                "      # first note\n"
                "      - start: '2025-01-01'\n"
                "        end: '2025-01-02'\n"
                "        comment: first\n"
                "      # second note\n"
                "      - start: '2025-02-01'\n"
                "        end: '2025-02-02'\n"
                "        comment: second\n",
                encoding="utf-8",
            )
            provider = LocalProvider(data_root=root)
            loaded = provider.load_l2_config("TestSite")
            loaded["Fco2"]["absolute"].reverse()
            provider.save_l2_config("TestSite", loaded, draft=False)

            saved = config.read_text(encoding="utf-8")
            self.assertLess(saved.index("# second note"), saved.index("2025-02-01"))
            self.assertLess(saved.index("# first note"), saved.index("2025-01-01"))

    def test_removing_exclusion_window_keeps_remaining_comment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    exclude_dates:\n"
                "      # first exclusion\n"
                "      - start: '2025-01-01'\n"
                "      # second exclusion\n"
                "      - start: '2025-02-01'\n",
                encoding="utf-8",
            )
            provider = LocalProvider(data_root=root)
            loaded = provider.load_l2_config("TestSite")
            del loaded["Fco2"]["exclude_dates"][0]
            provider.save_l2_config("TestSite", loaded, draft=False)

            saved = config.read_text(encoding="utf-8")
            self.assertNotIn("# first exclusion", saved)
            self.assertIn("# second exclusion", saved)
            self.assertNotIn("2025-01-01", saved)
            self.assertIn("2025-02-01", saved)

    def test_reordering_windows_keeps_inline_comments_with_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    absolute:\n"
                "      - start: '2025-01-01'\n"
                "        comment: first  # inline first\n"
                "      - # second note\n"
                "        start: '2025-02-01'\n"
                "        comment: second\n",
                encoding="utf-8",
            )
            provider = LocalProvider(data_root=root)
            loaded = provider.load_l2_config("TestSite")
            loaded["Fco2"]["absolute"].reverse()
            provider.save_l2_config("TestSite", loaded, draft=False)

            saved = config.read_text(encoding="utf-8")
            self.assertLess(saved.index("# second note"), saved.index("2025-02-01"))
            self.assertLess(saved.index("2025-01-01"), saved.index("# inline first"))

    def test_adding_window_does_not_steal_existing_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    absolute:\n"
                "      # existing window\n"
                "      - start: '2025-01-01'\n"
                "        end: '2025-01-02'\n"
                "        comment: existing\n",
                encoding="utf-8",
            )
            provider = LocalProvider(data_root=root)
            loaded = provider.load_l2_config("TestSite")
            loaded["Fco2"]["absolute"].insert(
                0,
                {
                    "start": "2025-01-01",
                    "end": "2025-01-02",
                    "comment": "new",
                },
            )
            provider.save_l2_config("TestSite", loaded, draft=False)

            saved = config.read_text(encoding="utf-8")
            self.assertLess(
                saved.index("comment: new"),
                saved.index("# existing window"),
            )
            self.assertLess(
                saved.index("# existing window"),
                saved.index("comment: existing"),
            )

    def test_saving_empty_config_preserves_site_document_shape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = LocalProvider(data_root=root)
            provider.save_l2_config("TestSite", {}, draft=False)

            path = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            from ruamel.yaml import YAML

            with path.open(encoding="utf-8") as fh:
                document = YAML(typ="safe").load(fh)
            self.assertEqual(document, {"site": "TestSite", "variables": {}})

    def test_load_l2_config_returns_nested_variable_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    range_check: {lower: -1.0, upper: 25.0}\n",
                encoding="utf-8",
            )

            provider = LocalProvider(data_root=root)
            self.assertEqual(
                provider.load_l2_config("TestSite"),
                {"Fco2": {"range_check": {"lower": -1.0, "upper": 25.0}}},
            )

    def test_resolved_config_marks_nested_site_override_as_site_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    range_check: {lower: -1.0, upper: 25.0}\n",
                encoding="utf-8",
            )
            dataset = xr.Dataset(
                {
                    "Fco2": ("time", np.array([1.0])),
                    "Fe": ("time", np.array([2.0])),
                },
                coords={"time": pd.date_range("2025-01-01", periods=1)},
            )
            provider = LocalProvider(data_root=root)
            with mock.patch.object(provider, "ensure_l1", return_value=dataset):
                resolved = provider.resolved_l2_config("TestSite")

            field = resolved["Fco2"]["fields"]["range_check"]
            self.assertEqual(field["source"], "site")
            self.assertEqual(field["value"], {"lower": -1.0, "upper": 25.0})
            self.assertNotEqual(
                field["default_value"], {"lower": -1.0, "upper": 25.0}
            )

    def test_dependency_override_reports_derived_inherited_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  AH_2m:\n"
                "    dependency_check: [Ta_2m]\n",
                encoding="utf-8",
            )
            dataset = xr.Dataset(
                {
                    "Ta_2m": ("time", np.array([1.0])),
                    "RH_2m": ("time", np.array([50.0])),
                    "AH_2m": ("time", np.array([5.0])),
                },
                coords={"time": pd.date_range("2025-01-01", periods=1)},
            )
            provider = LocalProvider(data_root=root)
            with mock.patch.object(provider, "ensure_l1", return_value=dataset):
                resolved = provider.resolved_l2_config("TestSite")

        field = resolved["AH_2m"]["fields"]["dependency_check"]
        self.assertEqual(field["source"], "site")
        self.assertEqual(field["value"], ["Ta_2m"])
        self.assertEqual(field["default_value"], ["Ta_2m", "RH_2m"])
        self.assertEqual(field["default_source"], "derived")

    def test_resolved_config_reports_fluxcore_default_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset = xr.Dataset(
                {"Fco2": ("time", np.array([1.0]))},
                coords={"time": pd.date_range("2025-01-01", periods=1)},
            )
            provider = LocalProvider(data_root=root)
            with mock.patch.object(provider, "ensure_l1", return_value=dataset):
                resolved = provider.resolved_l2_config("TestSite")

            field = resolved["Fco2"]["fields"]["range_check"]
            self.assertEqual(field["source"], "default")
            self.assertEqual(field["value"], {"lower": -50.0, "upper": 50.0})
            self.assertEqual(field["default_value"], field["value"])

    def test_applied_range_checks_are_recorded_and_readable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = LocalProvider(data_root=root)
            dataset = xr.Dataset(
                {
                    "Fco2": ("time", np.array([1.0])),
                    "Fe": ("time", np.array([2.0])),
                },
                coords={"time": pd.date_range("2025-01-01", periods=1)},
                attrs={
                    "processing_level": "L2",
                    "time_step": 30,
                    "qc_summary_id": "test-build",
                },
            )
            qc = SiteQCConfig(
                site_name="TestSite",
                variables={
                    "Fco2": VariableQCSpec(
                        range_check=RangeCheckSpec(lower=-1.0, upper=25.0),
                        exclude_dates=[
                            ExcludeDatesSpec(
                                start=datetime(2025, 1, 1),
                                end=datetime(2025, 1, 2, 12, 30),
                                comment="sensor failure",
                            )
                        ],
                        absolute=[
                            AbsoluteCorrectionSpec(
                                start=datetime(2024, 6, 1),
                                end=datetime(2024, 7, 1),
                                comment="signed values",
                            )
                        ],
                    )
                },
            )
            resolved = SiteQCConfig(
                site_name="TestSite",
                variables={
                    "Fco2": VariableQCSpec(
                        range_check=RangeCheckSpec(lower=-1.0, upper=25.0),
                        exclude_dates=[
                            ExcludeDatesSpec(
                                start=datetime(2025, 1, 1),
                                end=datetime(2025, 1, 2, 12, 30),
                                comment="sensor failure",
                            )
                        ],
                        absolute=[
                            AbsoluteCorrectionSpec(
                                start=datetime(2024, 6, 1),
                                end=datetime(2024, 7, 1),
                                comment="signed values",
                            )
                        ],
                        flag_check=FlagCheckSpec(source=["diag"], reject=[1.0]),
                        dependency_check=["Ta_2m"],
                        mad_filter=MADFilterSpec(reference_var="Fsd"),
                    ),
                    "Fe": VariableQCSpec(
                        range_check=RangeCheckSpec(lower=-100.0, upper=600.0)
                    ),
                },
            )

            provider._write_variable_metadata("TestSite", dataset, qc, resolved)

            expected = {
                "Fco2": {"lower": -1.0, "upper": 25.0, "source": "site"},
                "Fe": {"lower": -100.0, "upper": 600.0, "source": "default"},
            }
            self.assertEqual(provider.applied_range_checks("TestSite"), expected)
            expected_exclusions = {
                "Fco2": [
                    {
                        "start": "2025-01-01T00:00:00",
                        "end": "2025-01-02T12:30:00",
                        "comment": "sensor failure",
                    }
                ]
            }
            self.assertEqual(
                provider.applied_exclude_dates("TestSite"), expected_exclusions
            )
            expected_absolute = {
                "Fco2": [
                    {
                        "start": "2024-06-01T00:00:00",
                        "end": "2024-07-01T00:00:00",
                        "comment": "signed values",
                    }
                ]
            }
            self.assertEqual(
                provider.applied_absolute_corrections("TestSite"),
                expected_absolute,
            )
            expected_dependencies = {"Fco2": ["Ta_2m"]}
            metadata = json.loads(
                (root / "processed" / "TestSite_L2_variables.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(metadata["range_checks"], expected)
            self.assertEqual(metadata["exclude_dates"], expected_exclusions)
            self.assertEqual(
                metadata["absolute_corrections"], expected_absolute
            )
            self.assertEqual(
                metadata["qc_summary"]["dependency_checks"],
                expected_dependencies,
            )
            summary = provider.applied_qc_summary("TestSite")
            self.assertIsNotNone(summary)
            assert summary is not None
            self.assertEqual(summary["dataset_id"], "test-build")
            self.assertIn("dependency_checks", summary)
            self.assertEqual(
                summary.get("dependency_checks"), expected_dependencies
            )
            self.assertEqual(
                summary["checks"],
                {
                    "Fco2": [
                        "range_check",
                        "exclude_dates",
                        "flag_check",
                        "dependency_check",
                        "mad_filter",
                    ],
                    "Fe": ["range_check"],
                },
            )

    def test_applied_range_checks_are_unknown_without_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            provider = LocalProvider(data_root=tmp)
            self.assertIsNone(provider.applied_range_checks("TestSite"))
            self.assertIsNone(provider.applied_exclude_dates("TestSite"))
            self.assertIsNone(provider.applied_absolute_corrections("TestSite"))
            self.assertIsNone(provider.applied_qc_summary("TestSite"))

    def test_summary_metadata_is_optional_but_invalid_data_is_rejected(self) -> None:
        """A missing summary is fine; malformed metadata raises for callers."""
        with tempfile.TemporaryDirectory() as tmp:
            provider = LocalProvider(data_root=tmp)
            path = provider.processed_dir / "TestSite_L2_variables.json"
            path.parent.mkdir()
            path.write_text('{"range_checks": {}}', encoding="utf-8")
            self.assertIsNone(provider.applied_qc_summary("TestSite"))
            path.write_text(
                json.dumps(
                    {
                        "qc_summary": {
                            "dataset_id": "build",
                            "checks": {"Fco2": ["range_check"]},
                            "flag_codes": {
                                "missing": 1,
                                "corrected": 10,
                                "range_check": "2",
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "Invalid QC summary metadata"):
                provider.applied_qc_summary("TestSite")
            self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

            path.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid variable metadata"):
                provider.applied_qc_summary("TestSite")
            self.assertIsNone(provider_applied_qc_summary(provider, "TestSite"))

    def test_applied_window_metadata_rejects_non_mapping_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            provider = LocalProvider(data_root=tmp)
            path = provider.processed_dir / "TestSite_L2_variables.json"
            path.parent.mkdir()
            path.write_text("[]", encoding="utf-8")
            for method in (
                provider.applied_range_checks,
                provider.applied_exclude_dates,
                provider.applied_absolute_corrections,
            ):
                with (
                    self.subTest(method=method.__name__),
                    self.assertRaisesRegex(ValueError, "Invalid variable metadata"),
                ):
                    method("TestSite")


class TestUIQCConfig(unittest.TestCase):
    def test_missing_config_returns_empty_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ui_config = _load_ui_qc_config("TestSite", Path(tmp))
        self.assertEqual(ui_config["qc"].site_name, "TestSite")
        self.assertEqual(ui_config["qc"].variables, {})
        self.assertEqual(ui_config["range_enabled"], {})
        self.assertEqual(ui_config["exclusions_enabled"], {})
        self.assertEqual(ui_config["absolutes_enabled"], {})

    def test_returns_switches_under_structured_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp)
            (config_dir / "TestSite.yml").write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    range_check_enabled: false\n"
                "    exclude_dates:\n"
                "      - start: '2025-01-01'\n"
                "        end: '2025-01-02'\n"
                "        enabled: false\n"
                "    absolute:\n"
                "      - start: '2025-01-03'\n"
                "        end: '2025-01-04'\n",
                encoding="utf-8",
            )
            ui_config = _load_ui_qc_config("TestSite", config_dir)

        self.assertFalse(ui_config["range_enabled"]["Fco2"])
        self.assertEqual(ui_config["exclusions_enabled"]["Fco2"], [False])
        self.assertEqual(ui_config["absolutes_enabled"]["Fco2"], [True])
        spec = ui_config["qc"].variables["Fco2"]
        self.assertEqual(len(spec.exclude_dates or []), 1)
        self.assertEqual(len(spec.absolute or []), 1)


class TestEnabledWindowHelpers(unittest.TestCase):
    def test_pop_window_enabled_treats_non_dict_windows_as_enabled(self) -> None:
        windows: list[object] = [
            "not a mapping",
            {"start": "2025-01-01"},
            {"start": "2025-01-02", "enabled": False},
        ]
        self.assertEqual(
            _pop_window_enabled("Fco2", windows, "exclusion"),
            [True, True, False],
        )
        self.assertEqual(windows[1], {"start": "2025-01-01"})
        self.assertEqual(windows[2], {"start": "2025-01-02"})

    def test_pop_window_enabled_rejects_invalid_switches(self) -> None:
        for label, message in (
            ("exclusion", "Fco2: exclusion enabled must be a boolean"),
            (
                "absolute correction",
                "Fco2: absolute correction enabled must be a boolean",
            ),
        ):
            with (
                self.subTest(label=label),
                self.assertRaisesRegex(ValueError, message),
            ):
                _pop_window_enabled("Fco2", [{"enabled": "false"}], label)

    def test_filter_enabled_windows_preserves_order(self) -> None:
        windows = ["first", "second", "third"]
        self.assertEqual(
            _filter_enabled_windows(windows, [True, False, True]),
            ["first", "third"],
        )
        self.assertEqual(
            _filter_enabled_windows(windows, [False, False, False]),
            [],
        )

    def test_filter_enabled_windows_requires_matching_switches(self) -> None:
        with self.assertRaises(ValueError):
            _filter_enabled_windows(["first"], [True, False])


class TestEnabledChecks(unittest.TestCase):
    """UI enable switches must affect QC and the applied-check snapshot."""

    def test_build_uses_enabled_checks_and_records_only_applied_checks(self) -> None:
        """Disabling a check keeps its settings but stops it flagging data."""
        # Range bounds come from the fluxcore default, so the disabled switch
        # removes an inherited check rather than a site override.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = LocalProvider(
                data_root=root,
                config_root=root / "configs",
                metadata_root=root / "meta",
            )
            times = pd.date_range("2025-01-01", periods=4, freq="30min")
            l1 = xr.Dataset(
                {"Fco2": ("time", [100.0, 1.0, 1.0, 1.0])},
                coords={"time": times},
                attrs={"time_step": 30},
            )
            config = {
                "Fco2": {
                    "range_check_enabled": False,
                    "exclude_dates": [
                        {
                            "start": "2025-01-01 00:30",
                            "end": "2025-01-01 00:30",
                            "comment": "disabled window",
                            "enabled": False,
                        },
                        {
                            "start": "2025-01-01 01:00",
                            "end": "2025-01-01 01:00",
                            "comment": "enabled window",
                        },
                    ],
                }
            }
            provider.save_l2_config("TestSite", config)
            with mock.patch.object(provider, "ensure_l1", return_value=l1):
                resolved = provider.resolved_l2_config("TestSite")
                self.assertEqual(
                    resolved["Fco2"]["fields"]["range_check"]["source"], "default"
                )
                l2 = provider._build_l2("TestSite")
                # Only the enabled 01:00 window flags data; the outlier is kept.
                self.assertEqual(l2["Fco2_QCFlag"].values.tolist(), [0, 0, 6, 0])
                self.assertEqual(l2["Fco2"].values[0], 100.0)
                self.assertEqual(provider.applied_range_checks("TestSite"), {})
                applied = provider.applied_exclude_dates("TestSite")
                self.assertIsNotNone(applied)
                assert applied is not None
                self.assertEqual(len(applied["Fco2"]), 1)
                self.assertEqual(applied["Fco2"][0]["comment"], "enabled window")
                self.assertEqual(provider.load_l2_config("TestSite"), config)
                applied_summary = provider.applied_qc_summary("TestSite")
                self.assertIsNotNone(applied_summary)
                assert applied_summary is not None
                self.assertEqual(applied_summary["checks"]["Fco2"], ["exclude_dates"])
                self.assertEqual(
                    applied_summary["dataset_id"], l2.attrs["qc_summary_id"]
                )

                config["Fco2"]["range_check_enabled"] = True
                config["Fco2"]["exclude_dates"][0]["enabled"] = True
                config["Fco2"]["exclude_dates"][1]["enabled"] = False
                provider.save_l2_config("TestSite", config)
                l2 = provider._build_l2("TestSite")
                # The range flags 00:00; the enabled exclusion flags 01:00.
                self.assertEqual(l2["Fco2_QCFlag"].values.tolist(), [2, 6, 0, 0])
                applied_ranges = provider.applied_range_checks("TestSite")
                self.assertIsNotNone(applied_ranges)
                assert applied_ranges is not None
                self.assertEqual(applied_ranges["Fco2"]["source"], "default")
                applied_summary = provider.applied_qc_summary("TestSite")
                self.assertIsNotNone(applied_summary)
                assert applied_summary is not None
                self.assertEqual(
                    applied_summary["checks"]["Fco2"],
                    ["range_check", "exclude_dates"],
                )

    def test_build_applies_enabled_absolute_corrections_only(self) -> None:
        """Disabled absolute windows stay in the draft but do not correct data."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = LocalProvider(
                data_root=root,
                config_root=root / "configs",
                metadata_root=root / "meta",
            )
            times = pd.date_range("2025-01-01", periods=4, freq="30min")
            l1 = xr.Dataset(
                {"Fco2": ("time", [-1.0, -2.0, -3.0, -4.0])},
                coords={"time": times},
                attrs={"time_step": 30},
            )
            config = {
                "Fco2": {
                    "range_check_enabled": False,
                    "absolute": [
                        {
                            "start": "2025-01-01 00:00",
                            "end": "2025-01-01 00:30",
                            "comment": "signed values",
                            "enabled": True,
                        },
                        {
                            "start": "2025-01-01 01:00",
                            "end": "2025-01-01 01:30",
                            "comment": "disabled window",
                            "enabled": False,
                        },
                    ],
                }
            }
            provider.save_l2_config("TestSite", config)
            with mock.patch.object(provider, "ensure_l1", return_value=l1):
                resolved = provider.resolved_l2_config("TestSite")
                self.assertEqual(
                    len(resolved["Fco2"]["fields"]["absolute"]["value"]), 2
                )
                l2 = provider._build_l2("TestSite")
                self.assertEqual(l2["Fco2"].values.tolist(), [1.0, 2.0, -3.0, -4.0])
                self.assertEqual(l2["Fco2_QCFlag"].values.tolist(), [10, 10, 0, 0])
                applied = provider.applied_absolute_corrections("TestSite")
                self.assertIsNotNone(applied)
                assert applied is not None
                self.assertEqual(len(applied["Fco2"]), 1)
                self.assertEqual(applied["Fco2"][0]["comment"], "signed values")
                self.assertEqual(provider.load_l2_config("TestSite"), config)

    def test_overlapping_checks_count_only_final_recorded_cause(self) -> None:
        """Exclusions overwrite the range cause, so range_check counts zero."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = LocalProvider(
                data_root=root,
                config_root=root / "configs",
                metadata_root=root / "meta",
            )
            l1 = xr.Dataset(
                {"Fco2": ("time", [100.0, 1.0, 2.0])},
                coords={"time": pd.date_range("2025-01-01", periods=3, freq="h")},
                attrs={"time_step": 60},
            )
            provider.save_l2_config(
                "TestSite",
                {"Fco2": {
                    "exclude_dates": [{
                        "start": "2025-01-01 00:00",
                        "end": "2025-01-01 01:00",
                    }]
                }},
            )
            with mock.patch.object(provider, "ensure_l1", return_value=l1):
                provider._build_l2("TestSite")
            dataset = provider.open_dataset("TestSite", "L2")
            summary = provider.applied_qc_summary("TestSite")
            _, rows = build_qc_summary(
                dataset, ["Fco2"], "2025-01-01", "2025-01-01", summary
            )
            self.assertEqual(
                [(row["check"], row["flagged"]) for row in rows],
                [("Total", 2), ("Range check", 0), ("Date exclusions", 2)],
            )

    def test_site_override_and_operational_config_are_respected(self) -> None:
        """A working draft wins for UI builds; prepare() uses operational config."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = LocalProvider(
                data_root=root,
                config_root=root / "configs",
                metadata_root=root / "meta",
            )
            l1 = xr.Dataset(
                {"Fco2": ("time", [10.0])},
                coords={"time": pd.date_range("2025-01-01", periods=1)},
                attrs={"time_step": 30},
            )
            operational = {
                "Fco2": {
                    "range_check": {"lower": 0.0, "upper": 5.0},
                    "range_check_enabled": False,
                }
            }
            working = {
                "Fco2": {
                    "range_check": {"lower": 0.0, "upper": 5.0},
                }
            }
            provider.save_l2_config("TestSite", operational, draft=False)
            provider.save_l2_config("TestSite", working)
            with mock.patch.object(provider, "ensure_l1", return_value=l1):
                self.assertEqual(
                    provider._build_l2("TestSite")["Fco2_QCFlag"].values.tolist(), [2]
                )
                self.assertEqual(
                    provider._build_l2(
                        "TestSite", config_dir=provider._l2_config_dir()
                    )["Fco2_QCFlag"].values.tolist(),
                    [0],
                )

    def test_saving_switches_preserves_nested_yaml_comments(self) -> None:
        """Switch edits update values in place so attached comments survive."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            provider = LocalProvider(
                data_root=root,
                config_root=root / "configs",
                metadata_root=root / "meta",
            )
            path = provider._operational_l2_path("TestSite")
            path.parent.mkdir(parents=True)
            path.write_text(
                "site: TestSite\n"
                "variables:\n"
                "  Fco2:\n"
                "    range_check:\n"
                "      lower: -2  # lower comment\n"
                "      upper: 30\n"
                "    exclude_dates:\n"
                "      - start: '2025-01-01' # window comment\n"
                "        end: '2025-01-02'\n"
                "    dependency_check: [Ta_2m] # dependency comment\n",
                encoding="utf-8",
            )
            config = provider.load_l2_config("TestSite")
            config["Fco2"]["range_check_enabled"] = False
            config["Fco2"]["exclude_dates"][0]["enabled"] = False
            provider.save_l2_config("TestSite", config)
            saved = provider._working_l2_path("TestSite").read_text(encoding="utf-8")
            self.assertIn("# lower comment", saved)
            self.assertIn("# window comment", saved)
            self.assertIn("# dependency comment", saved)
            self.assertEqual(provider.load_l2_config("TestSite"), config)

    def test_invalid_switches_are_rejected(self) -> None:
        """Enable switches are booleans, not truthy strings."""
        for config in (
            {"Fco2": {"range_check_enabled": "false"}},
            {"Fco2": {"exclude_dates": [{"enabled": "false"}]}},
            {"Fco2": {"absolute": [{"enabled": "false"}]}},
        ):
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                provider = LocalProvider(
                    data_root=root,
                    config_root=root / "configs",
                    metadata_root=root / "meta",
                )
                provider.save_l2_config("TestSite", config)
                l1 = xr.Dataset(
                    {"Fco2": ("time", [1.0])},
                    coords={"time": pd.date_range("2025-01-01", periods=1)},
                )
                with mock.patch.object(provider, "ensure_l1", return_value=l1):
                    with self.assertRaisesRegex(ValueError, "must be a boolean"):
                        provider.resolved_l2_config("TestSite")


class TestLocalProviderRoots(unittest.TestCase):
    def test_roots_default_below_data_root(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            root = Path(tmp).resolve()
            provider = LocalProvider(data_root=root)
            self.assertEqual(provider.config_root, root / "site_configs")
            self.assertEqual(provider.metadata_root, root / "site_metadata")

    def test_env_overrides_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            data, configs, metadata = root / "data", root / "configs", root / "meta"
            with mock.patch.dict(
                os.environ,
                {
                    "FLUXUI_DATA_ROOT": str(data),
                    "FLUXUI_CONFIG_ROOT": str(configs),
                    "FLUXUI_METADATA_ROOT": str(metadata),
                },
                clear=True,
            ):
                provider = LocalProvider()
            self.assertEqual(provider.data_root, data)
            self.assertEqual(provider.config_root, configs)
            self.assertEqual(provider.metadata_root, metadata)


class TestBundledMetadata(unittest.TestCase):
    def test_seeds_missing_metadata_from_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            provider = LocalProvider(
                data_root=root, metadata_root=root / "site_metadata"
            )
            path = provider.ensure_metadata("Calperum")
            text = path.read_text(encoding="utf-8")
            self.assertIn("site_name: Calperum", text)
            self.assertIn("time_step: 30", text)

    def test_does_not_overwrite_existing_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            metadata_dir = root / "site_metadata"
            metadata_dir.mkdir()
            existing = metadata_dir / "Calperum.yml"
            existing.write_text(
                "site_name: Calperum\nlatitude: 1.0\n", encoding="utf-8"
            )

            provider = LocalProvider(data_root=root, metadata_root=metadata_dir)
            path = provider.ensure_metadata("Calperum")
            self.assertEqual(
                path.read_text(encoding="utf-8"), existing.read_text(encoding="utf-8")
            )

    def test_unknown_site_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            provider = LocalProvider(
                data_root=root, metadata_root=root / "site_metadata"
            )
            with self.assertRaises(FileNotFoundError):
                provider.ensure_metadata("NoSuchSite")


if __name__ == "__main__":
    unittest.main()
