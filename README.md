# fluxui — Calperum L2 NiceGUI demo

A standalone proof of concept for browsing Calperum L2 flux data in a browser.
The processing step uses [fluxcore](https://github.com/imchugh/fluxcore) to
homogenise the raw TOA5 files and apply the L2 quality-control configuration.
The NiceGUI application displays the generated NetCDF data with ECharts.

This is a demo, not a production processing or deployment environment. It is
local-only: there is no login, git commit, review workflow or conflict warning.

## Layout

```text
gitclones/
├── fluxcore/                     # dependency, installed separately at pinned commit
├── TERN-EP_flux_data_pipeline/   # TERN adapter/task runner (hosted mode only)
├── site_configs/                 # imchugh/site_configs clone (versioned)
└── fluxui_test/                  # this package: code only, no data
    ├── pyproject.toml
    ├── prepare_l2.py         # convenience wrapper around the provider
    ├── fluxui/
    │   ├── __init__.py
    │   ├── __main__.py       # console entry point
    │   ├── app.py            # viewer orchestration and page wiring
    │   ├── chart.py          # pure chart/QC option builders
    │   ├── qc_summary.py     # applied QC validation and summary rows
    │   ├── types.py          # shared domain and UI protocol types
    │   ├── chart_interactions.py # ECharts/ZRender range-line behavior
    │   ├── range_chart.py    # custom NiceGUI EChart wrapper
    │   ├── range_chart.js    # browser-local range drag interactions
    │   ├── config_logic.py   # draft/config validation and mutation
    │   ├── controls.py       # left controls pane
    │   ├── config_pane.py    # bottom pane shell
    │   ├── config_editor.py  # bottom check editor behavior
    │   ├── range_editor.py   # range-check row rendering
    │   ├── exclusion_editor.py # date-exclusion row rendering
    │   ├── config_service.py # draft persistence and L2 job lifecycle
    │   ├── styles.py         # page-level CSS
    │   ├── provider.py       # FluxProvider Protocol
    │   ├── local_provider.py # fluxcore-backed local provider
    │   └── fixtures/
    │       └── Calperum.yml  # bundled site metadata, copied on first use
    └── tests/

~/fluxui-data/              # runtime data root: never committed
├── calperum/               # raw TOA5 files
├── processed/              # generated NetCDF
├── working/                # draft L2 configs (Apply & Run)
└── site_metadata/
    └── Calperum.yml
```

Data is deliberately outside every repository. Site configs are versioned in
their own clone and are resolved separately from the data root.

The UI talks only to `FluxProvider`. It does not import fluxcore processing
functions or TERN pipeline code.

### Standalone vs hosted

This demo is the **standalone** mode. `LocalProvider` calls fluxcore's public
API directly — `submit_run` runs L2 QC in a background thread inside the
provider, not through the pipeline.

`TERN-EP_flux_data_pipeline` is the TERN adapter and task runner (`run.py`
plus registered tasks such as L1/L2 builds). It is **not** used by this demo.
In a hosted deployment the pipeline would be the orchestration layer, and the
only change would be a pipeline-backed `FluxProvider` implementation; the
NiceGUI UI code would stay the same.

## Install

From `fluxui_test`:

ensure youre in a venv
```bash
python3 -m venv .venv
source .venv/bin/activate
```

install pinned fluxcore, then fluxui_demo
```bash
python -m pip install --upgrade pip
git -C ../fluxcore checkout 79e92af776d6f737c0085c10550b614b371a86d9
python -m pip install -e ../fluxcore
python -m pip install -e .
```

The editable fluxcore checkout is installed separately, so installing or
reinstalling `fluxui_demo` does not replace local fluxcore edits. If no local
checkout is available, install the pinned revision directly before installing
the project:

```bash
python -m pip install "git+https://github.com/imchugh/fluxcore.git@79e92af776d6f737c0085c10550b614b371a86d9"
python -m pip install -e .
```

Adjust the checkout path if `fluxcore` is not beside this directory.

## Data root

Three roots are resolved independently:

| Setting | Default |
| --- | --- |
| `FLUXUI_DATA_ROOT` | `fluxui_test/data` |
| `FLUXUI_CONFIG_ROOT` | `$FLUXUI_DATA_ROOT/site_configs` |
| `FLUXUI_METADATA_ROOT` | `$FLUXUI_DATA_ROOT/site_metadata` |

For the layout above:

```bash
export FLUXUI_DATA_ROOT=/Users/00103708/fluxui-data
export FLUXUI_CONFIG_ROOT=/Users/00103708/gitclones/site_configs
```

The data root must contain the raw inputs:

```text
fluxui-data/
├── calperum/Calperum_EC_TERNflux.dat
└── calperum/Calperum_soil_slow_soil2.dat
```

`processed/`, `working/` and `site_metadata/` are created automatically when
first needed — they do not have to exist beforehand.

The config root must contain:

```text
site_configs/operational/Calperum.yml
site_configs/operational/L2/Calperum.yml
```

The Calperum metadata file is **seeded automatically**: on first use the
provider copies the bundled fixture `fluxui/fixtures/Calperum.yml` into
`$FLUXUI_METADATA_ROOT/Calperum.yml` when the file is absent. Existing files
are never overwritten. Only Calperum has a bundled fixture; for any other
site, supply `$FLUXUI_METADATA_ROOT/<Site>.yml` yourself.

## Prepare the L2 data

These steps are here for demo purposes only, as the data must be prepared
before the UI can display it.

```bash
python prepare_l2.py
```

This builds L1 once, applies the L2 QC configuration, and writes into
`$FLUXUI_DATA_ROOT/processed/`:

```text
Calperum_L1.nc
Calperum_L2.nc
Calperum_L2_variables.json
```

Preparation only needs to be repeated when the raw data or configuration
changes.

## Run the viewer

```bash
fluxui
```

or:

```bash
python -m fluxui
```

Then open <http://localhost:8091/>.

For development, start the application in reload mode instead of the normal
`fluxui` command:

```bash
fluxui --reload
```

`python -m fluxui` is an equivalent normal-run option when the package is on
Python's module path, but it is not used with the reload flag. NiceGUI's
reloader does not reliably support `python -m` startup. Use plain `fluxui` for
normal demo/production runs, and `fluxui --reload` for development. The browser
reconnects after Python, CSS, or JavaScript source changes. The project's
`node_modules/` directory is excluded from reloads if it exists at startup,
and internal assets are not cached in reload mode so JavaScript changes reach
the browser.

The current viewer provides:

- single-variable time-series selection
- a single padded y-axis fitted to the selected L2 data and, when enabled,
  the displayed QC-flagged L1 values
- compact start/end date inputs with on-demand calendar pickers
- an optional rejected-value overlay from L1
- a QC-flag summary with the selected range's record count and a breakdown by
  applied check
- effective L2 checks with read-only fluxcore range defaults, editable
  site-specific range overrides, dependency-check sources with inherited
  defaults, editable absolute-correction and date-exclusion windows, and
  draggable green range-check bounds that can be toggled on and off; range
  checks, absolute corrections, and exclusion windows can be enabled or
  disabled independently
- draft saving and an L2 rebuild to apply check changes
- mouse-wheel zoom and a timeline slider

Other QC editing features, Revert and export remain future implementation
chunks.

Checks without an enabled setting are enabled by default. Disabling a check
retains its bounds and comments for later use; it takes effect when the L2
dataset is rebuilt. Other enabled checks can still flag the same records.
The working YAML stores a disabled range as `range_check_enabled: false` on
the variable and a disabled date or absolute-correction window as
`enabled: false` on that window. These are fluxui extensions, not fields
accepted by fluxcore's standalone YAML loader; use the fluxui provider to
process configurations containing them.

Absolute corrections are site-only: fluxcore defines no network-wide default
for them. Each window converts values to their absolute value, with inclusive
bounds and an optional comment. Corrections run before all checks, and corrected
records use the usable QC code rather than a flag.
`prepare_l2.py` still uses the operational configuration, not the UI draft.

The QC summary counts each record under its final recorded QC cause. If
multiple checks flag a record, a later check can overwrite an earlier cause;
the per-check counts are not counts of every matching check. Date-exclusion
windows share one QC code and are grouped in one row. Missing and other QC
flags are reported separately when present. Older datasets without recorded
applied-check details, or datasets whose metadata is invalid, show only the
total until L2 is rebuilt. A provider summary is invalid when its shape or
types are wrong, or when an applied check has no recorded flag code. Usable QC
codes come from the dataset's `flag_values`/`flag_meanings` attributes, falling
back to the recorded summary and then to the built-in defaults.

Per-check details come from the optional `AppliedQCSummaryProvider`
capability. A provider that implements only the original `FluxProvider`
contract still works; the summary then shows the total only.

## Tests

After installing the project, install the test dependencies and run the tests:

```bash
python -m pip install -e '.[test]'
python -m unittest discover -s tests
```

The tests cover the fake and local providers, viewer chart options, range-check
editing and date-exclusion editing without requiring real data.
GitHub Actions runs them on pull requests and pushes to any branch, using the
fluxcore commit pinned in the workflows.

## Lint

Install the development dependencies and run Ruff:

```bash
python -m pip install -e '.[dev]'
ruff check .
```

Install the JavaScript lint dependencies and run ESLint:

```bash
npm ci
npm run lint
```

GitHub Actions runs both lint checks on pull requests and pushes to any branch.

## Type checking

With the development dependencies installed, run:

```bash
python -m pyright
```

GitHub Actions runs this check on pull requests and pushes to any branch.
Pyright uses `pyrightconfig.json` to check `fluxui` and `tests` in standard mode
against Python 3.12. Its results can differ from Pylance because Pylance includes
additional type stubs. The configuration also supports an optional editable
`fluxcore` checkout in `../fluxcore`, as described in the installation
instructions.

## Troubleshooting

### Port 8091 is already in use

Change the `port` passed to `run()` in `fluxui/app.py`, then open that port.

### L2 data not found

Run `python prepare_l2.py` and confirm the files in
`$FLUXUI_DATA_ROOT/processed/`.

### No sites found

Set `FLUXUI_CONFIG_ROOT` to the `site_configs` clone (the folder containing
`operational/*.yml`).

### Pinned fluxcore install fails

Confirm GitHub access, then install the pinned commit directly:

```bash
python -m pip install "git+https://github.com/imchugh/fluxcore.git@79e92af776d6f737c0085c10550b614b371a86d9"
```
