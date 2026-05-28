function getCCDReusableImageData(ctx, width, height) {
  if (
    !ccdReusableImageData ||
    ccdReusableImageDataWidth !== width ||
    ccdReusableImageDataHeight !== height
  ) {
    ccdReusableImageData = ctx.createImageData(width, height);
    ccdReusableImageDataWidth = width;
    ccdReusableImageDataHeight = height;
  }
  return ccdReusableImageData;
}

function getCCDFallbackCanvas() {
  return byId("ccdCanvas");
}

function getCCDWebGLCanvas() {
  return byId("ccdWebGLCanvas");
}

function getCCDOverlayCanvas() {
  return byId("ccdOverlayCanvas");
}

function isCCDWebGLRendererActive() {
  const canvas = getCCDWebGLCanvas();
  return Boolean(ccdWebGLRenderer && canvas && !canvas.hidden);
}

function setCCDRendererMode(useWebGL) {
  const fallbackCanvas = getCCDFallbackCanvas();
  const webglCanvas = getCCDWebGLCanvas();
  const overlayCanvas = getCCDOverlayCanvas();
  const enabled = Boolean(useWebGL && ccdWebGLRenderer && webglCanvas);

  if (fallbackCanvas) fallbackCanvas.hidden = enabled;
  if (webglCanvas) webglCanvas.hidden = !enabled;
  if (overlayCanvas) overlayCanvas.hidden = !enabled;

  const message = enabled
    ? "CCD renderer: WebGL texture mode enabled; CSS×DPR drawing buffer + exact area-weighted raw binning; Canvas 2D remains the fallback."
    : "CCD renderer: using Canvas 2D fallback.";
  if (message !== ccdLastRendererModeMessage) {
    ccdLastRendererModeMessage = message;
    setCCDMessage(message);
  }
}

function getCCDDisplayCanvasDimensions(sourceWidth, sourceHeight) {
  const safeSourceWidth = Math.max(1, Math.floor(sourceWidth));
  const safeSourceHeight = Math.max(1, Math.floor(sourceHeight));
  if (isCCDRotate90CwEnabled()) {
    return {width: safeSourceHeight, height: safeSourceWidth};
  }
  return {width: safeSourceWidth, height: safeSourceHeight};
}

function setCCDCanvasStackAspectRatio(width, height) {
  const stack = document.querySelector(".ccd-canvas-stack");
  if (!stack) return;
  const safeWidth = Math.max(1, Math.floor(width));
  const safeHeight = Math.max(1, Math.floor(height));
  stack.style.aspectRatio = `${safeWidth} / ${safeHeight}`;
}

function getCCDActualDevicePixelRatio() {
  const value = Number(window.devicePixelRatio) || 1;
  return Math.max(1, value);
}

function getCCDDevicePixelRatio() {
  return clampCCDNumber(getCCDActualDevicePixelRatio(), 1, CCD_CANVAS_DPR_MAX);
}

function formatCCDDprNumber(value) {
  const numberValue = Number(value);
  if (!Number.isFinite(numberValue) || numberValue <= 0) return "—";
  return numberValue.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

function formatCCDDprValue(actualDpr, renderDpr = actualDpr) {
  const actual = Number(actualDpr);
  const render = Number(renderDpr);
  if (!Number.isFinite(actual) || actual <= 0) return "—";
  if (Number.isFinite(render) && render > 0 && Math.abs(actual - render) > 0.01) {
    return `${formatCCDDprNumber(actual)} / ${formatCCDDprNumber(render)}`;
  }
  return formatCCDDprNumber(actual);
}

function formatCCDIntegerSize(width, height) {
  const safeWidth = Math.max(1, Math.round(Number(width) || 1));
  const safeHeight = Math.max(1, Math.round(Number(height) || 1));
  return `${safeWidth} × ${safeHeight}`;
}

function formatCCDPixelFootprint(value) {
  const numberValue = Number(value);
  if (!Number.isFinite(numberValue) || numberValue <= 0) return "—";
  if (numberValue >= 10) return numberValue.toFixed(1).replace(/\.0$/, "");
  if (numberValue >= 2) return numberValue.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
  return numberValue.toFixed(3).replace(/0+$/, "").replace(/\.$/, "");
}

function getCCDPixelStatusInfo(meta = null) {
  const renderMeta = meta || (typeof getCCDRenderableMeta === "function" ? getCCDRenderableMeta() : null);
  const rawDimensions = typeof getCCDFrameDimensions === "function"
    ? getCCDFrameDimensions(renderMeta)
    : {width: 1024, height: 1024};
  const displayDimensions = getCCDDisplayCanvasDimensions(rawDimensions.width, rawDimensions.height);
  const canvasDimensions = getCCDDisplayPixelCanvasDimensions(displayDimensions.width, displayDimensions.height);
  const actualDpr = getCCDActualDevicePixelRatio();
  const areaBinOutputWidth = CCD_AREA_BIN_FOOTPRINT_USES_CSS_PIXELS
    ? Math.max(1, Number(canvasDimensions.cssWidth) || 1)
    : Math.max(1, Number(canvasDimensions.width) || 1);
  const areaBinOutputHeight = CCD_AREA_BIN_FOOTPRINT_USES_CSS_PIXELS
    ? Math.max(1, Number(canvasDimensions.cssHeight) || 1)
    : Math.max(1, Number(canvasDimensions.height) || 1);
  const visibleWindow = typeof getCCDActiveZoomWindow === "function"
    ? getCCDActiveZoomWindow(rawDimensions.width, rawDimensions.height)
    : {x0: 0, y0: 0, x1: rawDimensions.width, y1: rawDimensions.height};
  const visibleWidth = Math.max(1, Number(visibleWindow.x1) - Number(visibleWindow.x0));
  const visibleHeight = Math.max(1, Number(visibleWindow.y1) - Number(visibleWindow.y0));
  const rotate90Cw = typeof isCCDRotate90CwEnabled === "function" && isCCDRotate90CwEnabled();
  const footprintWidth = rotate90Cw
    ? visibleWidth / areaBinOutputHeight
    : visibleWidth / areaBinOutputWidth;
  const footprintHeight = rotate90Cw
    ? visibleHeight / areaBinOutputWidth
    : visibleHeight / areaBinOutputHeight;
  const usesAreaBin = CCD_WEBGL_AREA_BIN_ENABLED && (footprintWidth > 1.0001 || footprintHeight > 1.0001);
  return {
    displayWidth: canvasDimensions.cssWidth,
    displayHeight: canvasDimensions.cssHeight,
    renderWidth: canvasDimensions.width,
    renderHeight: canvasDimensions.height,
    dpr: canvasDimensions.dpr,
    actualDpr,
    rawDimensions,
    areaBinOutputWidth,
    areaBinOutputHeight,
    footprintWidth,
    footprintHeight,
    usesAreaBin
  };
}

function formatCCDAreaBinStatusValue(status) {
  if (!status || !status.usesAreaBin) return "nearest";
  return formatCCDIntegerSize(status.areaBinOutputWidth, status.areaBinOutputHeight);
}

function updateCCDImageStatusGeometry(meta = null) {
  const status = getCCDPixelStatusInfo(meta);
  setText("ccdDisplayPixels", formatCCDIntegerSize(status.displayWidth, status.displayHeight));
  setText("ccdAreaBinSize", formatCCDAreaBinStatusValue(status));
  setText("ccdRawImageSize", formatCCDIntegerSize(status.rawDimensions.width, status.rawDimensions.height));
  setText("ccdDprValue", formatCCDDprValue(status.actualDpr, status.dpr));
}

function getCCDDisplayPixelCanvasDimensions(displayWidth, displayHeight) {
  const safeDisplayWidth = Math.max(1, Math.floor(displayWidth));
  const safeDisplayHeight = Math.max(1, Math.floor(displayHeight));
  if (!CCD_RENDER_TO_DISPLAY_PIXELS) {
    return {width: safeDisplayWidth, height: safeDisplayHeight, cssWidth: safeDisplayWidth, cssHeight: safeDisplayHeight, dpr: 1};
  }

  const stack = document.querySelector(".ccd-canvas-stack");
  const dpr = getCCDDevicePixelRatio();
  if (!stack) {
    return {
      width: Math.max(1, Math.round(safeDisplayWidth * dpr)),
      height: Math.max(1, Math.round(safeDisplayHeight * dpr)),
      cssWidth: safeDisplayWidth,
      cssHeight: safeDisplayHeight,
      dpr
    };
  }

  const rect = stack.getBoundingClientRect();
  let cssWidth = rect.width;
  let cssHeight = rect.height;

  if (!Number.isFinite(cssWidth) || cssWidth <= 0) cssWidth = safeDisplayWidth;
  if (!Number.isFinite(cssHeight) || cssHeight <= 0) {
    cssHeight = cssWidth * safeDisplayHeight / safeDisplayWidth;
  }

  const outWidth = Math.max(1, Math.round(cssWidth * dpr));
  const outHeight = Math.max(1, Math.round(cssHeight * dpr));

  return {
    width: outWidth,
    height: outHeight,
    cssWidth,
    cssHeight,
    dpr
  };
}

function getCCDExactAreaBinGrid(footprintWidth, footprintHeight) {
  // A destination pixel covers a continuous rectangle in source-pixel
  // coordinates.  If the rectangle width is W, arbitrary sub-pixel alignment
  // can overlap at most ceil(W) + 1 source columns.  The shader program is
  // compiled with exactly this loop bound so small down-sampling remains fast,
  // while still integrating all overlapped source pixels.
  const neededX = Math.ceil(Math.max(1, Number(footprintWidth) || 1)) + 1;
  const neededY = Math.ceil(Math.max(1, Number(footprintHeight) || 1)) + 1;
  return {
    x: clampCCDNumber(neededX, 1, CCD_AREA_BIN_MAX_GRID),
    y: clampCCDNumber(neededY, 1, CCD_AREA_BIN_MAX_GRID),
    neededX,
    neededY,
    exact: neededX <= CCD_AREA_BIN_MAX_GRID && neededY <= CCD_AREA_BIN_MAX_GRID
  };
}

function handleCCDDisplayGeometryChange() {
  ccdLastDevicePixelRatio = getCCDDevicePixelRatio();
  updateCCDImageStatusGeometry();
  requestCCDRedraw();
}

function installCCDDprChangeWatcher() {
  if (!window.matchMedia) return;
  if (ccdDprMediaQuery && ccdDprMediaQueryHandler) {
    if (ccdDprMediaQuery.removeEventListener) {
      ccdDprMediaQuery.removeEventListener("change", ccdDprMediaQueryHandler);
    } else if (ccdDprMediaQuery.removeListener) {
      ccdDprMediaQuery.removeListener(ccdDprMediaQueryHandler);
    }
  }

  ccdLastDevicePixelRatio = getCCDDevicePixelRatio();
  ccdDprMediaQuery = window.matchMedia(`(resolution: ${ccdLastDevicePixelRatio}dppx)`);
  ccdDprMediaQueryHandler = () => {
    installCCDDprChangeWatcher();
    handleCCDDisplayGeometryChange();
  };

  if (ccdDprMediaQuery.addEventListener) {
    ccdDprMediaQuery.addEventListener("change", ccdDprMediaQueryHandler);
  } else if (ccdDprMediaQuery.addListener) {
    ccdDprMediaQuery.addListener(ccdDprMediaQueryHandler);
  }
}

function initializeCCDResponsiveRenderingWatchers() {
  window.addEventListener("resize", handleCCDDisplayGeometryChange);
  const stack = document.querySelector(".ccd-canvas-stack");
  if (stack && window.ResizeObserver && !ccdCanvasResizeObserver) {
    ccdCanvasResizeObserver = new ResizeObserver(() => handleCCDDisplayGeometryChange());
    ccdCanvasResizeObserver.observe(stack);
  }
  installCCDDprChangeWatcher();
}

function resizeCCDRenderCanvases(width, height, options = {}) {
  const safeWidth = Math.max(1, Math.floor(width));
  const safeHeight = Math.max(1, Math.floor(height));
  const cssWidth = Math.max(1, Number(options.cssWidth) || safeWidth);
  const cssHeight = Math.max(1, Number(options.cssHeight) || safeHeight);
  const dpr = Math.max(1, Number(options.dpr) || (safeWidth / cssWidth) || 1);
  [getCCDFallbackCanvas(), getCCDWebGLCanvas(), getCCDOverlayCanvas()].forEach(canvas => {
    if (!canvas) return;
    if (canvas.width !== safeWidth) canvas.width = safeWidth;
    if (canvas.height !== safeHeight) canvas.height = safeHeight;
    canvas._ccdCssWidth = cssWidth;
    canvas._ccdCssHeight = cssHeight;
    canvas._ccdDpr = dpr;
  });
  if (options.updateAspectRatio !== false) setCCDCanvasStackAspectRatio(safeWidth, safeHeight);
  updateCCDImageStatusGeometry();
}

function getCCDAreaBinFootprintOutputDimensions(canvas) {
  const width = Math.max(1, canvas && canvas.width ? canvas.width : 1);
  const height = Math.max(1, canvas && canvas.height ? canvas.height : 1);
  if (!CCD_AREA_BIN_FOOTPRINT_USES_CSS_PIXELS) {
    return {width, height};
  }
  const cssWidth = Math.max(1, Number(canvas && canvas._ccdCssWidth) || width);
  const cssHeight = Math.max(1, Number(canvas && canvas._ccdCssHeight) || height);
  return {width: cssWidth, height: cssHeight};
}

function clearCCDOverlayCanvas() {
  const overlayCanvas = getCCDOverlayCanvas();
  if (!overlayCanvas) return null;
  const ctx = overlayCanvas.getContext("2d");
  if (!ctx) return null;
  ctx.clearRect(0, 0, overlayCanvas.width, overlayCanvas.height);
  return {canvas: overlayCanvas, ctx};
}

function setCCDCanvasSelectingClass(enabled) {
  [getCCDFallbackCanvas(), getCCDOverlayCanvas()].forEach(canvas => {
    if (!canvas) return;
    canvas.classList.toggle("is-selecting-zoom", Boolean(enabled));
  });
}

function drawCCDOverlayFrame(sourceWidth, sourceHeight) {
  if (!isCCDWebGLRendererActive()) return;
  const overlay = clearCCDOverlayCanvas();
  if (!overlay) return;
  if (isCCDTrackingRoiEnabled()) {
    drawCCDTrackingRoiOverlay(overlay.ctx, overlay.canvas, sourceWidth, sourceHeight);
  }
  if (ccdTrackSpotCenterEnabled) {
    drawCCDSpotCenterOverlay(overlay.ctx, overlay.canvas, ccdTrackedSpotCenter, sourceWidth, sourceHeight);
  }
  if (isCCDManualMarkerVisible()) {
    drawCCDManualMarkerOverlay(overlay.ctx, overlay.canvas, ccdManualMarker, sourceWidth, sourceHeight);
  }
  drawCCDSelectionOverlay(overlay.ctx, overlay.canvas);
}

