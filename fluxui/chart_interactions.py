"""Browser-side ECharts and ZRender range-line interactions."""

from __future__ import annotations

import json
from typing import Any

from .theme import RANGE_GREEN


def _range_graphic_elements(variable: str) -> list[dict[str, Any]]:
    """Build draggable green lower/upper bound lines for the chart."""
    elements: list[dict[str, Any]] = []
    for bound_name, label in (("lower", "Lower bound"), ("upper", "Upper bound")):
        elements.append(
            {
                "id": f"range-{bound_name}",
                "type": "group",
                "draggable": "vertical",
                "left": 0,
                "top": "50%",
                "bounding": "raw",
                "cursor": "ns-resize",
                "z": 5,
                "tooltip": {"show": True, "formatter": label},
                "children": [
                    # An almost-transparent 12 px hit target keeps thin lines draggable.
                    {
                        "id": f"range-{bound_name}-hit",
                        "type": "rect",
                        "shape": {"x": 0, "y": -6, "width": 1, "height": 12},
                        "style": {"fill": "rgba(94, 140, 97, 0.001)"},
                        "z2": 20,
                    },
                    {
                        "id": f"range-{bound_name}-line",
                        "type": "line",
                        "shape": {"x1": 0, "y1": 0, "x2": 1, "y2": 0},
                        "style": {
                            "stroke": RANGE_GREEN,
                            "lineWidth": 1.5,
                            "lineDash": [6, 4],
                        },
                        "z2": 20,
                    },
                ],
                ":ondragstart": (
                    "function () { const chartId = this.__fluxuiRangeChartId; "
                    "if (chartId !== window.__fluxuiRangeChartId) return; "
                    "window.__fluxuiRangeDragging = true; "
                    "window.__fluxuiRangeCancelExpansion?.(); }"
                ),
                ":ondrag": (
                    "function (event) { const chartId = this.__fluxuiRangeChartId; "
                    "const chart = window.__fluxuiRangeChart; "
                    "if (chartId === window.__fluxuiRangeChartId && chart) { "
                    "window.__fluxuiRangeDragValue = Math.round("
                    "chart.convertFromPixel({yAxisIndex: 0}, this.y) "
                    "* 100) / 100; window.__fluxuiRangeExpand?.("
                    f"chart, '{bound_name}', this, "
                    "window.__fluxuiRangeDragValue, event.offsetY); } }"
                ),
                ":ondragend": (
                    "function () { const id = this.__fluxuiRangeChartId; "
                    "const chart = window.__fluxuiRangeChart; "
                    "if (id !== window.__fluxuiRangeChartId || !chart) return; "
                    "const value = Math.round("
                    "Number(chart.convertFromPixel({yAxisIndex: 0}, this.y)) "
                    "* 100) / 100; window.__fluxuiRangeDragValue = value; "
                    f"window.__fluxuiRangeBounds['{bound_name}'] = value; "
                    "window.__fluxuiRangeDragging = false; "
                    "window.__fluxuiRangeCancelExpansion?.(); "
                    f"if (id != null) getElement(id).$emit('range_drag', "
                    f"{{name: '{bound_name}', value: value, variable: "
                    f"{json.dumps(variable)}, chart_id: id}}); }}"
                ),
            }
        )
    return elements


def range_drag_javascript(
    chart_id: int,
    bounds: dict[str, float],
    data_bounds: tuple[float, float] | None,
    visible: bool = True,
) -> str:
    """Position the draggable range lines and keep them aligned on resize."""
    return f"""
    (() => {{
      const id = {chart_id};
      const lower = {float(bounds["lower"])};
      const upper = {float(bounds["upper"])};
      window.__fluxuiRangeInstallToken =
        (window.__fluxuiRangeInstallToken || 0) + 1;
      // Invalidate stale installers while retaining only the latest pre-mount edits.
      const installToken = window.__fluxuiRangeInstallToken;
      let attempts = 0;
      window.__fluxuiRangeCancelExpansion?.();
      window.__fluxuiRangeObserver?.disconnect();
      window.__fluxuiRangePending ||= {{}};
      const install = () => {{
        if (window.__fluxuiRangeInstallToken !== installToken) return;
        if (++attempts > 40) return;
        const comp = getElement(id);
        const html = getHtmlElement(id);
        if (!html || !comp?.chart) {{
          setTimeout(install, 50);
          return;
        }}
        if (window.__fluxuiRangeInstallToken !== installToken) return;
        const chart = comp.chart;
        const pending = window.__fluxuiRangePending[id] || {{}};
        const initialBounds = pending.bounds || {{lower: lower, upper: upper}};
        const initialDataBounds =
          pending.dataBounds !== undefined
            ? pending.dataBounds
            : {(
                f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
                if data_bounds is not None
                else "null"
            )};
        const initialVisible =
          pending.visible !== undefined ? pending.visible : {str(visible).lower()};
        window.__fluxuiRangeChart = chart;
        window.__fluxuiRangeChartId = id;
        window.__fluxuiRangeBounds = initialBounds;
        window.__fluxuiRangeDataBounds = initialDataBounds;
        window.__fluxuiRangeVisible = initialVisible;
        delete window.__fluxuiRangePending[id];
        window.__fluxuiRangeDragging = false;
        window.__fluxuiRangeGroups = {{}};
        window.__fluxuiRangeWidth = null;
        window.__fluxuiRangeExpansion = {{
          frame: null,
          timer: null,
          direction: null,
          lastUpdate: 0
        }};
        window.__fluxuiRangeCancelExpansion = () => {{
          const expansion = window.__fluxuiRangeExpansion;
          if (expansion.frame !== null) cancelAnimationFrame(expansion.frame);
          if (expansion.timer !== null) clearTimeout(expansion.timer);
          expansion.frame = null;
          expansion.timer = null;
          expansion.direction = null;
        }};
        window.__fluxuiRangeExpand = (
          activeChart, boundName, group, value, pointerY
        ) => {{
          if (activeChart !== chart) return;
          const state = window.__fluxuiRangeExpansion;
          state.boundName = boundName;
          state.group = group;
          state.value = value;
          state.pointerY = pointerY;
          if (state.frame !== null) return;
          window.__fluxuiRangeExpansion.frame = requestAnimationFrame(() => {{
            state.frame = null;
            const now = performance.now();
            // Cap edge-expansion redraws independently of pointer event frequency.
            if (now - state.lastUpdate < 100) return;
            const axis = chart.getOption().yAxis[0];
            let min = Number(axis.min);
            let max = Number(axis.max);
            if (!Number.isFinite(min) || !Number.isFinite(max)) return;
            const top = chart.convertToPixel({{yAxisIndex: 0}}, max);
            const bottom = chart.convertToPixel({{yAxisIndex: 0}}, min);
            const span = max - min;
            let anchorY = pointerY;
            if (pointerY < top) {{
              state.direction = 'upper';
              max += span * 0.01;
              anchorY = top;
            }} else if (pointerY > bottom) {{
              state.direction = 'lower';
              min -= span * 0.01;
              anchorY = bottom;
            }} else {{
              state.direction = null;
              if (state.timer !== null) {{
                clearTimeout(state.timer);
                state.timer = null;
              }}
              const pointerValue =
                min + ((bottom - pointerY) / (bottom - top)) * (max - min);
              window.__fluxuiRangeBounds[boundName] =
                Math.round(pointerValue * 100) / 100;
              chart.setOption({{
                graphic: [{{
                  elements: [{{
                    id: `range-${{boundName}}`,
                    top: pointerY
                  }}]
                }}]
              }});
              return;
            }}
            // Keep the dragged value at its pointer/edge pixel while the axis moves.
            const height = bottom - top;
            const newValue =
              min + ((bottom - anchorY) / height) * (max - min);
            window.__fluxuiRangeBounds[boundName] =
              Math.round(newValue * 100) / 100;
            window.__fluxuiRangeDragValue =
              window.__fluxuiRangeBounds[boundName];
            const yFor = rangeValue =>
              bottom - ((rangeValue - min) / (max - min)) * height;
            const draggedLine = `range-${{boundName}}`;
            const otherLine =
              boundName === 'lower' ? 'range-upper' : 'range-lower';
            const otherValue =
              boundName === 'lower'
                ? window.__fluxuiRangeBounds.upper
                : window.__fluxuiRangeBounds.lower;
            chart.setOption({{
              yAxis: {{min: min, max: max}},
              graphic: [{{
                elements: [
                  {{id: draggedLine, top: anchorY}},
                  {{id: otherLine, top: yFor(otherValue)}}
                ]
              }}]
            }});
            state.lastUpdate = now;
            if (
              state.timer === null
              && window.__fluxuiRangeDragging
              && state.direction !== null
            ) {{
              state.timer = setTimeout(() => {{
                state.timer = null;
                window.__fluxuiRangeExpand?.(
                  chart,
                  state.boundName,
                  state.group,
                  state.value,
                  state.pointerY
                );
              }}, 100);
            }}
          }});
        }};
        const syncVisibility = () => {{
          // Store rendered groups because option objects are replaced on merge.
          const zr = chart.getZr();
          if (!zr) return;
          const groups = window.__fluxuiRangeGroups;
          for (const name of ['range-lower', 'range-upper']) {{
            if (!groups[name]) {{
              groups[name] = zr.storage.getDisplayList().find(
                element => element.parent?.id === name
              )?.parent;
            }}
            const group = groups[name];
            if (group) {{
              group.__fluxuiRangeChartId = id;
              window.__fluxuiRangeVisible ? group.show() : group.hide();
            }}
          }}
        }};
        const apply = () => {{
          if (window.__fluxuiRangeDragging) return;
          if (window.__fluxuiRangeChart !== chart || chart.isDisposed()) return;
          const bounds = window.__fluxuiRangeBounds;
          const yLower = chart.convertToPixel({{yAxisIndex: 0}}, bounds.lower);
          const yUpper = chart.convertToPixel({{yAxisIndex: 0}}, bounds.upper);
          const grid = chart.getModel()
            .getComponent('grid')
            .coordinateSystem
            .getRect();
          const zr = chart.getZr();
          if (!zr) return;
          const displayList = zr.storage.getDisplayList();
          const groupY = name => displayList.find(
            element => element.parent?.id === name
          )?.parent?.y;
          if (
            Math.abs(groupY('range-lower') - yLower) < 0.01
            && Math.abs(groupY('range-upper') - yUpper) < 0.01
            && window.__fluxuiRangeWidth === grid.width
          ) return;
          // Graphics are sized to the grid, not the full canvas or a magic width.
          window.__fluxuiRangeWidth = grid.width;
          chart.setOption({{
            graphic: [{{
              elements: [
                {{
                  id: 'range-lower',
                  left: grid.x,
                  top: yLower,
                  children: [
                    {{
                      id: 'range-lower-hit',
                      shape: {{width: grid.width}}
                    }},
                    {{
                      id: 'range-lower-line',
                      shape: {{x2: grid.width}}
                    }}
                  ],
                  invisible: !window.__fluxuiRangeVisible
                }},
                {{
                  id: 'range-upper',
                  left: grid.x,
                  top: yUpper,
                  children: [
                    {{
                      id: 'range-upper-hit',
                      shape: {{width: grid.width}}
                    }},
                    {{
                      id: 'range-upper-line',
                      shape: {{x2: grid.width}}
                    }}
                  ],
                  invisible: !window.__fluxuiRangeVisible
                }}
              ]
            }}]
          }});
          syncVisibility();
        }};
        chart.on('finished', () => {{
          apply();
          syncVisibility();
        }});
        apply();
        syncVisibility();
        window.__fluxuiRangeObserver?.disconnect();
        window.__fluxuiRangeObserver = new ResizeObserver(apply);
        window.__fluxuiRangeObserver.observe(comp.$el);
      }};
      install();
    }})();
    """


def range_line_position_javascript(
    chart_id: int,
    bound_name: str,
    value: float,
    bounds: dict[str, float],
    data_bounds: tuple[float, float] | None = None,
    visible: bool = True,
) -> str:
    """Place one range line without rebuilding the chart series."""
    if bound_name not in {"lower", "upper"}:
        raise ValueError(f"Unsupported range bound: {bound_name}")
    return f"""
    (() => {{
      window.__fluxuiRangePending ||= {{}};
      const pending = window.__fluxuiRangePending[{chart_id}] || {{}};
      pending.bounds = {{
        lower: {float(bounds["lower"])},
        upper: {float(bounds["upper"])}
      }};
      pending.dataBounds = {(
          f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
          if data_bounds is not None
          else "window.__fluxuiRangeDataBounds || null"
      )};
      pending.visible = {str(visible).lower()};
      window.__fluxuiRangePending[{chart_id}] = pending;
      const comp = getElement({chart_id});
      const chart = comp?.chart;
      if (!chart || window.__fluxuiRangeChart !== chart) return;
      delete window.__fluxuiRangePending[{chart_id}];
      const value = {float(value)};
      window.__fluxuiRangeBounds['{bound_name}'] = value;
      window.__fluxuiRangeBounds.lower = {float(bounds["lower"])};
      window.__fluxuiRangeBounds.upper = {float(bounds["upper"])};
      const dataBounds = {(
          f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
          if data_bounds is not None
          else "window.__fluxuiRangeDataBounds"
      )};
      const values = [
        ...(dataBounds || []),
        ...({str(visible).lower()} ? [
          window.__fluxuiRangeBounds.lower,
          window.__fluxuiRangeBounds.upper
        ] : [])
      ];
      if (values.length === 0) {{
        chart.setOption({{yAxis: {{min: null, max: null}}}});
      }} else {{
        const dataMin = Math.min(...values);
        const dataMax = Math.max(...values);
        let padding = (dataMax - dataMin) * 0.05;
        if (padding === 0) padding = Math.max(Math.abs(dataMin) * 0.05, 1);
        chart.setOption({{
          yAxis: {{
            min: dataMin - padding,
            max: dataMax + padding
          }}
        }});
      }}
    }})();
    """


def range_visibility_javascript(
    chart_id: int,
    visible: bool,
    data_bounds: tuple[float, float] | None,
    range_bounds: dict[str, float] | None,
) -> str:
    """Show or hide both range lines without changing the plotted data."""
    serialized_range = (
        json.dumps(range_bounds) if range_bounds is not None else "null"
    )
    all_bounds = list(data_bounds or ())
    if visible and range_bounds is not None:
        all_bounds.extend((range_bounds["lower"], range_bounds["upper"]))
    axis_option = "{min: null, max: null}"
    if all_bounds:
        data_min = min(all_bounds)
        data_max = max(all_bounds)
        padding = (data_max - data_min) * 0.05
        if padding == 0:
            padding = max(abs(data_min) * 0.05, 1.0)
        axis_option = (
            f"{{min: {float(data_min - padding)}, "
            f"max: {float(data_max + padding)}}}"
        )
    return f"""
    (() => {{
      window.__fluxuiRangePending ||= {{}};
      const pending = window.__fluxuiRangePending[{chart_id}] || {{}};
      pending.visible = {str(visible).lower()};
      pending.dataBounds = {(
          f"[{float(data_bounds[0])}, {float(data_bounds[1])}]"
          if data_bounds is not None
          else "null"
      )};
      if ({serialized_range}) {{
        pending.bounds = {serialized_range};
      }}
      window.__fluxuiRangePending[{chart_id}] = pending;
      const chart = getElement({chart_id})?.chart;
      if (!chart || window.__fluxuiRangeChart !== chart) return;
      delete window.__fluxuiRangePending[{chart_id}];
      window.__fluxuiRangeVisible = {str(visible).lower()};
      chart.setOption({{yAxis: {axis_option}}});
      for (const group of Object.values(window.__fluxuiRangeGroups || {{}})) {{
        window.__fluxuiRangeVisible ? group.show() : group.hide();
      }}
    }})();
    """
