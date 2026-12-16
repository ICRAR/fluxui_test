"""Browser-side ECharts and ZRender range-line interactions."""

from __future__ import annotations

from .theme import RANGE_GREEN
from .types import GraphicElement


def _range_graphic_elements(variable: str) -> list[GraphicElement]:
    """Build draggable green lower/upper bound lines for the chart."""
    elements: list[GraphicElement] = []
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
            }
        )
    return elements
