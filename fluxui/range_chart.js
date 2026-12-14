import { echarts, loadEchartsGL } from "nicegui-echart";
import {
  formatAxisValue,
} from "./range_math.js";
import {
  cancelExpansion,
  cancelExpansionTimer,
  expandAtEdge,
  finishRangeDrag,
  onRangeDrag,
  syncRange,
} from "./range_chart_logic.js";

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
