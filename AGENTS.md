# Project guidance

## Architecture

- This is a standalone NiceGUI viewer for fluxcore L2 quality control. The UI
  in `fluxui/app.py` uses the `FluxProvider` protocol in `fluxui/provider.py`;
  keep fluxcore and filesystem processing in `LocalProvider`, not the UI.
- When changing the provider contract, keep `LocalProvider`, `FakeProvider`,
  callers, and tests consistent. L2 runs are background jobs in the local
  provider, not pipeline tasks.
- Python 3.12 is the minimum supported version. See `README.md` for setup and
  application usage.

## Configuration and data

- `FLUXUI_DATA_ROOT` defaults to `data/` in this repository;
  `FLUXUI_CONFIG_ROOT` and `FLUXUI_METADATA_ROOT` default to `site_configs/`
  and `site_metadata/` within that data root. The config root's
  `operational/<site>.yml` supplies L1 configuration and the site list;
  `operational/L2/<site>.yml` supplies operational L2 configuration.
- Each root is resolved independently: an explicit `LocalProvider` argument
  takes precedence over its matching environment variable, then the config and
  metadata roots default beneath the data root. Setting only `data_root` does
  not override inherited `FLUXUI_CONFIG_ROOT` or `FLUXUI_METADATA_ROOT`;
  tests using temporary roots should clear inherited overrides or pass all
  three roots explicitly.
- UI L2 check edits are saved to `working/L2/<site>.yml` under the data root.
  An existing working file takes precedence over the operational L2 file for
  UI builds; it is not continuously merged with changes to the operational
  file. Save Draft does not rebuild data; Save & Apply saves and submits an L2
  build. Neither button writes the operational configuration.
- `prepare_l2.py` deliberately builds from the operational L2 configuration,
  even when a working draft exists. Built datasets and applied-range metadata
  are written under the data root's `processed/` directory. Do not commit raw
  data, generated NetCDF files, working drafts, or local site configurations.
- Keep saved draft checks distinct from checks recorded for the currently built
  dataset. Date-exclusion and absolute-correction window bounds are inclusive,
  and either bound may be omitted. Absolute corrections have no fluxcore
  default, run before linear/wind-direction corrections and all checks, and
  mark corrected records with a usable QC code. Resetting a range override
  removes only the site-specific range check; preserve unrelated checks and
  YAML comments when saving.

## Data and chart invariants

- Viewer date ranges include the selected end date and exclude the following
  midnight. Annual NetCDF exports select only records in the requested calendar
  year and raise `ValueError` when there are none.
- QC codes 0 and 10 are usable. The flagged L1 overlay is aligned to L2 by
  timestamp; only finite displayed overlay values and finite L2 values affect
  the y-axis limits.
- Chart options use `TypedDict` types in `fluxui/app.py`. Pass a plain
  `dict(options)` to NiceGUI's `ui.echart` to satisfy its dictionary interface.

## Validation

Install the pinned fluxcore checkout separately, then install this project's
test and development extras. Installing the project does not replace the
editable fluxcore checkout. The test suite uses synthetic data:

```bash
git -C ../fluxcore checkout 79e92af776d6f737c0085c10550b614b371a86d9
python -m pip install -e ../fluxcore
python -m pip install -e '.[test,dev]'
python -m unittest discover -s tests
ruff check .
python -m pyright
```

Use focused unittest discovery when appropriate. `pyrightconfig.json` is the
authoritative Pyright configuration: it checks `fluxui` and `tests` in standard
mode targeting Python 3.12. A `pyrightconfig.json` takes precedence over
`[tool.pyright]` in `pyproject.toml`.
