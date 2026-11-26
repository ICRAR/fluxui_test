# fluxui — Calperum L2 NiceGUI demo

A standalone proof of concept for browsing Calperum L2 flux data in a browser.
The processing step uses [fluxcore](https://github.com/OzFlux/fluxcore) to
homogenise the raw TOA5 files and apply the L2 quality-control configuration.
The NiceGUI application displays the generated NetCDF data with ECharts.

This is a demo, not a production processing or deployment environment. It is
local-only: there is no login, git commit, review workflow or conflict warning.

## Layout

```text
gitclones/
├── fluxcore/                 # dependency, installed editable
├── site_configs/             # imchugh/site_configs clone (versioned)
└── fluxui_test/             # this package: code only, no data
    ├── pyproject.toml
    ├── prepare_l2.py         # convenience wrapper around the provider
    ├── fluxui/
    │   ├── __init__.py
    │   ├── __main__.py       # console entry point
    │   ├── app.py            # UI only
    │   ├── provider.py       # FluxProvider Protocol
    │   └── local_provider.py # fluxcore-backed local provider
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

## Install

From `fluxui_test`:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ../fluxcore
python -m pip install -e .
```

If the `fluxcore` checkout is not beside this directory, install it from its
actual path instead.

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

The data root must contain:

```text
fluxui-data/
├── calperum/Calperum_EC_TERNflux.dat
├── calperum/Calperum_soil_slow_soil2.dat
├── processed/
└── site_metadata/Calperum.yml
```

The config root must contain:

```text
site_configs/operational/Calperum.yml
site_configs/operational/L2/Calperum.yml
```

## Prepare the L2 data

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

The current viewer provides:

- multi-variable time-series selection
- a single padded y-axis fitted to the selected L2 data
- compact start/end date inputs with on-demand calendar pickers
- an optional rejected-value overlay from L1
- a QC-flag summary for the selected date range
- mouse-wheel zoom and a timeline slider

The QC editor, Apply & Run, Save/Revert, graph-assisted editing and export
are the next implementation chunks; the provider interface and package
structure are already in place for them.

## Tests

```bash
python -m unittest discover -s tests
```

Tests run against a fake provider and do not need real data.

## Lint

Install the development dependencies and run Ruff:

```bash
python -m pip install -e '.[dev]'
ruff check .
```

GitHub Actions runs the same lint checks on pull requests and pushes to any branch.
Existing lint findings are being addressed separately.

## Troubleshooting

### Port 8091 is already in use

Change the `port` passed to `run()` in `fluxui/app.py`, then open that port.

### L2 data not found

Run `python prepare_l2.py` and confirm the files in
`$FLUXUI_DATA_ROOT/processed/`.

### No sites found

Set `FLUXUI_CONFIG_ROOT` to the `site_configs` clone (the folder containing
`operational/*.yml`).

### Dependency installation cannot find `../fluxcore`

Place the `fluxcore` checkout beside `fluxui_test`, or install it from its
actual path before installing `fluxui`.
