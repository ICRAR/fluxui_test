# Project guidance

## Architecture

- This is a standalone NiceGUI viewer for fluxcore L2 quality control.
  `fluxui/app.py` orchestrates the page and wires it to the `FluxProvider`
  protocol. Use the module boundaries rather than returning to `app.py`:
  `chart.py` builds serializable options, `qc_summary.py` summarizes applied
  QC, `range_chart.py` and `range_chart.js` own the browser chart component,
  `config_editor.py` composes `range_editor.py` and `exclusion_editor.py`, and
  `config_service.py` owns draft persistence and L2 job orchestration. Keep
  fluxcore and filesystem processing in `local_provider.py`, not the UI.
- When changing the provider contract, keep `LocalProvider`, `FakeProvider`,
  callers, and tests consistent. L2 runs are background jobs in the local
  provider, not pipeline tasks.
- Keep `fluxui/theme.py` as the single source of theme color values.
  `styles.py` converts those values to CSS custom properties and combines them
  with `viewer.css`; put selectors and layout in CSS and use semantic classes
  from Python. Do not duplicate theme hex values in CSS or `.style(...)`.
- NiceGUI registers only the custom component JavaScript named by
  `RangeChart`; keep `range_chart.js` self-contained. Its old helper modules are
  still directly imported by Node tests and must not become browser imports
  unless NiceGUI resource registration is added.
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
- Chart options use `TypedDict` types in `fluxui/chart.py`. `RangeChart`
  receives a plain `dict(options)` and should preserve dataZoom state during
  bound-only updates by calling `update_range()` instead of rebuilding the
  chart.

## Validation

Install the pinned fluxcore checkout separately, then install this project's
test and development extras. Installing the project does not replace the
editable fluxcore checkout. The test suite uses synthetic data:

```bash
git -C ../fluxcore checkout 79e92af776d6f737c0085c10550b614b371a86d9
python -m pip install -e ../fluxcore
python -m pip install -e '.[test,dev]'
python -m unittest discover -s tests -q
ruff check .
pyright --pythonpath .venv/bin/python
```

Use focused unittest discovery when appropriate. `pyrightconfig.json` is the
authoritative Pyright configuration: it checks `fluxui` and `tests` in standard
mode targeting Python 3.12. A `pyrightconfig.json` takes precedence over
`[tool.pyright]` in `pyproject.toml`.
- For browser or component changes, run the app from the project root and
  verify the Network/Console in a fresh page. Custom-component 404s and a blank
  `#app` are a useful signal of an unserved relative JavaScript import.
