"""NiceGUI EChart component with component-local range-line interactions."""

from __future__ import annotations

from typing import Any, Self

from nicegui.elements.echart import EChart
from nicegui.events import GenericEventArguments, Handler, handle_event


class RangeChart(EChart, component="range_chart.js", default_classes="nicegui-echart"):
    """ECharts chart that owns draggable range bounds in the browser."""

    def __init__(
        self,
        options: dict[str, Any],
        bounds: dict[str, float] | None,
        data_bounds: tuple[float, float] | None,
        visible: bool,
        variable: str,
    ) -> None:
        super().__init__(options)
        self._props["range-bounds"] = bounds
        self._props["range-data-bounds"] = data_bounds
        self._props["range-visible"] = visible
        self._props["range-variable"] = variable
        self._props["chart-id"] = self.id

    def on_range_drag(
        self, callback: Handler[GenericEventArguments]
    ) -> Self:
        """Register a handler for completed range-line drags."""

        def handle(event: GenericEventArguments) -> None:
            handle_event(callback, event)

        self.on(
            "rangeDrag",
            handle,
            ["name", "value", "variable", "chartId"],
        )
        return self

    def update_range(
        self,
        bounds: dict[str, float],
        data_bounds: tuple[float, float] | None,
        visible: bool,
    ) -> None:
        """Push current range state without rebuilding the data series."""
        self._props["range-bounds"] = bounds
        self._props["range-data-bounds"] = data_bounds
        self._props["range-visible"] = visible
        self.update()

    @property
    def axis_bounds(self) -> dict[str, float | None]:
        """Return the current explicit range axes for Python-side tests."""
        values: list[float] = []
        data_bounds = self._props.get("range-data-bounds")
        if data_bounds:
            values.extend(data_bounds)
        bounds = self._props.get("range-bounds")
        if self._props.get("range-visible") and bounds:
            values.extend((bounds["lower"], bounds["upper"]))
        if not values:
            return {"min": None, "max": None}
        minimum = min(values)
        maximum = max(values)
        padding = (maximum - minimum) * 0.05
        if padding == 0:
            padding = max(abs(minimum) * 0.05, 1.0)
        return {"min": minimum - padding, "max": maximum + padding}
