import { echarts, loadEchartsGL } from "nicegui-echart";

function formatAxisValue(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "";
  return number === 0 ? "0" : Number(number.toFixed(2)).toString();
}

function axisBounds(dataBounds, rangeBounds, visible) {
  const bounds = [rangeBounds?.lower, rangeBounds?.upper];
  const values = [...(dataBounds || []), ...(visible ? bounds : [])].filter(
    Number.isFinite,
  );
  if (!values.length) return { min: null, max: null };

  const min = Math.min(...values);
  const max = Math.max(...values);
  let padding = (max - min) * 0.05;
  if (padding === 0) padding = Math.max(Math.abs(min) * 0.05, 1);
  return { min: min - padding, max: max + padding };
}

function valueAtPixel(min, max, top, bottom, pixel) {
  return min + ((bottom - pixel) / (bottom - top)) * (max - min);
}

function pixelAtValue(min, max, top, bottom, value) {
  return bottom - ((value - min) / (max - min)) * (bottom - top);
}

function expandAxisAtPixel(
  min,
  max,
  top,
  bottom,
  pointerY,
  step = 0.01,
) {
  const span = max - min;
  if (pointerY < top) {
    return {
      min,
      max: max + span * step,
      anchorY: top,
      direction: "upper",
    };
  }
  if (pointerY > bottom) {
    return {
      min: min - span * step,
      max,
      anchorY: bottom,
      direction: "lower",
    };
  }
  return { min, max, anchorY: pointerY, direction: null };
}

function syncRange(component, overrides = {}) {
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

function finishRangeDrag(component, group, groupName) {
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

function onRangeDrag(component, group, event) {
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

function expandAtEdge(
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

function cancelExpansionTimer(component) {
  if (component.expansionTimer) clearTimeout(component.expansionTimer);
  component.expansionTimer = null;
}

function cancelExpansion(component) {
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

const DATA_KEYS = new Set([
  "data",
  "source",
  "nodes",
  "links",
  "edges",
  "categories",
  "indicator",
  "regions",
  "nameMap",
  "selected",
  "selectedMap",
  "geoCoord",
]);

export default {
  template: "<div></div>",
  props: {
    options: Object,
    enable3d: Boolean,
    renderer: String,
    theme: String,
    rangeBounds: Object,
    rangeDataBounds: Array,
    rangeVisible: Boolean,
    rangeVariable: String,
    chartId: Number,
  },
  async mounted() {
    await new Promise((resolve) => setTimeout(resolve, 0));
    if (this.enable3d) await loadEchartsGL();

    this.chart = echarts.init(this.$el, null, { renderer: this.renderer });
    this.chart.on("click", (event) => this.$emit("componentClick", event));
    this.chart.on("finished", () => this.syncRange());
    this.resizeObserver = new ResizeObserver(() => {
      this.chart.resize();
      this.syncRange();
    });
    this.resizeObserver.observe(this.$el);
    this.update_chart();
  },
  beforeUnmount() {
    this.unmounted = true;
    this.cancelExpansion();
    this.resizeObserver?.disconnect();
    this.chart?.dispose();
  },
  watch: {
    options: {
      deep: true,
      handler() {
        this.update_chart();
      },
    },
    rangeBounds: {
      deep: true,
      handler() {
        this.syncRange();
      },
    },
    rangeVisible() {
      this.syncRange();
    },
  },
  methods: {
    update_chart() {
      if (!this.chart) {
        if (!this.unmounted) setTimeout(() => this.update_chart(), 10);
        return;
      }
      this.convertDynamicProperties(this.options, true, DATA_KEYS);
      this.options.yAxis ??= {};
      this.options.yAxis.axisLabel ??= {};
      this.options.yAxis.axisLabel.formatter = formatAxisValue;
      this.chart.setOption(this.options, {
        notMerge:
          this.chart.getOption()?.series?.length != this.options.series?.length,
      });
    },
    convertDynamicProperties(object, recursive, skipKeys = new Set()) {
      if (typeof object !== "object" || object === null) return;
      if (Array.isArray(object)) {
        if (recursive) {
          object.forEach((value) =>
            this.convertDynamicProperties(value, true, skipKeys),
          );
        }
        return;
      }
      for (const [key, value] of Object.entries(object)) {
        if (!key.startsWith(":")) {
          if (recursive && !skipKeys.has(key)) {
            this.convertDynamicProperties(value, true, skipKeys);
          }
          continue;
        }
        try {
          object[key.slice(1)] = new Function(`return (${value})`)();
          delete object[key];
        } catch (error) {
          console.error(`Could not convert chart callback ${key}`, error);
        }
      }
    },
    syncRange() {
      syncRange(this);
    },
    updateRange(rangeBounds, rangeDataBounds, rangeVisible) {
      syncRange(this, { rangeBounds, rangeDataBounds, rangeVisible });
    },
    onRangeDrag(group, event) {
      onRangeDrag(this, group, event);
    },
    expandAtEdge(group, boundName) {
      expandAtEdge(this, group, boundName);
    },
    finishRangeDrag(group, groupName) {
      finishRangeDrag(this, group, groupName);
    },
    cancelExpansionTimer() {
      cancelExpansionTimer(this);
    },
    cancelExpansion() {
      cancelExpansion(this);
    },
  },
};
