function drawCCDSelectionOverlay(ctx, canvas) {
  if (!ctx || !canvas || !ccdIsSelectingZoom || !ccdZoomSelectionStart || !ccdZoomSelectionEnd) return;

  const x0 = Math.min(ccdZoomSelectionStart.canvasX, ccdZoomSelectionEnd.canvasX);
  const y0 = Math.min(ccdZoomSelectionStart.canvasY, ccdZoomSelectionEnd.canvasY);
  const x1 = Math.max(ccdZoomSelectionStart.canvasX, ccdZoomSelectionEnd.canvasX);
  const y1 = Math.max(ccdZoomSelectionStart.canvasY, ccdZoomSelectionEnd.canvasY);
  const width = Math.max(1, x1 - x0);
  const height = Math.max(1, y1 - y0);

  ctx.save();
  ctx.fillStyle = "rgba(37, 99, 235, 0.16)";
  ctx.strokeStyle = "rgba(255, 255, 255, 0.96)";
  ctx.lineWidth = Math.max(1, Math.round(Math.min(canvas.width, canvas.height) / 360));
  ctx.setLineDash([8, 5]);
  ctx.fillRect(x0, y0, width, height);
  ctx.strokeRect(x0 + 0.5, y0 + 0.5, width, height);
  ctx.restore();
}

function getCCDCentroidRadiusFactor() {
  const value = num("ccdCentroidRmsRadiusFactor");
  if (!Number.isFinite(value)) return CCD_CENTROID_RADIUS_FACTOR;
  return clampCCDNumber(
    value,
    CCD_CENTROID_MIN_RADIUS_FACTOR,
    CCD_CENTROID_MAX_RADIUS_FACTOR
  );
}

function syncCCDCentroidRadiusFactorInput({force = false} = {}) {
  const el = byId("ccdCentroidRmsRadiusFactor");
  if (!el) return;
  const value = getCCDCentroidRadiusFactor();
  setCCDNumberInputValue(el, value, {digits: 2, force});
  el.setCustomValidity("");
}

function getCCDCentroidConfig() {
  const values = syncCCDCentroidPercentInputs({force: true});
  return {
    backgroundPercentile: values.background / 100,
    clipPercentile: values.clip / 100,
    thresholdFraction: values.threshold / 100,
    radiusFactor: getCCDCentroidRadiusFactor(),
    minRadiusPx: CCD_CENTROID_MIN_RADIUS_PX
  };
}

function getCCDTrackingRoiDisplayDimensions(meta = null) {
  const {width, height} = getCCDFrameDimensions(meta || getCCDRenderableMeta());
  return isCCDRotate90CwEnabled()
    ? {displayWidth: height, displayHeight: width, sourceWidth: width, sourceHeight: height}
    : {displayWidth: width, displayHeight: height, sourceWidth: width, sourceHeight: height};
}

function getCCDDefaultTrackingRoi(meta = null) {
  const {width, height} = getCCDFrameDimensions(meta || getCCDRenderableMeta());
  return {
    x: (width - 1) / 2,
    y: (height - 1) / 2,
    radius: Math.sqrt(width * width + height * height) / 2
  };
}

function normalizeCCDTrackingRoi(value = null, meta = null) {
  const {width, height} = getCCDFrameDimensions(meta || getCCDRenderableMeta());
  const fallback = getCCDDefaultTrackingRoi({width, height});
  const raw = value && typeof value === "object" ? value : fallback;
  let x = Number(raw.x);
  let y = Number(raw.y);
  let radius = Number(raw.radius ?? raw.r ?? raw.radiusPx);
  if (!Number.isFinite(x)) x = fallback.x;
  if (!Number.isFinite(y)) y = fallback.y;
  if (!Number.isFinite(radius) || radius <= 0) radius = fallback.radius;
  const maxRadius = Math.max(CCD_TRACKING_ROI_MIN_RADIUS_PX, Math.sqrt(width * width + height * height));
  return {
    x: clampCCDNumber(x, 0, width - 1),
    y: clampCCDNumber(y, 0, height - 1),
    radius: clampCCDNumber(radius, CCD_TRACKING_ROI_MIN_RADIUS_PX, maxRadius)
  };
}

function ensureCCDTrackingRoi(meta = null) {
  if (ccdTrackingRoiUsesDefault || !ccdTrackingRoi) {
    ccdTrackingRoi = getCCDDefaultTrackingRoi(meta || getCCDRenderableMeta());
    ccdTrackingRoiUsesDefault = true;
  }
  ccdTrackingRoi = normalizeCCDTrackingRoi(ccdTrackingRoi, meta);
  return ccdTrackingRoi;
}

function isCCDTrackingRoiEnabled() {
  return Boolean(ccdTrackingRoiEnabled);
}

function syncCCDTrackingRoiButton() {
  const button = byId("ccdTrackingRoiToggleBtn");
  if (!button) return;
  button.dataset.trackingRoi = ccdTrackingRoiEnabled ? "true" : "false";
  button.setAttribute("aria-pressed", ccdTrackingRoiEnabled ? "true" : "false");
  button.textContent = ccdTrackingRoiEnabled ? "ROI On" : "ROI Off";
  button.classList.toggle("primary", ccdTrackingRoiEnabled);
}

function syncCCDTrackingRoiInputLimits(meta = null) {
  const dims = getCCDTrackingRoiDisplayDimensions(meta);
  const maxRadius = Math.sqrt(dims.sourceWidth * dims.sourceWidth + dims.sourceHeight * dims.sourceHeight);
  const xEl = byId("ccdTrackingRoiCenterX");
  const yEl = byId("ccdTrackingRoiCenterY");
  const rEl = byId("ccdTrackingRoiRadius");
  if (xEl) {
    xEl.min = "0";
    xEl.max = String(Math.max(0, dims.displayWidth - 1));
  }
  if (yEl) {
    yEl.min = "0";
    yEl.max = String(Math.max(0, dims.displayHeight - 1));
  }
  if (rEl) {
    rEl.min = String(CCD_TRACKING_ROI_MIN_RADIUS_PX);
    rEl.max = formatCCDNumberForInput(maxRadius, 3);
  }
  return dims;
}

function syncCCDTrackingRoiInputs({force = false} = {}) {
  const meta = getCCDRenderableMeta();
  const dims = syncCCDTrackingRoiInputLimits(meta);
  const current = ensureCCDTrackingRoi(meta);
  const xEl = byId("ccdTrackingRoiCenterX");
  const yEl = byId("ccdTrackingRoiCenterY");
  const rEl = byId("ccdTrackingRoiRadius");
  if (!xEl && !yEl && !rEl) return current;

  let displayPoint = convertCCDSourceToDisplayPoint(current.x, current.y, dims.sourceWidth, dims.sourceHeight);
  let displayX = Number(displayPoint.displayX);
  let displayY = Number(displayPoint.displayY);
  let radius = Number(current.radius);

  const parseOrFallback = (el, fallback) => {
    const parsed = Number(el?.value);
    return Number.isFinite(parsed) ? parsed : fallback;
  };

  if (force && !ccdTrackingRoiUsesDefault) {
    displayX = parseOrFallback(xEl, displayX);
    displayY = parseOrFallback(yEl, displayY);
    radius = parseOrFallback(rEl, radius);
  }

  displayX = clampCCDNumber(displayX, 0, Math.max(0, dims.displayWidth - 1));
  displayY = clampCCDNumber(displayY, 0, Math.max(0, dims.displayHeight - 1));
  const maxRadius = Math.max(CCD_TRACKING_ROI_MIN_RADIUS_PX, Math.sqrt(dims.sourceWidth * dims.sourceWidth + dims.sourceHeight * dims.sourceHeight));
  radius = clampCCDNumber(radius, CCD_TRACKING_ROI_MIN_RADIUS_PX, maxRadius);

  if (force && !ccdTrackingRoiUsesDefault) {
    const sourcePoint = convertCCDDisplayToSourcePoint(displayX, displayY, dims.sourceWidth, dims.sourceHeight);
    ccdTrackingRoi = normalizeCCDTrackingRoi({
      x: sourcePoint.sourceX,
      y: sourcePoint.sourceY,
      radius
    }, meta);
    displayPoint = convertCCDSourceToDisplayPoint(ccdTrackingRoi.x, ccdTrackingRoi.y, dims.sourceWidth, dims.sourceHeight);
    displayX = Number(displayPoint.displayX);
    displayY = Number(displayPoint.displayY);
    radius = Number(ccdTrackingRoi.radius);
  }

  setCCDNumberInputValue(xEl, displayX, {digits: 2, force});
  setCCDNumberInputValue(yEl, displayY, {digits: 2, force});
  setCCDNumberInputValue(rEl, radius, {digits: 2, force});
  xEl?.setCustomValidity("");
  yEl?.setCustomValidity("");
  rEl?.setCustomValidity("");
  return ccdTrackingRoi;
}

function syncCCDTrackingRoiUI() {
  syncCCDTrackingRoiButton();
  syncCCDTrackingRoiInputs({force: false});
}

function handleCCDTrackingRoiInput(event = null) {
  const isCommitEvent = !event || event.type === "change" || event.type === "blur";
  if (!isCommitEvent) return;
  ccdTrackingRoiUsesDefault = false;
  syncCCDTrackingRoiInputs({force: true});
  saveCCDViewerState({
    trackingRoi: ccdTrackingRoi,
    trackingRoiEnabled: ccdTrackingRoiEnabled,
    trackingRoiUsesDefault: ccdTrackingRoiUsesDefault
  });
  refreshCCDBackendAnalysisSettings();
}

function toggleCCDTrackingRoi() {
  ccdTrackingRoiEnabled = !ccdTrackingRoiEnabled;
  ensureCCDTrackingRoi();
  syncCCDTrackingRoiUI();
  saveCCDViewerState({
    trackingRoi: ccdTrackingRoi,
    trackingRoiEnabled: ccdTrackingRoiEnabled,
    trackingRoiUsesDefault: ccdTrackingRoiUsesDefault
  });
  refreshCCDBackendAnalysisSettings();
  requestCCDRedraw();
}

function getCCDTrackingRoiConfig() {
  const roi = syncCCDTrackingRoiInputs({force: true});
  return {
    enabled: Boolean(ccdTrackingRoiEnabled),
    centerX: roi.x,
    centerY: roi.y,
    radiusPx: roi.radius
  };
}

function drawCCDTrackingRoiOverlay(ctx, canvas, sourceWidth, sourceHeight) {
  if (!ctx || !canvas || !isCCDTrackingRoiEnabled()) return;
  const roi = ensureCCDTrackingRoi({width: sourceWidth, height: sourceHeight});
  if (!roi) return;
  const zoom = getCCDActiveZoomWindow(sourceWidth, sourceHeight);
  const visibleWidth = Math.max(1, zoom.x1 - zoom.x0);
  const visibleHeight = Math.max(1, zoom.y1 - zoom.y0);
  const {canvasX, canvasY} = convertCCDSourceToCanvasPoint(roi.x, roi.y, canvas.width, canvas.height, sourceWidth, sourceHeight);
  const rotate = isCCDRotate90CwEnabled();
  const radiusX = roi.radius * (rotate ? canvas.width / visibleHeight : canvas.width / visibleWidth);
  const radiusY = roi.radius * (rotate ? canvas.height / visibleWidth : canvas.height / visibleHeight);

  ctx.save();
  ctx.strokeStyle = "rgba(251, 191, 36, 0.95)";
  ctx.lineWidth = Math.max(2, Math.round(Math.min(canvas.width, canvas.height) / 360));
  ctx.setLineDash([10, 7]);
  ctx.beginPath();
  ctx.ellipse(canvasX, canvasY, Math.max(1, radiusX), Math.max(1, radiusY), 0, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();
}

function drawCCDCrosshairOverlay(ctx, canvas, center, sourceWidth, sourceHeight, options = {}) {
  if (!ctx || !canvas || !center) return;

  const x = Number(center.x);
  const y = Number(center.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return;

  const zoom = getCCDActiveZoomWindow(sourceWidth, sourceHeight);
  if (x < zoom.x0 || x >= zoom.x1 || y < zoom.y0 || y >= zoom.y1) return;

  const {canvasX, canvasY} = convertCCDSourceToCanvasPoint(
    x, y, canvas.width, canvas.height, sourceWidth, sourceHeight
  );

  const armLength = Math.max(14, Math.round(Math.min(canvas.width, canvas.height) / 28));
  const gap = Math.max(4, Math.round(armLength * 0.20));
  const outerWidth = Math.max(3, Math.round(Math.min(canvas.width, canvas.height) / 220));
  const innerWidth = Math.max(1.5, outerWidth * 0.45);
  const outerColor = options.outerColor || "rgba(15, 23, 42, 0.95)";
  const innerColor = options.innerColor || "rgba(56, 189, 248, 0.96)";

  const drawCrosshairSegment = (strokeStyle, lineWidth) => {
    ctx.strokeStyle = strokeStyle;
    ctx.lineWidth = lineWidth;
    ctx.lineCap = "round";

    ctx.beginPath();
    ctx.moveTo(canvasX - armLength, canvasY);
    ctx.lineTo(canvasX - gap, canvasY);
    ctx.moveTo(canvasX + gap, canvasY);
    ctx.lineTo(canvasX + armLength, canvasY);
    ctx.moveTo(canvasX, canvasY - armLength);
    ctx.lineTo(canvasX, canvasY - gap);
    ctx.moveTo(canvasX, canvasY + gap);
    ctx.lineTo(canvasX, canvasY + armLength);
    ctx.stroke();
  };

  ctx.save();
  ctx.shadowColor = "rgba(0, 0, 0, 0.45)";
  ctx.shadowBlur = Math.max(4, outerWidth * 2.4);
  drawCrosshairSegment(outerColor, outerWidth);
  ctx.shadowBlur = 0;
  drawCrosshairSegment(innerColor, innerWidth);
  ctx.restore();
}

function drawCCDSpotCenterOverlay(ctx, canvas, center, sourceWidth, sourceHeight) {
  drawCCDCrosshairOverlay(ctx, canvas, center, sourceWidth, sourceHeight, {
    innerColor: "rgba(56, 189, 248, 0.96)"
  });
}

function drawCCDManualMarkerOverlay(ctx, canvas, marker, sourceWidth, sourceHeight) {
  drawCCDCrosshairOverlay(ctx, canvas, marker, sourceWidth, sourceHeight, {
    innerColor: "rgba(251, 191, 36, 0.98)"
  });
}

function setCCDManualMarker(point, {show = true, redraw = true} = {}) {
  if (!point || !Number.isFinite(point.sourceX) || !Number.isFinite(point.sourceY)) return;
  ccdManualMarker = {x: point.sourceX, y: point.sourceY};
  if (show) setCCDManualMarkerVisible(true, {redraw: false});
  if (typeof setCCDManualMarkerStatus === "function") setCCDManualMarkerStatus(ccdManualMarker);
  saveCCDViewerState({manualMarker: ccdManualMarker, manualMarkerVisible: ccdManualMarkerVisible});
  if (redraw) requestCCDRedraw();
}

function finishCCDZoomSelection(event, canvas) {
  if (!ccdIsSelectingZoom || !canvas) return;
  const endPoint = getCCDPointerCoordinates(event, canvas) || ccdZoomSelectionEnd;
  if (endPoint) ccdZoomSelectionEnd = endPoint;

  const startPoint = ccdZoomSelectionStart;
  const cssDx = Math.abs((ccdZoomSelectionEnd?.cssX ?? 0) - (startPoint?.cssX ?? 0));
  const cssDy = Math.abs((ccdZoomSelectionEnd?.cssY ?? 0) - (startPoint?.cssY ?? 0));

  ccdIsSelectingZoom = false;
  setCCDCanvasSelectingClass(false);

  const renderMeta = getCCDRenderableMeta();
  if (startPoint && ccdZoomSelectionEnd && cssDx >= CCD_ZOOM_MIN_DRAG_CSS_PX && cssDy >= CCD_ZOOM_MIN_DRAG_CSS_PX && renderMeta) {
    const {width, height} = getCCDFrameDimensions(renderMeta);
    const x0 = clampCCDNumber(Math.min(startPoint.sourceX, ccdZoomSelectionEnd.sourceX), 0, width - 1);
    const y0 = clampCCDNumber(Math.min(startPoint.sourceY, ccdZoomSelectionEnd.sourceY), 0, height - 1);
    const x1 = clampCCDNumber(Math.max(startPoint.sourceX, ccdZoomSelectionEnd.sourceX) + 1, x0 + 1, width);
    const y1 = clampCCDNumber(Math.max(startPoint.sourceY, ccdZoomSelectionEnd.sourceY) + 1, y0 + 1, height);

    if (x1 - x0 >= 2 && y1 - y0 >= 2) {
      ccdZoomWindow = {x0, y0, x1, y1};
      saveCCDViewerState({zoomWindow: ccdZoomWindow});
    }
  } else if ((endPoint || startPoint) && renderMeta) {
    // Use the release point for a click marker so a tiny hand movement between
    // pointerdown and pointerup does not leave a visible offset from the cursor.
    setCCDManualMarker(endPoint || startPoint, {show: true, redraw: false});
  }

  ccdZoomSelectionStart = null;
  ccdZoomSelectionEnd = null;
  updateCCDZoomUI();
  requestCCDRedraw();
}

function cancelCCDZoomSelection(canvas = null) {
  ccdIsSelectingZoom = false;
  ccdZoomSelectionStart = null;
  ccdZoomSelectionEnd = null;
  setCCDCanvasSelectingClass(false);
  requestCCDRedraw();
}

