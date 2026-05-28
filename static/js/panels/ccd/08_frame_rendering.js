function initializeCCDRendering() {
  if (ccdWebGLRendererInitialized) return;
  ccdWebGLRendererInitialized = true;
  const webglCanvas = getCCDWebGLCanvas();
  try {
    ccdWebGLRenderer = createCCDWebGLTextureRenderer(webglCanvas);
  } catch (err) {
    ccdWebGLRenderer = null;
    setCCDMessage(`WebGL texture renderer unavailable: ${err.message || err}`);
  }
  if (webglCanvas) {
    webglCanvas.addEventListener("webglcontextlost", event => {
      event.preventDefault();
      ccdWebGLRenderer = null;
      setCCDRendererMode(false);
      setCCDMessage("WebGL context lost; switched to Canvas 2D fallback.");
      requestCCDRedraw();
    });
    webglCanvas.addEventListener("webglcontextrestored", () => {
      ccdWebGLRendererInitialized = false;
      initializeCCDRendering();
      requestCCDRedraw();
    });
  }
  setCCDRendererMode(Boolean(ccdWebGLRenderer));
}

function sampleCCDRawAreaWeighted2D(raw, sourceWidth, sourceHeight, centerX, centerY, footprintWidth, footprintHeight) {
  if (!CCD_WEBGL_AREA_BIN_ENABLED || (footprintWidth <= 1.0001 && footprintHeight <= 1.0001)) {
    const sx = clampCCDNumber(Math.floor(centerX), 0, sourceWidth - 1);
    const sy = clampCCDNumber(Math.floor(centerY), 0, sourceHeight - 1);
    return raw[sy * sourceWidth + sx] || 0;
  }

  const areaX0 = Math.max(0, centerX - 0.5 * footprintWidth);
  const areaX1 = Math.min(sourceWidth, centerX + 0.5 * footprintWidth);
  const areaY0 = Math.max(0, centerY - 0.5 * footprintHeight);
  const areaY1 = Math.min(sourceHeight, centerY + 0.5 * footprintHeight);
  const px0 = Math.max(0, Math.floor(areaX0));
  const px1 = Math.min(sourceWidth - 1, Math.ceil(areaX1) - 1);
  const py0 = Math.max(0, Math.floor(areaY0));
  const py1 = Math.min(sourceHeight - 1, Math.ceil(areaY1) - 1);

  let weightedSum = 0;
  let areaSum = 0;
  for (let py = py0; py <= py1; py += 1) {
    const overlapY = Math.max(0, Math.min(py + 1, areaY1) - Math.max(py, areaY0));
    if (overlapY <= 0) continue;
    const rowOffset = py * sourceWidth;
    for (let px = px0; px <= px1; px += 1) {
      const overlapX = Math.max(0, Math.min(px + 1, areaX1) - Math.max(px, areaX0));
      const weight = overlapX * overlapY;
      if (weight <= 0) continue;
      weightedSum += (raw[rowOffset + px] || 0) * weight;
      areaSum += weight;
    }
  }

  if (areaSum <= 0) {
    const sx = clampCCDNumber(Math.floor(centerX), 0, sourceWidth - 1);
    const sy = clampCCDNumber(Math.floor(centerY), 0, sourceHeight - 1);
    return raw[sy * sourceWidth + sx] || 0;
  }
  return weightedSum / areaSum;
}

function renderCCDRawFrame2D(raw, meta, sourceWidth, sourceHeight, visibleWindow, range, colormap, colormapLut, targetCanvas = null, drawOverlays = true) {
  const canvas = targetCanvas || getCCDFallbackCanvas();
  if (!canvas) return false;
  const ctx = canvas.getContext("2d");
  if (!ctx) return false;

  const outputWidth = canvas.width;
  const outputHeight = canvas.height;
  const visibleWidth = Math.max(1, visibleWindow.x1 - visibleWindow.x0);
  const visibleHeight = Math.max(1, visibleWindow.y1 - visibleWindow.y0);
  const rotate90Cw = isCCDRotate90CwEnabled();
  const footprintOutput = getCCDAreaBinFootprintOutputDimensions(canvas);
  const footprintOutputWidth = Math.max(1, footprintOutput.width);
  const footprintOutputHeight = Math.max(1, footprintOutput.height);

  const imageData = getCCDReusableImageData(ctx, outputWidth, outputHeight);
  const output = imageData.data;
  const scale = LUT_MAX_INDEX / Math.max(1, range.maxValue - range.minValue);

  for (let y = 0; y < outputHeight; y += 1) {
    const relY = (y + 0.5) / Math.max(1, outputHeight);
    for (let x = 0; x < outputWidth; x += 1) {
      const relX = (x + 0.5) / Math.max(1, outputWidth);
      let sx;
      let sy;
      let footprintWidth;
      let footprintHeight;
      const relYFromBottom = 1 - relY;
      if (rotate90Cw) {
        sx = visibleWindow.x0 + relY * visibleWidth;
        sy = visibleWindow.y0 + relX * visibleHeight;
        footprintWidth = visibleWidth / Math.max(1, footprintOutputHeight);
        footprintHeight = visibleHeight / Math.max(1, footprintOutputWidth);
      } else {
        sx = visibleWindow.x0 + relX * visibleWidth;
        sy = visibleWindow.y0 + relYFromBottom * visibleHeight;
        footprintWidth = visibleWidth / Math.max(1, footprintOutputWidth);
        footprintHeight = visibleHeight / Math.max(1, footprintOutputHeight);
      }
      const rawValue = sampleCCDRawAreaWeighted2D(raw, sourceWidth, sourceHeight, sx, sy, footprintWidth, footprintHeight);
      const outIdx = (y * outputWidth + x) * 4;
      let value = Math.round((rawValue - range.minValue) * scale);
      if (value < 0) value = 0;
      if (value > LUT_MAX_INDEX) value = LUT_MAX_INDEX;
      const lutIdx = value * 4;
      output[outIdx] = colormapLut[lutIdx];
      output[outIdx + 1] = colormapLut[lutIdx + 1];
      output[outIdx + 2] = colormapLut[lutIdx + 2];
      output[outIdx + 3] = 255;
    }
  }

  ctx.putImageData(imageData, 0, 0);
  if (drawOverlays) {
    if (isCCDTrackingRoiEnabled()) drawCCDTrackingRoiOverlay(ctx, canvas, sourceWidth, sourceHeight);
    if (ccdTrackSpotCenterEnabled) drawCCDSpotCenterOverlay(ctx, canvas, ccdTrackedSpotCenter, sourceWidth, sourceHeight);
    if (isCCDManualMarkerVisible()) drawCCDManualMarkerOverlay(ctx, canvas, ccdManualMarker, sourceWidth, sourceHeight);
    drawCCDSelectionOverlay(ctx, canvas);
  }
  return true;
}

function renderCCDRawFrame(raw, meta) {
  const {width: sourceWidth, height: sourceHeight} = getCCDFrameDimensions(meta);
  const fallbackCanvas = getCCDFallbackCanvas();
  if (!fallbackCanvas) return;

  const previousWidth = fallbackCanvas.width;
  const previousHeight = fallbackCanvas.height;
  const displayDimensions = getCCDDisplayCanvasDimensions(sourceWidth, sourceHeight);
  setCCDCanvasStackAspectRatio(displayDimensions.width, displayDimensions.height);
  const canvasDimensions = getCCDDisplayPixelCanvasDimensions(displayDimensions.width, displayDimensions.height);
  resizeCCDRenderCanvases(canvasDimensions.width, canvasDimensions.height, {
    updateAspectRatio: false,
    cssWidth: canvasDimensions.cssWidth,
    cssHeight: canvasDimensions.cssHeight,
    dpr: canvasDimensions.dpr
  });
  if (previousWidth !== canvasDimensions.width || previousHeight !== canvasDimensions.height) {
    ccdReusableImageData = null;
    ccdReusableImageDataWidth = 0;
    ccdReusableImageDataHeight = 0;
  }

  syncCCDTrackingRoiInputs({force: false});
  const visibleWindow = getCCDActiveZoomWindow(sourceWidth, sourceHeight);
  const range = getCCDActiveDisplayRange(raw, meta);
  const colormap = getCCDColormapName();
  const colormapLut = getCCDColormapLUT(colormap);

  let renderedWithWebGL = false;
  if (ccdWebGLRenderer) {
    try {
      setCCDRendererMode(true);
      renderedWithWebGL = ccdWebGLRenderer.render(
        raw, sourceWidth, sourceHeight, visibleWindow, range, colormap, colormapLut, isCCDRotate90CwEnabled()
      ) !== false;
      if (renderedWithWebGL) drawCCDOverlayFrame(sourceWidth, sourceHeight);
    } catch (err) {
      setCCDMessage(`WebGL texture render failed; switched to Canvas 2D fallback: ${err.message || err}`);
      ccdWebGLRenderer = null;
      setCCDRendererMode(false);
      const overlay = getCCDOverlayCanvas();
      if (overlay) overlay.hidden = true;
    }
  }

  if (!renderedWithWebGL) {
    setCCDRendererMode(false);
    clearCCDOverlayCanvas();
    renderCCDRawFrame2D(raw, meta, sourceWidth, sourceHeight, visibleWindow, range, colormap, colormapLut);
  }

  updateCCDZoomUI();
  if (typeof updateCCDDisplayHistogram === "function") updateCCDDisplayHistogram(raw, range);
}

function attachCCDCanvasInteractions() {
  const canvases = [getCCDFallbackCanvas(), getCCDOverlayCanvas()].filter(Boolean);
  if (!canvases.length) return;

  const clearHover = () => {
    setCCDHoverReadout(null);
  };

  const updateHoverFromEvent = event => {
    const renderMeta = getCCDRenderableMeta();
    if (!ccdLastRaw || !renderMeta) {
      clearHover();
      return null;
    }
    const canvas = event.currentTarget;
    const point = getCCDPointerCoordinates(event, canvas);
    if (!point) {
      clearHover();
      return null;
    }
    const {width: sourceWidth} = getCCDFrameDimensions(renderMeta);
    const idx = point.sourceY * sourceWidth + point.sourceX;
    const rawValue = ccdLastRaw[idx];
    setCCDHoverReadout(point, rawValue);
    return point;
  };

  canvases.forEach(canvas => {
    canvas.addEventListener("pointerdown", event => {
      if (!ccdLastRaw || !getCCDRenderableMeta()) return;
      const point = updateHoverFromEvent(event);
      if (!point) return;
      event.preventDefault();
      ccdIsSelectingZoom = true;
      ccdZoomSelectionStart = point;
      ccdZoomSelectionEnd = point;
      setCCDCanvasSelectingClass(true);
      try { canvas.setPointerCapture(event.pointerId); } catch (err) {}
      requestCCDRedraw();
    });

    canvas.addEventListener("pointermove", event => {
      const point = updateHoverFromEvent(event);
      if (!point || !ccdIsSelectingZoom) return;
      ccdZoomSelectionEnd = point;
      requestCCDRedraw();
    });

    canvas.addEventListener("pointerup", event => {
      if (!ccdIsSelectingZoom) return;
      event.preventDefault();
      finishCCDZoomSelection(event, canvas);
      try { canvas.releasePointerCapture(event.pointerId); } catch (err) {}
    });

    canvas.addEventListener("pointercancel", () => cancelCCDZoomSelection(canvas));

    canvas.addEventListener("mouseleave", () => {
      if (!ccdIsSelectingZoom) clearHover();
    });
  });
}
