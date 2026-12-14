# Code duplication report

Date: 2026-12-14

Scope: Python sources under `fluxui/` and `tests/`.

Method: function bodies were extracted with `ast` and compared with normalized
`difflib` similarity. The report focuses on duplication that can be removed
without changing behavior or weakening the provider boundary.

## Highest-value refactors

| Duplication | Evidence | Suggested single function |
|---|---|---|
| Absolute-correction and date-exclusion editors (implemented) | [render_absolute_rows](./fluxui/app.py#L2483) and [render_exclusion_rows](./fluxui/app.py#L2504) are now thin wrappers around [render_date_window_rows](./fluxui/app.py#L2332). Their previous bodies were about 86% similar. | `render_date_window_rows(...)` with label configuration and thin wrappers |
| Applied-window help text (implemented) | The former absolute and exclusion helpers are replaced by [applied_window_help](./fluxui/app.py#L102), which takes the shared per-type label configuration. | `applied_window_help(applied_windows, applied_metadata, labels)` |
| Window row state in the render loop | The exclusion state at [app.py:2569](./fluxui/app.py#L2569) and absolute state at [app.py:2588](./fluxui/app.py#L2588) repeat the same saved/draft/initial/applied/source calculation. | `window_row_state(variable, field, drafts, overrides, applied_map, labels)` |
| Current windows in comparison | [variable_settings_differ](./fluxui/app.py#L1914) repeats the draft-or-saved lookup for exclusions and absolutes. | `current_windows(variable, field, drafts, overrides)` |
| Applied metadata JSON reads | [applied_range_checks](./fluxui/local_provider.py#L448), [applied_exclude_dates](./fluxui/local_provider.py#L499), [applied_absolute_corrections](./fluxui/local_provider.py#L510), and [applied_qc_summary](./fluxui/local_provider.py#L521) all load `processed/<site>_L2_variables.json`. | `_read_applied_metadata(site) -> dict[str, Any] | None` with locking and payload validation |
| QC summary validation | [UI validation](./fluxui/app.py#L1295) and [LocalProvider validation](./fluxui/local_provider.py#L521) use nearly identical checks. | Shared `validate_applied_qc_summary(value)` in `provider.py`; the UI returns `None`, while the provider raises with the file path |
| NetCDF preparation | [export_netcdf](./fluxui/local_provider.py#L211) and [_publish_l2_result](./fluxui/local_provider.py#L785) both squeeze spatial dimensions, drop `crs`, and apply `_netcdf_safe` to attributes. | `_prepare_netcdf_dataset(ds) -> xr.Dataset` |
| Enabled-window parsing/filtering | [_load_ui_qc_config](./fluxui/local_provider.py#L48) repeats the exclusion/absolute switch-pop loop. [_enabled_qc_config](./fluxui/local_provider.py#L119) repeats the filter comprehension. | `_pop_window_enabled(variable, windows, label)` and `_filter_enabled_windows(windows, switches)` |

The date-window renderer was the biggest win. The two render functions were
about 160 lines each; replacing them with one generic function and thin wrappers
removed roughly 100 net lines in `fluxui/app.py`.

## Medium-value duplication

- **Range row state** is computed in three places:
  [effective_range_bounds](./fluxui/app.py#L567),
  [variable_settings_differ](./fluxui/app.py#L1914), and
  [render_range_row](./fluxui/app.py#L1977). Factor a `range_row_state(...)`
  helper returning bounds, default, source, `use_default`, enabled, and label.
  Keep `effective_range_bounds` as a thin wrapper.
- **Flagged-overlay logic** is repeated in
  [chart_data_bounds](./fluxui/app.py#L1084) and
  [build_chart_options](./fluxui/app.py#L1127): build subsets, get the flag
  variable, compute good codes, build the reject mask, reindex L1, and filter
  finite values. Factor `_flagged_l1_overlay(l1_sub, l2_sub, name, applied)`.
- **Stale-summary check** appears at
  [app.py:1141](./fluxui/app.py#L1141),
  [app.py:1358](./fluxui/app.py#L1358), and
  [app.py:2912](./fluxui/app.py#L2912). Factor
  `_fresh_applied_summary(l2, applied)`.
- **Config row scaffolding** repeats the same card style, label+help row, and
  empty-message row at
  [2052](./fluxui/app.py#L2052) and the shared
  [2344](./fluxui/app.py#L2344) / [2350](./fluxui/app.py#L2350) helpers. The
  date-window renderer now uses local `config_row()` and `row_label()` helpers;
  extract module-level equivalents for the range row and empty-window state.
- **Date parsing/normalization** overlaps in
  [datetime_local_input_value](./fluxui/app.py#L347),
  [_normalized_exclusion_bound](./fluxui/app.py#L360), and
  [_update_date_windows](./fluxui/app.py#L267). Factor
  `_parse_datetime_bound(value)`.
- **FakeProvider window metadata** repeats the same enabled-window
  comprehension and copy logic in
  [applied_exclude_dates](./fluxui/fake_provider.py#L70),
  [applied_absolute_corrections](./fluxui/fake_provider.py#L80), and
  [submit_run](./fluxui/fake_provider.py#L106). Factor
  `_enabled_window_payload(field)` and `_copy_applied_windows(mapping)`.
- **Variable metadata iteration** is duplicated between
  [app.variable_metadata](./fluxui/app.py#L196) and
  [LocalProvider.variable_metadata](./fluxui/local_provider.py#L261): both skip
  `_QCFlag`/`crs` and read `long_name`, `units`, and the flag variable. Factor a
  shared iterator for measurement variables. Also consider sharing the
  “good QC codes” logic, since LocalProvider hard-codes `0`/`10` while the UI
  derives usable codes from attributes, summary, or fallback.
- **Atomic JSON writes** are repeated in
  [_write_variable_metadata](./fluxui/local_provider.py#L767) and
  [_publish_l2_result](./fluxui/local_provider.py#L785). Factor
  `_write_json_atomically(path, payload)`.
- **Repeated chart state calls** appear at
  [app.py:2134](./fluxui/app.py#L2134),
  [2160](./fluxui/app.py#L2160),
  [2236](./fluxui/app.py#L2236),
  [2245](./fluxui/app.py#L2245),
  [2783](./fluxui/app.py#L2783),
  [2790](./fluxui/app.py#L2790), and
  [2836](./fluxui/app.py#L2836). Add local closures
  `current_graph_bounds(variable)` and `current_data_bounds(variable)` inside
  `run`.
- **Test setup** repeats `TemporaryDirectory` + `LocalProvider` construction
  27/26 times in [tests/test_provider.py](./tests/test_provider.py). A
  `make_local_provider(tmp)` helper would reduce noise, but this is low
  priority.

## What not to factor

- `FluxProvider` and `AppliedQCSummaryProvider` are intentional protocol seams.
- `FakeProvider` and `LocalProvider` sharing method names is contract
  implementation, not duplication.
- The range-drag, line-position, and visibility JavaScript functions share
  boilerplate but implement distinct behaviors. Merging them would couple
  unrelated chart logic.

## Recommended order

1. Generic date-window renderer — implemented as `render_date_window_rows`
   with thin absolute-correction and date-exclusion wrappers.
2. Applied-window help text — implemented as `applied_window_help`.
3. Shared applied-metadata reader and QC-summary validator.
4. `_prepare_netcdf_dataset`.
5. Range-state and flagged-overlay helpers.
6. Smaller helpers for row scaffolding, date parsing, and FakeProvider windows.
