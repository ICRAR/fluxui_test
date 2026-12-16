"""Local, fluxcore-backed implementation of the fluxui provider contract.

This is the standalone demo provider. It reads the site configs from a local
data root, builds/caches L1, applies L2 QC, and writes NetCDF for the UI.

The UI never imports this module directly; it only depends on FluxProvider.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

import xarray as xr
import yaml
from fluxcore import (
    SiteContext,
    build_dataset_from_context,
    build_runtime_config,
    build_site_metadata_from_file,
    load_dependency_defaults,
    load_range_defaults,
    resolve_qc_config,
    validate_L1_config_structure,
)
from fluxcore.infrastructure.file_io import read_yml

# apply_qc is not part of fluxcore's public API. The demo provider uses it
# directly because fluxcore exposes no public in-memory L2 entry point.
from fluxcore.orchestration.qc_pipeline import QC_FLAG_CODES, apply_qc
from fluxcore.services.metadata.qc_config_schema import (
    AbsoluteCorrectionSpec,
    ExcludeDatesSpec,
    QCConfigSchema,
    SiteQCConfig,
)
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.tokens import CommentToken

from .provider import AppliedQCSummary, annual_subset
from .types import AppliedRange

DEFAULT_DATA_ROOT = Path(__file__).resolve().parents[1] / "data"
FIXTURE_METADATA_DIR = Path(__file__).resolve().parent / "fixtures"


def _pop_window_enabled(
    variable: str,
    windows: list[object],
    label: str,
) -> list[bool]:
    """Remove per-window enable switches from raw YAML and return their values."""
    switches: list[bool] = []
    for window in windows:
        if not isinstance(window, dict):
            switches.append(True)
            continue
        enabled = window.pop("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError(f"{variable}: {label} enabled must be a boolean")
        switches.append(enabled)
    return switches


def _filter_enabled_windows[WindowT](
    windows: list[WindowT],
    switches: list[bool],
) -> list[WindowT]:
    """Keep resolved windows whose corresponding enable switch is true."""
    return [
        window
        for window, enabled in zip(windows, switches, strict=True)
        if enabled
    ]


class _UIQCConfig(TypedDict):
    qc: SiteQCConfig
    range_enabled: dict[str, bool]
    exclusions_enabled: dict[str, list[bool]]
    absolutes_enabled: dict[str, list[bool]]


def _load_ui_qc_config(site: str, config_dir: Path) -> _UIQCConfig:
    """Validate UI switches separately from fluxcore's strict QC schema.

    This duplicates fluxcore.load_qc_config's loading and validation. If
    enable/disable support remains, consider adding it to that loader instead.
    """
    path = config_dir / f"{site}.yml"
    if not path.exists():
        return {
            "qc": SiteQCConfig(site_name=site, variables={}),
            "range_enabled": {},
            "exclusions_enabled": {},
            "absolutes_enabled": {},
        }
    data = read_yml(file_path=path, enforce_unique_keys=True) or {}
    range_enabled: dict[str, bool] = {}
    exclusions_enabled: dict[str, list[bool]] = {}
    absolutes_enabled: dict[str, list[bool]] = {}
    variables = data.get("variables")
    if isinstance(variables, dict):
        for variable, spec in variables.items():
            if not isinstance(spec, dict):
                continue
            enabled = spec.pop("range_check_enabled", True)
            if not isinstance(enabled, bool):
                raise ValueError(f"{variable}: range_check_enabled must be a boolean")
            range_enabled[variable] = enabled
            windows = spec.get("exclude_dates")
            if isinstance(windows, list):
                exclusions_enabled[variable] = _pop_window_enabled(
                    variable, windows, "exclusion"
                )
            corrections = spec.get("absolute")
            if isinstance(corrections, list):
                absolutes_enabled[variable] = _pop_window_enabled(
                    variable, corrections, "absolute correction"
                )
    schema = QCConfigSchema.model_validate(data)
    if schema.site != site:
        raise ValueError(
            f"QC config {path} declares site '{schema.site}', expected '{site}'"
        )
    return {
        "qc": SiteQCConfig(site_name=site, variables=dict(schema.variables)),
        "range_enabled": range_enabled,
        "exclusions_enabled": exclusions_enabled,
        "absolutes_enabled": absolutes_enabled,
    }


def _enabled_qc_config(
    resolved: SiteQCConfig,
    ui_config: _UIQCConfig,
) -> SiteQCConfig:
    """Remove disabled checks after resolving defaults, without altering drafts.

    Together with _load_ui_qc_config, this extends duplicated fluxcore loading.
    If enable/disable support remains, consider moving it into fluxcore's
    load_qc_config and preserving this post-resolution filtering.
    """
    range_enabled = ui_config["range_enabled"]
    exclusions_enabled = ui_config["exclusions_enabled"]
    absolutes_enabled = ui_config["absolutes_enabled"]
    variables = {}
    for variable, spec in resolved.variables.items():
        updates: dict[str, Any] = {}
        if not range_enabled.get(variable, True):
            updates["range_check"] = None
        if spec.exclude_dates is not None and variable in exclusions_enabled:
            updates["exclude_dates"] = (
                _filter_enabled_windows(
                    spec.exclude_dates, exclusions_enabled[variable]
                )
                or None
            )
        if spec.absolute is not None and variable in absolutes_enabled:
            updates["absolute"] = (
                _filter_enabled_windows(
                    spec.absolute, absolutes_enabled[variable]
                )
                or None
            )
        variables[variable] = spec.model_copy(update=updates)
    return SiteQCConfig(site_name=resolved.site_name, variables=variables)


def _leading_comment_block(path: Path | None) -> str:
    """Return leading blank/comment lines from a YAML file.

    ruamel.yaml preserves comments attached to keys, but a comments-only file
    (or a standalone header before the first key) has no key to attach them to,
    so the demo provider keeps that block explicitly.
    """
    if path is None or not path.exists():
        return ""
    block: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        stripped = line.strip()
        if stripped == "" or stripped.startswith("#"):
            block.append(line)
        else:
            break
    return "".join(block)


def _update_yaml_node(original: Any, value: Any) -> Any:
    """Update existing YAML containers in place to retain attached comments."""
    if isinstance(original, dict) and isinstance(value, dict):
        for key in list(original):
            if key not in value:
                del original[key]
        for key, item in value.items():
            if key in original:
                original[key] = _update_yaml_node(original[key], item)
            else:
                original[key] = item
        return original
    if isinstance(original, list) and isinstance(value, list):
        for index, item in enumerate(value):
            if index < len(original):
                original[index] = _update_yaml_node(original[index], item)
            else:
                original.append(item)
        del original[len(value):]
        return original
    return value


def _comment_tokens(value: Any) -> list[CommentToken]:
    if isinstance(value, CommentToken):
        return [value]
    if isinstance(value, list):
        return [token for item in value for token in _comment_tokens(item)]
    return []


def _comment_lines(value: Any) -> list[str]:
    return [
        line.strip()
        for token in _comment_tokens(value)
        for line in token.value.splitlines()
        if line.strip()
    ]


def _set_window_comments(item: CommentedMap, comments: list[str]) -> None:
    comments = list(dict.fromkeys(comments))
    if comments:
        item.yaml_set_start_comment(
            "\n".join(comments), indent=max(item.lc.col - 2, 0)
        )


def _move_trailing_comments(item: CommentedMap) -> list[str]:
    """Move comments after the last field onto the following window entry."""
    if not item:
        return []
    key = max(item, key=lambda name: item.lc.key(name)[0])
    slots = item.ca.items.get(key)
    # ruamel stores comments after a key in slot 2.
    if not slots or not isinstance(slots[2], CommentToken):
        return []

    token = slots[2]
    lines = token.value.splitlines()
    if token.value.startswith("\n"):
        slots[2] = None
        return [line.strip() for line in lines if line.strip()]
    if len(lines) > 1:
        slots[2] = CommentToken(
            lines[0] + "\n",
            token.start_mark,
            token.end_mark,
            token.start_mark.column,
        )
        return [line.strip() for line in lines[1:] if line.strip()]
    return []


def _attach_window_comments(seq: Any, parent: Any, field: str) -> None:
    """Move standalone list comments onto their entries before reordering."""
    if not seq:
        return

    comments = [[] for _ in seq]
    slots = parent.ca.items.get(field)
    if isinstance(slots, list) and len(slots) > 3 and slots[3]:
        comments[0].extend(_comment_lines(slots[3]))
        slots[3] = None

    if seq.ca.comment:
        comments[0].extend(_comment_lines(seq.ca.comment))
        seq.ca.comment = None

    for index, item in enumerate(seq):
        if item.ca.comment:
            comments[index].extend(_comment_lines(item.ca.comment))
            item.ca.comment = None

        sequence_slots = seq.ca.items.get(index)
        if sequence_slots and len(sequence_slots) > 1 and sequence_slots[1]:
            comments[index].extend(_comment_lines(sequence_slots[1]))
            sequence_slots[1] = None

        if index + 1 < len(seq):
            comments[index + 1].extend(_move_trailing_comments(item))

    for item, item_comments in zip(seq, comments, strict=True):
        _set_window_comments(item, item_comments)


def _window_text(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return "" if value is None else str(value).strip()


def _window_bounds(window: Any) -> tuple[str, str]:
    if not isinstance(window, dict):
        return "", ""
    return _window_text(window.get("start")), _window_text(window.get("end"))


def _match_window_entries(
    existing: list[Any],
    windows: list[dict[str, Any]],
) -> list[int | None]:
    """Match unchanged windows by bounds and comment before using either alone."""
    unmatched = list(range(len(existing)))
    matches: list[int | None] = [None] * len(windows)

    for index, window in enumerate(windows):
        bounds = _window_bounds(window)
        comment = str(window.get("comment") or "").strip()
        candidates = [
            old_index
            for old_index in unmatched
            if _window_bounds(existing[old_index]) == bounds
            and str(existing[old_index].get("comment") or "").strip() == comment
        ]
        if candidates:
            matches[index] = candidates[0]
            unmatched.remove(candidates[0])

    for index, window in enumerate(windows):
        if matches[index] is not None:
            continue
        bounds = _window_bounds(window)
        candidates = [
            old_index
            for old_index in unmatched
            if _window_bounds(existing[old_index]) == bounds
        ]
        if len(candidates) == 1:
            matches[index] = candidates[0]
            unmatched.remove(candidates[0])

    for index, window in enumerate(windows):
        if matches[index] is not None:
            continue
        comment = str(window.get("comment") or "").strip()
        candidates = [
            old_index
            for old_index in unmatched
            if str(existing[old_index].get("comment") or "").strip() == comment
        ]
        if comment and len(candidates) == 1:
            matches[index] = candidates[0]
            unmatched.remove(candidates[0])

    return matches


def _update_yaml_window_list(
    original: Any,
    value: Any,
    parent: Any,
    field: str,
) -> Any:
    """Update date-window entries while keeping comments with their entries."""
    if not isinstance(original, list) or not isinstance(value, list):
        return value

    if not original:
        return [CommentedMap(window) for window in value]

    _attach_window_comments(original, parent, field)
    matches = _match_window_entries(list(original), value)
    updated: list[Any] = []
    for window_index, window in enumerate(value):
        entry_index = matches[window_index]
        if entry_index is None:
            updated.append(CommentedMap(window))
        else:
            item = original[entry_index]
            _update_yaml_node(item, window)
            updated.append(item)

    original[:] = updated
    return original


def _netcdf_safe(value: Any) -> Any:
    """Flatten nested list/dict metadata attributes for NetCDF writing."""
    if isinstance(value, dict):
        return json.dumps(value)
    if isinstance(value, list) and any(
        isinstance(item, (list, dict)) for item in value
    ):
        return json.dumps(value)
    return value


def export_netcdf(ds: xr.Dataset, output_path: Path) -> None:
    """Squeeze singleton spatial dims and write a NetCDF file atomically."""
    spatial = [dim for dim in ("latitude", "longitude") if dim in ds.dims]
    if spatial:
        ds = ds.squeeze(spatial, drop=True)
    ds = ds.drop_vars("crs", errors="ignore")
    ds.attrs = {key: _netcdf_safe(value) for key, value in ds.attrs.items()}
    for name in ds.variables:
        if ds[name].attrs:
            ds[name].attrs = {
                key: _netcdf_safe(value) for key, value in ds[name].attrs.items()
            }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    # A unique temp path prevents concurrent writers from unlinking each other.
    tmp_path = output_path.with_name(
        f"{output_path.stem}.{uuid.uuid4().hex}.tmp{output_path.suffix}"
    )
    try:
        ds.to_netcdf(tmp_path)
        tmp_path.replace(output_path)
    finally:
        tmp_path.unlink(missing_ok=True)


def netcdf_bytes(ds: xr.Dataset) -> bytes:
    """Return a NetCDF file as bytes, without leaving a temp file behind."""
    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as fh:
        tmp = Path(fh.name)
    try:
        export_netcdf(ds, tmp)
        return tmp.read_bytes()
    finally:
        tmp.unlink(missing_ok=True)


def collect_instruments(site_config_path: Path) -> set[str]:
    """Return every instrument name referenced by the site config."""
    config = yaml.safe_load(site_config_path.read_text(encoding="utf-8"))
    instruments: set[str] = set()
    for variable in config["variables"].values():
        for raw_input in variable["input_variables"]:
            instrument = raw_input["instrument"]
            if isinstance(instrument, dict):
                instruments.update(instrument.values())
            else:
                instruments.add(instrument)
    return instruments


def _dump_windows(
    windows: list[ExcludeDatesSpec] | list[AbsoluteCorrectionSpec],
) -> list[dict[str, Any]]:
    return [window.model_dump(mode="json") for window in windows]


def variable_metadata(ds: xr.Dataset) -> list[dict[str, Any]]:
    """Describe each QC'd variable, including how many records it flags."""
    records = ds.sizes["time"]
    variables = []
    for name in sorted(map(str, ds.data_vars)):
        if name.endswith("_QCFlag") or name == "crs":
            continue
        attrs = ds[name].attrs
        flag_name = f"{name}_QCFlag"
        flagged = 0
        if flag_name in ds:
            codes = ds[flag_name].values
            flagged = int(((codes != 0) & (codes != 10)).sum())
        variables.append(
            {
                "name": name,
                "long_name": attrs.get("long_name", name),
                "units": attrs.get("units", ""),
                "standard_name": attrs.get("standard_name", ""),
                "height": attrs.get("height"),
                "flagged": flagged,
                "records": records,
                "flag_variable": flag_name if flag_name in ds else None,
            }
        )
    return variables


class LocalProvider:
    """File-based provider for the standalone demo."""

    def __init__(
        self,
        data_root: str | Path | None = None,
        metadata_root: str | Path | None = None,
        config_root: str | Path | None = None,
    ) -> None:
        configured = data_root or os.environ.get("FLUXUI_DATA_ROOT")
        self.data_root = (
            Path(configured).expanduser().resolve() if configured else DEFAULT_DATA_ROOT
        )
        metadata_configured = metadata_root or os.environ.get("FLUXUI_METADATA_ROOT")
        self.metadata_root = (
            Path(metadata_configured).expanduser().resolve()
            if metadata_configured
            else self.data_root / "site_metadata"
        )
        config_configured = config_root or os.environ.get("FLUXUI_CONFIG_ROOT")
        self.config_root = (
            Path(config_configured).expanduser().resolve()
            if config_configured
            else self.data_root / "site_configs"
        )
        self.processed_dir = self.data_root / "processed"
        self.working_dir = self.data_root / "working"
        self._l1_cache: dict[str, xr.Dataset] = {}
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Paths
    # ------------------------------------------------------------------
    def _site_config_dir(self) -> Path:
        return self.config_root / "operational"

    def _l1_config_path(self, site: str) -> Path:
        return self._site_config_dir() / f"{site}.yml"

    def _l2_config_dir(self) -> Path:
        return self._site_config_dir() / "L2"

    def _operational_l2_path(self, site: str) -> Path:
        return self._l2_config_dir() / f"{site}.yml"

    def _working_l2_path(self, site: str) -> Path:
        return self.working_dir / "L2" / f"{site}.yml"

    def _active_l2_path(self, site: str) -> Path:
        working = self._working_l2_path(site)
        return working if working.exists() else self._operational_l2_path(site)

    def _active_l2_dir(self, site: str) -> Path:
        return self._active_l2_path(site).parent

    def _metadata_path(self, site: str) -> Path:
        return self.metadata_root / f"{site}.yml"

    def ensure_metadata(self, site: str) -> Path:
        """Return the site metadata path, seeding it from a bundled fixture.

        A fresh install has no site metadata, so the bundled Calperum record is
        copied into the metadata root on first use. Existing files are never
        overwritten.
        """
        path = self._metadata_path(site)
        if path.exists():
            return path

        fixture = FIXTURE_METADATA_DIR / f"{site}.yml"
        if not fixture.exists():
            raise FileNotFoundError(
                f"Site metadata not found: {path}. "
                f"No bundled fixture exists for {site!r}."
            )

        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fixture, path)
        return path

    def _raw_dir(self, site: str) -> Path:
        candidates = [
            self.data_root / "raw" / site,
            self.data_root / site.lower(),
            self.data_root / site,
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate
        return self.data_root / "raw" / site

    def _nc_path(self, site: str, level: str) -> Path:
        return self.processed_dir / f"{site}_{level}.nc"

    # ------------------------------------------------------------------
    # Site list / config
    # ------------------------------------------------------------------
    def list_sites(self) -> list[str]:
        config_dir = self._site_config_dir()
        if not config_dir.exists():
            return []
        return sorted(path.stem for path in config_dir.glob("*.yml"))

    def load_l2_config(self, site: str) -> dict[str, Any]:
        path = self._active_l2_path(site)
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as fh:
            data = YAML(typ="safe").load(fh)
        if not data:
            return {}
        if "variables" in data:
            return data["variables"] or {}
        return data

    def resolved_l2_config(self, site: str) -> dict[str, dict[str, Any]]:
        l1 = self.ensure_l1(site)
        ui_config = _load_ui_qc_config(site, self._active_l2_dir(site))
        qc = ui_config["qc"]
        dependency_defaults = load_dependency_defaults()
        range_defaults = load_range_defaults()
        resolved = resolve_qc_config(qc, dependency_defaults, range_defaults, l1)
        default_resolved = resolve_qc_config(
            SiteQCConfig(site_name=site, variables={}),
            dependency_defaults,
            range_defaults,
            l1,
        )

        result: dict[str, dict[str, Any]] = {}
        for variable, spec in resolved.variables.items():
            fields: dict[str, Any] = {}
            site_spec = qc.variables.get(variable)
            for field, value in spec.model_dump(mode="json").items():
                if value is None:
                    continue
                source = "site"
                site_value = getattr(site_spec, field, None) if site_spec else None
                if site_value is None:
                    if field == "dependency_check":
                        default_spec = dependency_defaults.get(variable)
                        source = (
                            "default"
                            if default_spec and default_spec.dependency_check
                            else "derived"
                        )
                    else:
                        source = "default"
                field_info = {"value": value, "source": source}
                if field == "range_check":
                    default_spec = default_resolved.variables.get(variable)
                    if default_spec and default_spec.range_check:
                        field_info["default_value"] = (
                            default_spec.range_check.model_dump(mode="json")
                        )
                elif field == "dependency_check":
                    default_spec = default_resolved.variables.get(variable)
                    field_info["default_value"] = (
                        default_spec.dependency_check if default_spec else None
                    )
                    site_default = dependency_defaults.get(variable)
                    field_info["default_source"] = (
                        "default"
                        if site_default and site_default.dependency_check
                        else "derived"
                        if default_spec and default_spec.dependency_check
                        else None
                    )
                fields[field] = field_info
            result[variable] = {"fields": fields}
        return result

    def _applied_metadata_path(self, site: str) -> Path:
        return self.processed_dir / f"{site}_L2_variables.json"

    def _read_applied_metadata(self, site: str) -> dict[str, Any] | None:
        path = self._applied_metadata_path(site)
        with self._lock:
            if not path.exists():
                return None
            payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Invalid variable metadata in {path}")
        return payload

    def applied_range_checks(self, site: str) -> dict[str, AppliedRange] | None:
        """Return the range checks recorded when this site's L2 file was built."""
        payload = self._read_applied_metadata(site)
        if payload is None:
            return None
        range_checks = payload.get("range_checks")
        if range_checks is None:
            return None
        if not isinstance(range_checks, dict):
            raise ValueError(
                f"Invalid applied range metadata for {site}: "
                "'range_checks' must be a mapping"
            )

        validated: dict[str, AppliedRange] = {}
        for variable, spec in range_checks.items():
            if not isinstance(spec, dict):
                raise ValueError(
                    f"Invalid applied range metadata for {site}/{variable}: "
                    "entry must be a mapping"
                )
            lower_value = spec.get("lower")
            upper_value = spec.get("upper")
            if lower_value is None or upper_value is None:
                raise ValueError(
                    f"Invalid applied range metadata for {site}/{variable}: "
                    "lower and upper are required"
                )
            try:
                lower = float(lower_value)
                upper = float(upper_value)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid applied range metadata for {site}/{variable}: "
                    "lower and upper must be numeric"
                ) from exc
            if not math.isfinite(lower) or not math.isfinite(upper):
                raise ValueError(
                    f"Invalid applied range metadata for {site}/{variable}: "
                    "lower and upper must be finite"
                )
            if lower >= upper:
                raise ValueError(
                    f"Invalid applied range metadata for {site}/{variable}: "
                    "lower must be less than upper"
                )
            validated[str(variable)] = AppliedRange(
                lower=lower,
                upper=upper,
                source=str(spec.get("source", "unknown")),
            )
        return validated

    def applied_exclude_dates(
        self, site: str
    ) -> dict[str, list[dict[str, Any]]] | None:
        """Return date exclusions recorded when this site's L2 file was built."""
        payload = self._read_applied_metadata(site)
        if payload is None:
            return None
        return payload.get("exclude_dates")

    def applied_absolute_corrections(
        self, site: str
    ) -> dict[str, list[dict[str, Any]]] | None:
        """Return absolute corrections recorded when this site's L2 file was built."""
        payload = self._read_applied_metadata(site)
        if payload is None:
            return None
        return payload.get("absolute_corrections")

    def applied_qc_summary(self, site: str) -> AppliedQCSummary | None:
        """Return the QC summary snapshot, if the build recorded one."""
        payload = self._read_applied_metadata(site)
        if payload is None:
            return None
        path = self._applied_metadata_path(site)
        summary = payload.get("qc_summary")
        if summary is None:
            return None
        if not isinstance(summary, dict):
            raise ValueError(f"Invalid QC summary metadata in {path}")
        dataset_id = summary.get("dataset_id")
        checks = summary.get("checks")
        flag_codes = summary.get("flag_codes")
        dependency_checks = summary.get("dependency_checks")
        if (
            not isinstance(dataset_id, str)
            or not dataset_id
            or not isinstance(checks, dict)
            or not isinstance(flag_codes, dict)
            or any(
                not isinstance(key, str) or type(code) is not int
                for key, code in flag_codes.items()
            )
            or 0 in flag_codes.values()
            or len(flag_codes) != len(set(flag_codes.values()))
            or "missing" not in flag_codes
            or "corrected" not in flag_codes
            or any(
                not isinstance(variable, str)
                or not isinstance(names, list)
                or any(
                    not isinstance(name, str)
                    or name not in flag_codes
                    or name in {"missing", "corrected"}
                    for name in names
                )
                or len(names) != len(set(names))
                for variable, names in checks.items()
            )
            or (
                "dependency_checks" in summary
                and (
                    not isinstance(dependency_checks, dict)
                    or any(
                        not isinstance(variable, str)
                        or not isinstance(dependencies, list)
                        or not dependencies
                        or any(
                            not isinstance(dependency, str) or not dependency
                            for dependency in dependencies
                        )
                        or len(dependencies) != len(set(dependencies))
                        for variable, dependencies in dependency_checks.items()
                    )
                )
            )
        ):
            raise ValueError(f"Invalid QC summary metadata in {path}")
        result: AppliedQCSummary = {
            "dataset_id": dataset_id,
            "checks": checks,
            "flag_codes": flag_codes,
        }
        if dependency_checks is not None:
            result["dependency_checks"] = dependency_checks
        return result

    def save_l2_config(self, site: str, cfg: dict[str, Any], draft: bool = True) -> str:
        target = (
            self._working_l2_path(site) if draft else self._operational_l2_path(site)
        )
        target.parent.mkdir(parents=True, exist_ok=True)

        base = target if target.exists() else self._operational_l2_path(site)
        if not base.exists():
            base = None

        header = _leading_comment_block(base) if base is not None else ""
        yaml_rt = YAML()
        yaml_rt.preserve_quotes = True
        if base is not None:
            with base.open("r", encoding="utf-8") as fh:
                data = yaml_rt.load(fh)
            if data is None:
                data = {}
        else:
            data = {"site": site, "variables": {}}

        if "variables" in data:
            variables = data["variables"] or {}
        else:
            variables = {}
            for key in list(data):
                if key not in {"site", "paths"}:
                    variables[key] = data.pop(key)
            data["site"] = site
        if data.get("site") is None:
            data["site"] = site

        for variable, spec in cfg.items():
            if variable not in variables:
                variables[variable] = spec
                continue
            node = variables[variable]
            for field, value in spec.items():
                if field not in node:
                    node[field] = value
                elif field in {"exclude_dates", "absolute"}:
                    node[field] = _update_yaml_window_list(
                        node[field], value, node, field
                    )
                elif field == "range_check":
                    node[field] = _update_yaml_node(node[field], value)
                elif field == "dependency_check":
                    node[field] = _update_yaml_node(node[field], value)
                else:
                    node[field] = value
            for field in list(node.keys()):
                if field not in spec:
                    del node[field]

        for variable in list(variables.keys()):
            if variable not in cfg:
                del variables[variable]
            elif not variables[variable]:
                del variables[variable]
        data["variables"] = variables

        from io import StringIO

        buffer = StringIO()
        yaml_rt.dump(data, buffer)
        text = buffer.getvalue()
        if header and not text.startswith(header):
            text = header + text
        target.write_text(text, encoding="utf-8")

        return f"{site}:{datetime.now(UTC).isoformat()}"

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    def _build_context(self, site: str) -> SiteContext:
        l1_config = self._l1_config_path(site)
        metadata_path = self.ensure_metadata(site)
        if not l1_config.exists():
            raise FileNotFoundError(f"L1 site config not found: {l1_config}")

        validated = validate_L1_config_structure(file=l1_config)
        instrument_uris: dict[str, str | None] = {
            name: f"urn:demo:instrument:{name.replace(' ', '_')}"
            for name in collect_instruments(l1_config)
        }
        runtime_config = build_runtime_config(
            validated,
            instrument_uris=instrument_uris,
            input_data_path=self._raw_dir(site),
        )
        metadata = build_site_metadata_from_file(metadata_path)
        return SiteContext(runtime_config=runtime_config, metadata=metadata)

    def ensure_l1(self, site: str) -> xr.Dataset:
        """Build L1 once and cache it; reuse the NetCDF on later calls."""
        with self._lock:
            if site in self._l1_cache:
                return self._l1_cache[site]

            nc_path = self._nc_path(site, "L1")
            if nc_path.exists():
                dataset = xr.open_dataset(nc_path).load()
            else:
                dataset = build_dataset_from_context(self._build_context(site))
                export_netcdf(dataset, nc_path)

            self._l1_cache[site] = dataset
            return dataset

    def _build_l2(
        self,
        site: str,
        config_dir: Path | None = None,
        log: list[str] | None = None,
    ) -> xr.Dataset:
        messages = log if log is not None else []
        messages.append("Ensuring L1 dataset (cached)")
        l1 = self.ensure_l1(site)
        messages.append(f"L1: {l1.sizes['time']} records")

        qc_dir = config_dir if config_dir is not None else self._active_l2_dir(site)
        ui_config = _load_ui_qc_config(site, qc_dir)
        qc = ui_config["qc"]
        resolved = resolve_qc_config(
            qc,
            load_dependency_defaults(),
            load_range_defaults(),
            l1,
        )
        resolved = _enabled_qc_config(resolved, ui_config)
        messages.append(
            f"Applying QC to {len(resolved.variables)} configured variables"
        )

        # apply_qc mutates the dataset; copy L1 so repeated runs stay clean.
        l2 = apply_qc(l1.copy(deep=True), resolved)
        l2.attrs["processing_level"] = "L2"
        l2.attrs["qc_summary_id"] = uuid.uuid4().hex

        self._publish_l2_result(site, l2, qc, resolved)
        messages.append(f"Exported {self._nc_path(site, 'L2').name}")
        return l2

    def _variable_metadata_payload(
        self,
        site: str,
        ds: xr.Dataset,
        qc: SiteQCConfig,
        resolved: SiteQCConfig,
    ) -> dict[str, Any]:
        range_checks = {}
        exclude_dates = {}
        absolute_corrections = {}
        dependency_checks = {}
        for variable, spec in resolved.variables.items():
            if spec.range_check is not None:
                site_spec = qc.variables.get(variable)
                source = (
                    "site"
                    if site_spec is not None and site_spec.range_check is not None
                    else "default"
                )
                range_checks[variable] = {
                    "lower": spec.range_check.lower,
                    "upper": spec.range_check.upper,
                    "source": source,
                }
            if spec.exclude_dates is not None:
                exclude_dates[variable] = _dump_windows(spec.exclude_dates)
            if spec.absolute is not None:
                absolute_corrections[variable] = _dump_windows(spec.absolute)
            if spec.dependency_check is not None:
                dependency_checks[variable] = list(spec.dependency_check)
        return {
            "site": site,
            "processing_level": ds.attrs.get("processing_level", "L2"),
            "time_step": int(ds.attrs.get("time_step", 30)),
            "time_coverage_start": ds.attrs.get("time_coverage_start"),
            "time_coverage_end": ds.attrs.get("time_coverage_end"),
            "n_records": ds.sizes["time"],
            "variables": variable_metadata(ds),
            "range_checks": range_checks,
            "exclude_dates": exclude_dates,
            "absolute_corrections": absolute_corrections,
            "qc_summary": {
                "dataset_id": ds.attrs["qc_summary_id"],
                "flag_codes": dict(QC_FLAG_CODES),
                "dependency_checks": dependency_checks,
                "checks": {
                    variable: [
                        check
                        for check in QC_FLAG_CODES
                        if check not in {"missing", "corrected"}
                        and getattr(spec, check, None) is not None
                    ]
                    for variable, spec in resolved.variables.items()
                },
            },
        }

    def _write_variable_metadata(
        self,
        site: str,
        ds: xr.Dataset,
        qc: SiteQCConfig,
        resolved: SiteQCConfig,
    ) -> None:
        path = self.processed_dir / f"{site}_L2_variables.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = self._variable_metadata_payload(site, ds, qc, resolved)
        temp_path = path.with_name(f"{path.stem}.{uuid.uuid4().hex}.tmp.json")
        try:
            temp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            with self._lock:
                temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)

    def _publish_l2_result(
        self,
        site: str,
        ds: xr.Dataset,
        qc: SiteQCConfig,
        resolved: SiteQCConfig,
    ) -> None:
        nc_path = self._nc_path(site, "L2")
        metadata_path = self.processed_dir / f"{site}_L2_variables.json"
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        nc_temp = nc_path.with_name(
            f"{nc_path.stem}.{uuid.uuid4().hex}.tmp{nc_path.suffix}"
        )
        metadata_temp = metadata_path.with_name(
            f"{metadata_path.stem}.{uuid.uuid4().hex}.tmp.json"
        )
        payload = self._variable_metadata_payload(site, ds, qc, resolved)
        try:
            spatial = [dim for dim in ("latitude", "longitude") if dim in ds.dims]
            netcdf_ds = ds.squeeze(spatial, drop=True) if spatial else ds
            netcdf_ds = netcdf_ds.drop_vars("crs", errors="ignore")
            netcdf_ds.attrs = {
                key: _netcdf_safe(value) for key, value in netcdf_ds.attrs.items()
            }
            for name in netcdf_ds.variables:
                if netcdf_ds[name].attrs:
                    netcdf_ds[name].attrs = {
                        key: _netcdf_safe(value)
                        for key, value in netcdf_ds[name].attrs.items()
                    }
            netcdf_ds.to_netcdf(nc_temp)
            metadata_temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            # Readers acquire the lock so they cannot observe a split publication.
            with self._lock:
                nc_temp.replace(nc_path)
                metadata_temp.replace(metadata_path)
        finally:
            nc_temp.unlink(missing_ok=True)
            metadata_temp.unlink(missing_ok=True)

    def prepare(self, site: str) -> None:
        """Synchronously build L1 and L2 from the operational L2 config."""
        self.ensure_metadata(site)
        print(f"Building L1 for {site} from {self._raw_dir(site)} ...")
        self.ensure_l1(site)
        print(f"Applying L2 QC for {site} ...")
        self._build_l2(site, config_dir=self._l2_config_dir())
        print(f"Wrote {self._nc_path(site, 'L1')} and {self._nc_path(site, 'L2')}")

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------
    def submit_run(self, site: str, level: str = "L2", mode: str = "build") -> str:
        if level != "L2":
            raise ValueError("This demo supports L2 runs only")
        if mode not in {"build", "update"}:
            raise ValueError(f"Unsupported run mode: {mode}")

        job_id = uuid.uuid4().hex
        job = {
            "job_id": job_id,
            "site": site,
            "level": level,
            "mode": mode,
            "status": "queued",
            "error": None,
            "log": [],
        }
        with self._lock:
            # One active job per site prevents overlapping QC over the same outputs.
            if any(
                job["site"] == site and job["status"] in {"queued", "running"}
                for job in self._jobs.values()
            ):
                raise ValueError(f"L2 run already in progress for {site}")
            self._jobs[job_id] = job

        thread = threading.Thread(target=self._run_job, args=(job_id,), daemon=True)
        thread.start()
        return job_id

    def _run_job(self, job_id: str) -> None:
        job = self._jobs[job_id]
        job["status"] = "running"
        job["log"].append(f"Starting L2 {job['mode']} for {job['site']}")
        try:
            dataset = self._build_l2(job["site"], log=job["log"])
            job["log"].append(f"L2 complete: {dataset.sizes['time']} records")
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001 - surface failures to the UI
            job["status"] = "failed"
            job["error"] = str(exc)
            job["log"].append(f"FAILED: {exc}")

    def job_status(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"Unknown job id: {job_id}")
        return {key: value for key, value in job.items() if key != "log"}

    def job_log(self, job_id: str) -> list[str]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"Unknown job id: {job_id}")
        return list(job["log"])

    # ------------------------------------------------------------------
    # Dataset access / export
    # ------------------------------------------------------------------
    def open_dataset(
        self,
        site: str,
        level: str,
        start: str | None = None,
        end: str | None = None,
    ) -> xr.Dataset:
        path = self._nc_path(site, level)
        if not path.exists():
            raise FileNotFoundError(
                f"{level} data not found for {site}: {path}. Run a build first."
            )
        with self._lock:
            with xr.open_dataset(path, cache=False) as dataset:
                loaded = dataset.load()
        if start is not None or end is not None:
            loaded = loaded.sel(time=slice(start, end))
        return loaded

    def export_nc(self, site: str, level: str, year: int) -> bytes:
        dataset = self.open_dataset(site, level)
        subset = annual_subset(dataset, site, level, year)
        return netcdf_bytes(subset)
