# Code duplication report

Date: 2026-12-14

Scope: Python sources under `fluxui/` and `tests/`.

Method: function bodies were extracted with `ast` and compared with normalized
`difflib` similarity. The report focuses on duplication that can be removed
without changing behavior or weakening the provider boundary.

## Highest-value refactors

| Duplication | Evidence | Suggested single function |
|---|---|---|
| Absolute-correction and date-exclusion editors (implemented) | [render_date_window_rows](./fluxui/app.py#L2388) now renders both window types directly at [app.py:2664](./fluxui/app.py#L2664) and [app.py:2678](./fluxui/app.py#L2678); the former 86%-similar wrappers were removed. | `render_date_window_rows(...)` with applied metadata, help text, and label configuration |
| Applied-window help text (implemented) | The former absolute and exclusion helpers are replaced by [applied_window_help](./fluxui/app.py#L117), which takes the shared per-type label configuration. | `applied_window_help(applied_windows, applied_metadata, labels)` |
| Window row state in the render loop (implemented) | The render loop now calls [date_window_row_state](./fluxui/app.py#L174) for both window types at [app.py:2587](./fluxui/app.py#L2587) and [app.py:2595](./fluxui/app.py#L2595). | `date_window_row_state(variable, field, drafts, overrides, applied_map, labels)` |
| Current windows in comparison (implemented) | [variable_settings_differ](./fluxui/app.py#L1979) now uses [current_date_windows](./fluxui/app.py#L162) for exclusions and absolute corrections. | `current_date_windows(variable, field, drafts, overrides)` |
| Saved date-window lookup (implemented) | [current_date_windows](./fluxui/app.py#L162) and [date_window_row_state](./fluxui/app.py#L174) now share [saved_date_windows](./fluxui/app.py#L154). | `saved_date_windows(variable, field, overrides)` |
| Applied metadata JSON reads (implemented) | [applied_range_checks](./fluxui/local_provider.py#L486), [applied_exclude_dates](./fluxui/local_provider.py#L535), [applied_absolute_corrections](./fluxui/local_provider.py#L544), and [applied_qc_summary](./fluxui/local_provider.py#L553) now use [_read_applied_metadata](./fluxui/local_provider.py#L476). | `_read_applied_metadata(site) -> dict[str, Any] | None` with locking and payload validation |
| Date-window payload dumping (implemented) | [LocalProvider._variable_metadata_payload](./fluxui/local_provider.py#L737) now uses [_dump_windows](./fluxui/local_provider.py#L279) for exclusion and absolute windows. | `_dump_windows(windows)` |
| QC summary validation | [UI validation](./fluxui/app.py#L1360) and [LocalProvider validation](./fluxui/local_provider.py#L553) use nearly identical checks. | Shared `validate_applied_qc_summary(value)` in `provider.py`; the UI returns `None`, while the provider raises with the file path |
| NetCDF preparation | [export_netcdf](./fluxui/local_provider.py#L229) and [_publish_l2_result](./fluxui/local_provider.py#L808) both squeeze spatial dimensions, drop `crs`, and apply `_netcdf_safe` to attributes. | `_prepare_netcdf_dataset(ds) -> xr.Dataset` |
| Enabled-window parsing/filtering (implemented) | [_load_ui_qc_config](./fluxui/local_provider.py#L85) now uses [_pop_window_enabled](./fluxui/local_provider.py#L48) for both exclusions and absolute corrections, and [_enabled_qc_config](./fluxui/local_provider.py#L135) uses [_filter_enabled_windows](./fluxui/local_provider.py#L66) for both window types. | `_pop_window_enabled(variable, windows, label)` and `_filter_enabled_windows(windows, switches)` |

The date-window renderer was the biggest win. The two render functions were
about 160 lines each; replacing them with one generic function removed roughly
100 net lines in `fluxui/app.py`. The final render-wrapper cleanup removed the
remaining duplicate call scaffolding.

## Medium-value duplication

- **Range row state** is computed in three places:
  [effective_range_bounds](./fluxui/app.py#L632),
  [variable_settings_differ](./fluxui/app.py#L1979), and
  [render_range_row](./fluxui/app.py#L2033). Factor a `range_row_state(...)`
  helper returning bounds, default, source, `use_default`, enabled, and label.
  Keep `effective_range_bounds` as a thin wrapper.
- **Flagged-overlay logic** is repeated in
  [chart_data_bounds](./fluxui/app.py#L1149) and
  [build_chart_options](./fluxui/app.py#L1192): build subsets, get the flag
  variable, compute good codes, build the reject mask, reindex L1, and filter
  finite values. Factor `_flagged_l1_overlay(l1_sub, l2_sub, name, applied)`.
- **Stale-summary check** appears at
  [app.py:1206](./fluxui/app.py#L1206),
  [app.py:1423](./fluxui/app.py#L1423), and
  [app.py:2920](./fluxui/app.py#L2920). Factor
  `_fresh_applied_summary(l2, applied)`.
- **Config row scaffolding** repeats the same card style, label+help row, and
  empty-message row at
  [2108](./fluxui/app.py#L2108) and the shared
  [2404](./fluxui/app.py#L2404) / [2410](./fluxui/app.py#L2410) helpers. The
  date-window renderer now uses local `config_row()` and `row_label()` helpers;
  extract module-level equivalents for the range row and empty-window state.
- **Date parsing/normalization** overlaps in
  [datetime_local_input_value](./fluxui/app.py#L412),
  [_normalized_date_window_bound](./fluxui/app.py#L425), and
  [_update_date_windows](./fluxui/app.py#L332). Factor
  `_parse_datetime_bound(value)`.
- **FakeProvider window metadata** repeats the same enabled-window
  comprehension and copy logic in
  [applied_exclude_dates](./fluxui/fake_provider.py#L70),
  [applied_absolute_corrections](./fluxui/fake_provider.py#L80), and
  [submit_run](./fluxui/fake_provider.py#L106). Factor
  `_enabled_window_payload(field)` and `_copy_applied_windows(mapping)`.
- **Variable metadata iteration** is duplicated between
  [app.variable_metadata](./fluxui/app.py#L261) and
  [LocalProvider.variable_metadata](./fluxui/local_provider.py#L285): both skip
  `_QCFlag`/`crs` and read `long_name`, `units`, and the flag variable. Factor a
  shared iterator for measurement variables. Also consider sharing the
  “good QC codes” logic, since LocalProvider hard-codes `0`/`10` while the UI
  derives usable codes from attributes, summary, or fallback.
- **Atomic JSON writes** are repeated in
  [_write_variable_metadata](./fluxui/local_provider.py#L790) and
  [_publish_l2_result](./fluxui/local_provider.py#L808). Factor
  `_write_json_atomically(path, payload)`.
- **Repeated chart state calls** appear at
  [app.py:2190](./fluxui/app.py#L2190),
  [2216](./fluxui/app.py#L2216),
  [2292](./fluxui/app.py#L2292),
  [2301](./fluxui/app.py#L2301),
  [2791](./fluxui/app.py#L2791),
  [2798](./fluxui/app.py#L2798), and
  [2844](./fluxui/app.py#L2844). Add local closures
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
   with direct absolute-correction and date-exclusion calls.
2. Applied-window help text — implemented as `applied_window_help`.
3. Window row state and current-window lookup — implemented as
   `date_window_row_state`, `current_date_windows`, and `saved_date_windows`.
4. Shared applied-metadata reader — implemented as `_read_applied_metadata`;
   the shared QC-summary validator remains.
5. Shared date-window payload dumping — implemented as `_dump_windows`.
6. `_prepare_netcdf_dataset`.
7. Range-state and flagged-overlay helpers.
8. Smaller helpers for row scaffolding, date parsing, and FakeProvider windows.
