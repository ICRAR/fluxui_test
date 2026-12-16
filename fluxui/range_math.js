export function formatAxisValue(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "";
  }
  return number === 0 ? "0" : Number(number.toFixed(2)).toString();
}

export function axisBounds(dataBounds, rangeBounds, visible) {
  const bounds = [rangeBounds?.lower, rangeBounds?.upper];
  const values = [
    ...(dataBounds || []),
    ...(visible ? bounds : []),
  ].filter(Number.isFinite);
  if (!values.length) {
    return { min: null, max: null };
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  let padding = (max - min) * 0.05;
  if (padding === 0) {
    padding = Math.max(Math.abs(min) * 0.05, 1);
  }
  return { min: min - padding, max: max + padding };
}

export function valueAtPixel(min, max, top, bottom, pixel) {
  return min + ((bottom - pixel) / (bottom - top)) * (max - min);
}

export function pixelAtValue(min, max, top, bottom, value) {
  return bottom - ((value - min) / (max - min)) * (bottom - top);
}

export function expandAxisAtPixel(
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
