import { axisBounds } from "./range_math.js";

export function syncRange(component) {
  if (!component.chart || !component.rangeBounds || component.dragging) return;
  const grid = component.chart
    .getModel()
    .getComponent("grid")
    .coordinateSystem.getRect();
  const lowerY = component.chart.convertToPixel(
    { yAxisIndex: 0 },
    component.rangeBounds.lower,
  );
  const upperY = component.chart.convertToPixel(
    { yAxisIndex: 0 },
    component.rangeBounds.upper,
  );
  component.chart.setOption({
    yAxis: axisBounds(
      component.rangeDataBounds,
      component.rangeBounds,
      component.rangeVisible,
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
    const group = displayList.find(
      (element) => element.parent?.id === name,
    )?.parent;
    if (!group) continue;
    groups[name] = group;
    component.rangeVisible ? group.show() : group.hide();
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
