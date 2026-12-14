import { echarts, loadEchartsGL } from "nicegui-echart";
import {
  expandAxisAtPixel,
  formatAxisValue,
  pixelAtValue,
  valueAtPixel,
} from "./range_math.js";
import { finishRangeDrag, syncRange } from "./range_chart_logic.js";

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
    onRangeDrag(group, event) {
      if (!this.chart || !this.rangeBounds) return;
      const boundName = group.id === "range-lower" ? "lower" : "upper";
      this.draggedBound = boundName;
      this.pointerY = event.offsetY;
      this.dragValue =
        Math.round(
          this.chart.convertFromPixel({ yAxisIndex: 0 }, group.y) * 100,
        ) / 100;
      this.expandAtEdge(group, boundName);
    },
    expandAtEdge(group, boundName) {
      cancelAnimationFrame(this.expansionFrame);
      this.expansionFrame = requestAnimationFrame(() => {
        if (!this.dragging || !this.chart) return;
        const now = performance.now();
        if (now - (this.lastExpansion || 0) < 100) return;
        const axis = this.chart.getOption().yAxis[0];
        let min = Number(axis.min);
        let max = Number(axis.max);
        const top = this.chart.convertToPixel({ yAxisIndex: 0 }, max);
        const bottom = this.chart.convertToPixel({ yAxisIndex: 0 }, min);
        const expansion = expandAxisAtPixel(
          min,
          max,
          top,
          bottom,
          this.pointerY,
        );
        min = expansion.min;
        max = expansion.max;
        const anchorY = expansion.anchorY;
        if (expansion.direction === null) {
          this.cancelExpansionTimer();
          const pointerValue = valueAtPixel(
            min,
            max,
            top,
            bottom,
            this.pointerY,
          );
          this.rangeBounds[boundName] = Math.round(pointerValue * 100) / 100;
          this.chart.setOption({
            graphic: [
              { elements: [{ id: `range-${boundName}`, top: this.pointerY }] },
            ],
          });
          return;
        }
        const value = valueAtPixel(min, max, top, bottom, anchorY);
        this.rangeBounds[boundName] = Math.round(value * 100) / 100;
        const otherName = boundName === "lower" ? "upper" : "lower";
        const otherY = pixelAtValue(
          min,
          max,
          top,
          bottom,
          this.rangeBounds[otherName],
        );
        this.chart.setOption({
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
        this.lastExpansion = now;
        if (expansion.direction && !this.expansionTimer) {
          this.expansionTimer = setTimeout(() => {
            this.expansionTimer = null;
            this.expandAtEdge(group, boundName);
          }, 100);
        }
      });
    },
    finishRangeDrag(group, groupName) {
      finishRangeDrag(this, group, groupName);
    },
    cancelExpansionTimer() {
      if (this.expansionTimer) clearTimeout(this.expansionTimer);
      this.expansionTimer = null;
    },
    cancelExpansion() {
      cancelAnimationFrame(this.expansionFrame);
      this.expansionFrame = null;
      this.cancelExpansionTimer();
    },
  },
};
