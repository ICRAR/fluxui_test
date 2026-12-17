"""Build the viewer stylesheet from packaged CSS and shared theme tokens."""

from pathlib import Path

from .theme import (
    ESPRESSO,
    EUCALYPTUS,
    MAUVE_BARK,
    PRE_L2_BLUE,
    QC_FLAG_RED,
    RANGE_GREEN,
    SILVER,
    TAUPE,
    TERRACOTTA_CLAY,
)

VIEWER_CSS_PATH = Path(__file__).with_name("viewer.css")

THEME_CSS = f"""
:root {{
  --fluxui-silver: {SILVER};
  --fluxui-taupe: {TAUPE};
  --fluxui-mauve-bark: {MAUVE_BARK};
  --fluxui-terracotta: {TERRACOTTA_CLAY};
  --fluxui-espresso: {ESPRESSO};
  --fluxui-eucalyptus: {EUCALYPTUS};
  --fluxui-pre-l2-blue: {PRE_L2_BLUE};
  --fluxui-qc-flag-red: {QC_FLAG_RED};
  --fluxui-range-green: {RANGE_GREEN};
}}
"""

VIEWER_CSS = THEME_CSS + VIEWER_CSS_PATH.read_text(encoding="utf-8")
