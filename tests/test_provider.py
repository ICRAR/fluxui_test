"""Tests for the fluxui demo provider contract and YAML handling."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
import xarray as xr

from fluxui.fake_provider import FakeProvider
from fluxui.local_provider import LocalProvider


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

    def test_submit_and_status(self) -> None:
        job_id = self.provider.submit_run("TestSite", "L2", "build")
        status = self.provider.job_status(job_id)
        self.assertEqual(status["status"], "done")
        self.assertEqual(status["level"], "L2")
        self.assertEqual(self.provider.job_log(job_id), ["fake run complete"])

    def test_open_dataset(self) -> None:
        ds = self.provider.open_dataset("TestSite", "L2")
        self.assertIn("Fco2", ds.data_vars)
        self.assertIn("Fco2_QCFlag", ds.data_vars)
        self.assertEqual(ds.sizes["time"], 10)

    def test_export_nc(self) -> None:
        data = self.provider.export_nc("TestSite", "L2", 2025)
        self.assertTrue(data.startswith(b"CDF"))


class TestAnnualExport(unittest.TestCase):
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
                "# header comment\n# second header line\n",
                encoding="utf-8",
            )

            from fluxui.local_provider import LocalProvider

            provider = LocalProvider(
                data_root=root, metadata_root=root / "site_metadata"
            )
            provider.save_l2_config(
                "TestSite",
                {"Fco2": {"range_check": {"lower": -1.0, "upper": 25.0}}},
                draft=False,
            )

            text = config.read_text(encoding="utf-8")
            self.assertIn("# header comment", text)
            self.assertIn("# second header line", text)
            self.assertIn("lower: -1.0", text)

    def test_save_preserves_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "site_configs" / "operational" / "L2" / "TestSite.yml"
            config.parent.mkdir(parents=True)
            config.write_text(
                "# keep me\n"
                "Fco2:\n"
                "  # range comment\n"
                "  range_check:\n"
                "    lower: -2.0\n"
                "    upper: 30.0\n",
                encoding="utf-8",
            )

            from fluxui.local_provider import LocalProvider

            provider = LocalProvider(
                data_root=root, metadata_root=root / "site_metadata"
            )
            provider.save_l2_config(
                "TestSite",
                {"Fco2": {"range_check": {"lower": -1.0, "upper": 25.0}}},
                draft=False,
            )

            text = config.read_text(encoding="utf-8")
            self.assertIn("# keep me", text)
            self.assertIn("# range comment", text)
            self.assertIn("lower: -1.0", text)
            self.assertIn("upper: 25.0", text)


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
