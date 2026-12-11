import { echarts, loadEchartsGL } from "nicegui-echart";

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
    axisBounds() {
      const bounds = [this.rangeBounds?.lower, this.rangeBounds?.upper];
      const data = this.rangeDataBounds || [];
      const values = [...data, ...(this.rangeVisible ? bounds : [])].filter(
        Number.isFinite,
      );
      if (!values.length) return { min: null, max: null };
      const min = Math.min(...values);
      const max = Math.max(...values);
      let padding = (max - min) * 0.05;
      if (padding === 0) padding = Math.max(Math.abs(min) * 0.05, 1);
      return { min: min - padding, max: max + padding };
    },
    syncRange() {
      if (!this.chart || !this.rangeBounds) return;
      if (this.dragging) return;
      const grid = this.chart
        .getModel()
        .getComponent("grid")
        .coordinateSystem.getRect();
      const lowerY = this.chart.convertToPixel(
        { yAxisIndex: 0 },
        this.rangeBounds.lower,
      );
      const upperY = this.chart.convertToPixel(
        { yAxisIndex: 0 },
        this.rangeBounds.upper,
      );
      this.chart.setOption({
        yAxis: this.axisBounds(),
        graphic: [
          {
            elements: [
              {
                id: "range-lower",
                left: grid.x,
                top: lowerY,
                children: [
                  { id: "range-lower-hit", shape: { width: grid.width } },
                  { id: "range-lower-line", shape: { x2: grid.width } },
                ],
              },
              {
                id: "range-upper",
                left: grid.x,
                top: upperY,
                children: [
                  { id: "range-upper-hit", shape: { width: grid.width } },
                  { id: "range-upper-line", shape: { x2: grid.width } },
                ],
              },
            ],
          },
        ],
      });
      const groups = {};
      const displayList = this.chart.getZr().storage.getDisplayList();
      for (const name of ["range-lower", "range-upper"]) {
        const group = displayList.find(
          (element) => element.parent?.id === name,
        )?.parent;
        if (!group) continue;
        groups[name] = group;
        this.rangeVisible ? group.show() : group.hide();
        group.ondragstart = () => {
          if (!this.rangeBounds) return;
          this.dragging = true;
          this.cancelExpansion();
        };
        group.ondrag = (event) => this.onRangeDrag(group, event);
        group.ondragend = () => this.finishRangeDrag(group, name);
      }
      this.rangeGroups = groups;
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
        const span = max - min;
        let anchorY = this.pointerY;
        let direction = null;
        if (this.pointerY < top) {
          direction = "upper";
          max += span * 0.01;
          anchorY = top;
        } else if (this.pointerY > bottom) {
          direction = "lower";
          min -= span * 0.01;
          anchorY = bottom;
        } else {
          this.cancelExpansionTimer();
          const pointerValue =
            min + ((bottom - this.pointerY) / (bottom - top)) * (max - min);
          this.rangeBounds[boundName] = Math.round(pointerValue * 100) / 100;
          this.chart.setOption({
            graphic: [
              { elements: [{ id: `range-${boundName}`, top: this.pointerY }] },
            ],
          });
          return;
        }
        const height = bottom - top;
        const value = min + ((bottom - anchorY) / height) * (max - min);
        this.rangeBounds[boundName] = Math.round(value * 100) / 100;
        const otherName = boundName === "lower" ? "upper" : "lower";
        const otherY = bottom -
          ((this.rangeBounds[otherName] - min) / (max - min)) * height;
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
        if (direction && !this.expansionTimer) {
          this.expansionTimer = setTimeout(() => {
            this.expansionTimer = null;
            this.expandAtEdge(group, boundName);
          }, 100);
        }
      });
    },
    finishRangeDrag(group, groupName) {
      if (!this.chart || !this.rangeBounds) return;
      this.dragging = false;
      this.cancelExpansion();
      const boundName = groupName === "range-lower" ? "lower" : "upper";
      const value =
        Math.round(
          this.chart.convertFromPixel({ yAxisIndex: 0 }, group.y) * 100,
        ) / 100;
      this.rangeBounds[boundName] = value;
      this.$emit("rangeDrag", {
        name: boundName,
        value,
        variable: this.rangeVariable,
        chartId: this.chartId,
      });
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
