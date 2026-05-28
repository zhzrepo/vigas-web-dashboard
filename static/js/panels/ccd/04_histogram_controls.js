function getCCDHistogramCanvas() {
  return byId("ccdHistogramCanvas");
}

function getCCDHistogramContext() {
  const canvas = getCCDHistogramCanvas();
  if (!canvas) return null;
  return canvas.getContext("2d");
}

function formatCCDHistogramADU(value) {
  const numberValue = Number(value);
  if (!Number.isFinite(numberValue)) return "—";
  return String(Math.round(numberValue));
}

function updateCCDHistogramRangeLabel(range = ccdCurrentDisplayRange) {
  const label = byId("ccdHistogramRangeLabel");
  if (!label) return;
  const normalized = normalizeCCDDisplayRange(range);
  label.textContent = `vmin ${formatCCDHistogramADU(normalized.minValue)} / vmax ${formatCCDHistogramADU(normalized.maxValue)} / x≤${formatCCDHistogramADU(getCCDHistogramValueMax())}`;
}

function getNiceCCDHistogramMax(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed <= 0) return CCD_DISPLAY_VALUE_MAX;

  // Keep the dynamic histogram x-axis close to the current frame maximum.
  // Round upward at the second significant digit, e.g. 120 -> 130,
  // 11000 -> 12000. The small padding prevents the max pixel from sitting
  // exactly on the right border.
  const padded = Math.max(CCD_HISTOGRAM_MIN_DYNAMIC_MAX, parsed * 1.02);
  const exponent = Math.floor(Math.log10(padded));
  const step = Math.pow(10, Math.max(0, exponent - 1));
  const roundedUp = Math.ceil(padded / step) * step;
  return Math.max(CCD_HISTOGRAM_MIN_DYNAMIC_MAX, Math.round(roundedUp));
}

function updateCCDHistogramValueMaxFromRaw(raw = ccdLastRaw) {
  const bitDepthMax = getCCDDisplayValueMax();
  if (!raw || !raw.length) {
    ccdHistogramValueMax = bitDepthMax;
    return ccdHistogramValueMax;
  }

  // The histogram bins may be sampled for speed, but the x-axis max should
  // reflect the current frame rather than the detector bit-depth ceiling.
  let rawMax = 0;
  for (let i = 0; i < raw.length; i += 1) {
    const value = Number(raw[i]);
    if (Number.isFinite(value) && value > rawMax) rawMax = value;
  }

  const niceMax = getNiceCCDHistogramMax(rawMax);
  ccdHistogramValueMax = clampCCDNumber(niceMax, CCD_HISTOGRAM_MIN_DYNAMIC_MAX, bitDepthMax);
  return ccdHistogramValueMax;
}

function getCCDHistogramValueMax() {
  const bitDepthMax = getCCDDisplayValueMax();
  const valueMax = Number(ccdHistogramValueMax);
  if (!Number.isFinite(valueMax) || valueMax <= 0) return bitDepthMax;
  return clampCCDNumber(valueMax, CCD_HISTOGRAM_MIN_DYNAMIC_MAX, bitDepthMax);
}

function getCCDHistogramXForValue(value, width, valueMax) {
  const maxValue = Math.max(CCD_DISPLAY_VALUE_GAP, Number(valueMax) || CCD_DISPLAY_VALUE_MAX);
  return clampCCDNumber((Number(value) / maxValue) * width, 0, width);
}

function getCCDHistogramValueForX(x, width, valueMax) {
  const safeWidth = Math.max(1, Number(width) || 1);
  const maxValue = Math.max(CCD_DISPLAY_VALUE_GAP, Number(valueMax) || CCD_DISPLAY_VALUE_MAX);
  return Math.round(clampCCDNumber(x, 0, safeWidth) / safeWidth * maxValue);
}

function getCCDHistogramPointerValue(event) {
  const canvas = getCCDHistogramCanvas();
  if (!canvas) return null;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const x = clampCCDNumber(event.clientX - rect.left, 0, rect.width);
  const valueMax = getCCDHistogramValueMax();
  return getCCDHistogramValueForX(x, rect.width, valueMax);
}

function drawCCDHistogramEmpty(ctx, canvas, message = "No frame") {
  const width = canvas.width || 360;
  const height = canvas.height || 112;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#f8fafc";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = "rgba(148, 163, 184, 0.35)";
  ctx.strokeRect(0.5, 0.5, width - 1, height - 1);
  ctx.fillStyle = "#64748b";
  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(message, width / 2, height / 2);
  updateCCDHistogramRangeLabel();
}

function drawCCDHistogramRangeOverlay(ctx, canvas, range = ccdCurrentDisplayRange) {
  const width = canvas.width || 360;
  const height = canvas.height || 112;
  const valueMax = getCCDHistogramValueMax();
  const normalized = normalizeCCDDisplayRange(range);
  const minX = getCCDHistogramXForValue(normalized.minValue, width, valueMax);
  const maxX = getCCDHistogramXForValue(normalized.maxValue, width, valueMax);
  const x0 = Math.min(minX, maxX);
  const x1 = Math.max(minX, maxX);

  ctx.fillStyle = "rgba(37, 99, 235, 0.10)";
  ctx.fillRect(x0, 0, Math.max(1, x1 - x0), height);

  const drawHandle = (x, label, color) => {
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(Math.round(x) + 0.5, 0);
    ctx.lineTo(Math.round(x) + 0.5, height);
    ctx.stroke();
    ctx.fillStyle = color;
    ctx.fillRect(Math.round(x) - 4, 0, 9, 10);
    ctx.fillStyle = "#ffffff";
    ctx.font = "9px system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label, Math.round(x), 5);
    ctx.restore();
  };

  drawHandle(minX, "L", "#2563eb");
  drawHandle(maxX, "H", "#dc2626");
  updateCCDHistogramRangeLabel(normalized);
}

function updateCCDDisplayHistogram(raw = ccdLastRaw, range = ccdCurrentDisplayRange) {
  const canvas = getCCDHistogramCanvas();
  const ctx = getCCDHistogramContext();
  if (!canvas || !ctx) return;

  const width = canvas.width || 360;
  const height = canvas.height || 112;
  const valueMax = updateCCDHistogramValueMaxFromRaw(raw);
  if (!raw || !raw.length) {
    drawCCDHistogramEmpty(ctx, canvas, "No frame");
    return;
  }

  const bins = Math.max(16, CCD_HISTOGRAM_BINS);
  const hist = new Uint32Array(bins);
  const step = Math.max(1, Math.ceil(raw.length / Math.max(1, CCD_HISTOGRAM_SAMPLE_LIMIT)));
  const scale = (bins - 1) / Math.max(CCD_DISPLAY_VALUE_GAP, valueMax);
  for (let i = 0; i < raw.length; i += step) {
    const value = raw[i];
    const idx = clampCCDNumber(Math.floor(Number(value) * scale), 0, bins - 1);
    hist[idx] += 1;
  }

  let maxLog = 0;
  for (let i = 0; i < bins; i += 1) {
    const v = Math.log1p(hist[i]);
    if (v > maxLog) maxLog = v;
  }

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#f8fafc";
  ctx.fillRect(0, 0, width, height);

  ctx.strokeStyle = "rgba(148, 163, 184, 0.20)";
  ctx.lineWidth = 1;
  for (let i = 1; i < 4; i += 1) {
    const y = Math.round((height * i) / 4) + 0.5;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }

  const barWidth = width / bins;
  ctx.fillStyle = "rgba(15, 23, 42, 0.42)";
  if (maxLog > 0) {
    for (let i = 0; i < bins; i += 1) {
      const h = Math.max(1, (Math.log1p(hist[i]) / maxLog) * (height - 16));
      const x = i * barWidth;
      ctx.fillRect(x, height - h, Math.max(1, barWidth), h);
    }
  }

  ctx.fillStyle = "#64748b";
  ctx.font = "10px system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
  ctx.textBaseline = "bottom";
  ctx.textAlign = "left";
  ctx.fillText("0", 4, height - 3);
  ctx.textAlign = "right";
  ctx.fillText(formatCCDHistogramADU(valueMax), width - 4, height - 3);

  ctx.strokeStyle = "rgba(15, 23, 42, 0.18)";
  ctx.strokeRect(0.5, 0.5, width - 1, height - 1);
  drawCCDHistogramRangeOverlay(ctx, canvas, range);
}

function setCCDHistogramCursorFromEvent(event) {
  const canvas = getCCDHistogramCanvas();
  if (!canvas || ccdHistogramDraggingHandle) return;
  const value = getCCDHistogramPointerValue(event);
  if (value === null) {
    canvas.style.cursor = "default";
    return;
  }
  const valueMax = getCCDHistogramValueMax();
  const rect = canvas.getBoundingClientRect();
  const minX = getCCDHistogramXForValue(ccdCurrentDisplayRange.minValue, rect.width, valueMax);
  const maxX = getCCDHistogramXForValue(ccdCurrentDisplayRange.maxValue, rect.width, valueMax);
  const pointerX = getCCDHistogramXForValue(value, rect.width, valueMax);
  const nearHandle = Math.min(Math.abs(pointerX - minX), Math.abs(pointerX - maxX)) <= 18;
  canvas.style.cursor = nearHandle ? "ew-resize" : "pointer";
}

function updateCCDHistogramDraggedHandle(value) {
  if (!ccdHistogramDraggingHandle || value === null) return;
  const valueMax = getCCDHistogramValueMax();
  const current = normalizeCCDDisplayRange(ccdCurrentDisplayRange);
  let nextRange = {...current};
  if (ccdHistogramDraggingHandle === "min") {
    nextRange.minValue = clampCCDNumber(value, CCD_DISPLAY_VALUE_MIN, current.maxValue - CCD_DISPLAY_VALUE_GAP);
  } else {
    nextRange.maxValue = clampCCDNumber(value, current.minValue + CCD_DISPLAY_VALUE_GAP, valueMax);
  }
  nextRange = normalizeCCDDisplayRange(nextRange);
  ccdHistogramLastPointerValue = value;
  applyCCDManualDisplayRange(nextRange, {turnOffAuto: true, forceInputs: true});
}

function attachCCDHistogramInteractions() {
  const canvas = getCCDHistogramCanvas();
  if (!canvas) return;

  canvas.addEventListener("pointerdown", event => {
    const value = getCCDHistogramPointerValue(event);
    if (value === null) return;
    event.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const valueMax = getCCDHistogramValueMax();
    const minX = getCCDHistogramXForValue(ccdCurrentDisplayRange.minValue, rect.width, valueMax);
    const maxX = getCCDHistogramXForValue(ccdCurrentDisplayRange.maxValue, rect.width, valueMax);
    const pointerX = getCCDHistogramXForValue(value, rect.width, valueMax);
    ccdHistogramDraggingHandle = Math.abs(pointerX - minX) <= Math.abs(pointerX - maxX) ? "min" : "max";
    canvas.classList.add("is-dragging");
    try { canvas.setPointerCapture(event.pointerId); } catch (err) {}
    updateCCDHistogramDraggedHandle(value);
  });

  canvas.addEventListener("pointermove", event => {
    if (!ccdHistogramDraggingHandle) {
      setCCDHistogramCursorFromEvent(event);
      return;
    }
    event.preventDefault();
    updateCCDHistogramDraggedHandle(getCCDHistogramPointerValue(event));
  });

  const stopDragging = event => {
    if (!ccdHistogramDraggingHandle) return;
    event?.preventDefault?.();
    ccdHistogramDraggingHandle = null;
    ccdHistogramLastPointerValue = null;
    canvas.classList.remove("is-dragging");
    canvas.style.cursor = "default";
    try {
      if (event?.pointerId !== undefined) canvas.releasePointerCapture(event.pointerId);
    } catch (err) {}
    saveCCDViewerState({displayRange: ccdCurrentDisplayRange});
  };

  canvas.addEventListener("pointerup", stopDragging);
  canvas.addEventListener("pointercancel", stopDragging);
  canvas.addEventListener("mouseleave", event => {
    if (ccdHistogramDraggingHandle) return;
    canvas.style.cursor = "default";
  });

  canvas.addEventListener("keydown", event => {
    if (!["ArrowLeft", "ArrowRight", "PageUp", "PageDown", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const valueMax = getCCDHistogramValueMax();
    const span = Math.max(CCD_DISPLAY_VALUE_GAP, ccdCurrentDisplayRange.maxValue - ccdCurrentDisplayRange.minValue);
    const coarseStep = Math.max(1, Math.round(valueMax / 100));
    const fineStep = Math.max(1, Math.round(span / 100));
    let handle = ccdHistogramDraggingHandle || "max";
    if (event.shiftKey) handle = "min";
    let delta = 0;
    if (event.key === "ArrowLeft") delta = -fineStep;
    if (event.key === "ArrowRight") delta = fineStep;
    if (event.key === "PageDown") delta = -coarseStep;
    if (event.key === "PageUp") delta = coarseStep;
    let targetValue = handle === "min" ? ccdCurrentDisplayRange.minValue : ccdCurrentDisplayRange.maxValue;
    if (event.key === "Home") targetValue = handle === "min" ? CCD_DISPLAY_VALUE_MIN : ccdCurrentDisplayRange.minValue + CCD_DISPLAY_VALUE_GAP;
    else if (event.key === "End") targetValue = handle === "min" ? ccdCurrentDisplayRange.maxValue - CCD_DISPLAY_VALUE_GAP : valueMax;
    else targetValue += delta;
    ccdHistogramDraggingHandle = handle;
    updateCCDHistogramDraggedHandle(targetValue);
    ccdHistogramDraggingHandle = null;
  });
}

