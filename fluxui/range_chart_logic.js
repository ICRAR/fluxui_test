import { axisBounds } from "./range_math.js";
import {
  expandAxisAtPixel,
  pixelAtValue,
  valueAtPixel,
} from "./range_math.js";

export function syncRange(component, overrides = {}) {
  const rangeBounds = overrides.rangeBounds ?? component.rangeBounds;
  const rangeDataBounds =
    overrides.rangeDataBounds ?? component.rangeDataBounds;
  const rangeVisible = overrides.rangeVisible ?? component.rangeVisible;
  if (!component.chart || !rangeBounds || component.dragging) return;
  const grid = component.chart
    .getModel()
    .getComponent("grid")
    .coordinateSystem.getRect();
  const lowerY = component.chart.convertToPixel(
    { yAxisIndex: 0 },
    rangeBounds.lower,
  );
  const upperY = component.chart.convertToPixel(
    { yAxisIndex: 0 },
    rangeBounds.upper,
  );
  component.chart.setOption({
    yAxis: axisBounds(
      rangeDataBounds,
      rangeBounds,
      rangeVisible,
    ),
    graphic: [
      {
        elements: [
          rangeElement("lower", grid, lowerY),
          rangeElement("upper", grid, upperY),
        ],
      },
    ],
  });
  const groups = {};
  const displayList = component.chart.getZr().storage.getDisplayList();
  for (const name of ["range-lower", "range-upper"]) {
    const group =
      displayList.find((element) => element.parent?.id === name)?.parent ||
      component.rangeGroups?.[name];
    if (!group) continue;
    groups[name] = group;
    rangeVisible ? group.show() : group.hide();
    group.ondragstart = () => {
      if (!component.rangeBounds) return;
      component.dragging = true;
      component.cancelExpansion();
    };
    group.ondrag = (event) => component.onRangeDrag(group, event);
    group.ondragend = () => component.finishRangeDrag(group, name);
  }
  component.rangeGroups = groups;
}

export function finishRangeDrag(component, group, groupName) {
  if (!component.chart || !component.rangeBounds) return;
  component.dragging = false;
  component.cancelExpansion();
  const boundName = groupName === "range-lower" ? "lower" : "upper";
  const value =
    Math.round(
      component.chart.convertFromPixel({ yAxisIndex: 0 }, group.y) * 100,
    ) / 100;
  component.rangeBounds[boundName] = value;
  component.$emit("rangeDrag", {
    name: boundName,
    value,
    variable: component.rangeVariable,
    chartId: component.chartId,
  });
}

export function onRangeDrag(component, group, event) {
  if (!component.chart || !component.rangeBounds) return;
  const boundName = group.id === "range-lower" ? "lower" : "upper";
  component.draggedBound = boundName;
  component.pointerY = event.offsetY;
  component.dragValue =
    Math.round(
      component.chart.convertFromPixel({ yAxisIndex: 0 }, group.y) * 100,
    ) / 100;
  component.expandAtEdge(group, boundName);
}

export function expandAtEdge(
  component,
  group,
  boundName,
  requestFrame = requestAnimationFrame,
  schedule = setTimeout,
) {
  cancelAnimationFrame(component.expansionFrame);
  component.expansionFrame = requestFrame(() => {
    if (!component.dragging || !component.chart) return;
    const now = performance.now();
    if (now - (component.lastExpansion || 0) < 100) return;
    const axis = component.chart.getOption().yAxis[0];
    let min = Number(axis.min);
    let max = Number(axis.max);
    const top = component.chart.convertToPixel({ yAxisIndex: 0 }, max);
    const bottom = component.chart.convertToPixel({ yAxisIndex: 0 }, min);
    const expansion = expandAxisAtPixel(
      min,
      max,
      top,
      bottom,
      component.pointerY,
    );
    min = expansion.min;
    max = expansion.max;
    const anchorY = expansion.anchorY;
    if (expansion.direction === null) {
      cancelExpansionTimer(component);
      const pointerValue = valueAtPixel(
        min,
        max,
        top,
        bottom,
        component.pointerY,
      );
      component.rangeBounds[boundName] =
        Math.round(pointerValue * 100) / 100;
      component.chart.setOption({
        graphic: [
          {
            elements: [
              { id: `range-${boundName}`, top: component.pointerY },
            ],
          },
        ],
      });
      return;
    }

    const value = valueAtPixel(min, max, top, bottom, anchorY);
    component.rangeBounds[boundName] = Math.round(value * 100) / 100;
    const otherName = boundName === "lower" ? "upper" : "lower";
    const otherY = pixelAtValue(
      min,
      max,
      top,
      bottom,
      component.rangeBounds[otherName],
    );
    component.chart.setOption({
      yAxis: { min, max },
      graphic: [
        {
          elements: [
            { id: `range-${boundName}`, top: anchorY },
            { id: `range-${otherName}`, top: otherY },
          ],
        },
      ],
    });
    component.lastExpansion = now;
    if (expansion.direction && !component.expansionTimer) {
      component.expansionTimer = schedule(() => {
        component.expansionTimer = null;
        expandAtEdge(component, group, boundName, requestFrame, schedule);
      }, 100);
    }
  });
}

export function cancelExpansionTimer(component) {
  if (component.expansionTimer) clearTimeout(component.expansionTimer);
  component.expansionTimer = null;
}

export function cancelExpansion(component) {
  cancelAnimationFrame(component.expansionFrame);
  component.expansionFrame = null;
  cancelExpansionTimer(component);
}

function rangeElement(name, grid, y) {
  return {
    id: `range-${name}`,
    left: grid.x,
    top: y,
    children: [
      { id: `range-${name}-hit`, shape: { width: grid.width } },
      { id: `range-${name}-line`, shape: { x2: grid.width } },
    ],
  };
}
