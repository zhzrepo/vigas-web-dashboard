// Zoom geometry, canvas snapshot, and raw 16-bit PNG export helpers.

function getCCDFrameDimensions(meta = null) {
  return {
    width: Math.max(1, Number(meta?.width) || 1024),
    height: Math.max(1, Number(meta?.height) || 1024)
  };
}

function getCCDRenderableMeta() {
  return ccdLastFrameMeta || ccdLastMeta;
}

function getCCDActiveZoomWindow(width, height) {
  if (!ccdZoomWindow) return {x0: 0, y0: 0, x1: width, y1: height};

  const x0 = clampCCDNumber(Math.floor(ccdZoomWindow.x0), 0, Math.max(0, width - 1));
  const y0 = clampCCDNumber(Math.floor(ccdZoomWindow.y0), 0, Math.max(0, height - 1));
  const x1 = clampCCDNumber(Math.ceil(ccdZoomWindow.x1), x0 + 1, width);
  const y1 = clampCCDNumber(Math.ceil(ccdZoomWindow.y1), y0 + 1, height);

  if (x1 <= x0 || y1 <= y0 || (x0 === 0 && y0 === 0 && x1 === width && y1 === height)) {
    ccdZoomWindow = null;
    return {x0: 0, y0: 0, x1: width, y1: height};
  }
  return {x0, y0, x1, y1};
}

function isCCDZoomed(width = null, height = null) {
  if (!ccdZoomWindow) return false;
  if (!Number.isFinite(width) || !Number.isFinite(height)) return true;
  const zoom = getCCDActiveZoomWindow(width, height);
  return zoom.x0 !== 0 || zoom.y0 !== 0 || zoom.x1 !== width || zoom.y1 !== height;
}

function updateCCDZoomUI() {
  const dimensions = getCCDFrameDimensions(getCCDRenderableMeta());
  const zoomed = isCCDZoomed(dimensions.width, dimensions.height);
  const resetBtn = byId("ccdResetZoomBtn");
  if (resetBtn) resetBtn.disabled = !zoomed;
}

function resetCCDZoom() {
  ccdZoomWindow = null;
  ccdIsSelectingZoom = false;
  ccdZoomSelectionStart = null;
  ccdZoomSelectionEnd = null;
  setCCDCanvasSelectingClass(false);
  updateCCDZoomUI();
  saveCCDViewerState({zoomWindow: null});
  requestCCDRedraw();
}

function convertCCDCanvasToSourcePoint(canvasX, canvasY, canvasWidth, canvasHeight, sourceWidth, sourceHeight) {
  const zoom = getCCDActiveZoomWindow(sourceWidth, sourceHeight);
  const visibleWidth = Math.max(1, zoom.x1 - zoom.x0);
  const visibleHeight = Math.max(1, zoom.y1 - zoom.y0);
  const relX = clampCCDNumber((canvasX + 0.5) / Math.max(1, canvasWidth), 0, 1);
  const relY = clampCCDNumber((canvasY + 0.5) / Math.max(1, canvasHeight), 0, 1);
  // The CCD image is displayed with the coordinate origin at the lower-left.
  // Canvas Y still grows downward, so convert pointer Y to an upward-growing
  // display coordinate before mapping back to the raw source pixel.
  const relYFromBottom = 1 - relY;

  let sourceX;
  let sourceY;
  if (isCCDRotate90CwEnabled()) {
    // Sequence: first display the source in the lower-left coordinate system
    // (vertical flip), then rotate that lower-left-oriented image 90° clockwise.
    sourceX = Math.floor(zoom.x0 + relY * visibleWidth);
    sourceY = Math.floor(zoom.y0 + relX * visibleHeight);
  } else {
    sourceX = Math.floor(zoom.x0 + relX * visibleWidth);
    sourceY = Math.floor(zoom.y0 + relYFromBottom * visibleHeight);
  }

  return {
    sourceX: clampCCDNumber(sourceX, 0, sourceWidth - 1),
    sourceY: clampCCDNumber(sourceY, 0, sourceHeight - 1)
  };
}

function convertCCDSourceToDisplayPoint(sourceX, sourceY, sourceWidth, sourceHeight) {
  const safeSourceWidth = Math.max(1, Number(sourceWidth) || 1);
  const safeSourceHeight = Math.max(1, Number(sourceHeight) || 1);
  const x = clampCCDNumber(Number(sourceX), 0, safeSourceWidth - 1);
  const y = clampCCDNumber(Number(sourceY), 0, safeSourceHeight - 1);

  if (isCCDRotate90CwEnabled()) {
    return {
      displayX: clampCCDNumber(y, 0, safeSourceHeight - 1),
      displayY: clampCCDNumber((safeSourceWidth - 1) - x, 0, safeSourceWidth - 1),
      displayWidth: safeSourceHeight,
      displayHeight: safeSourceWidth
    };
  }

  return {
    displayX: x,
    displayY: y,
    displayWidth: safeSourceWidth,
    displayHeight: safeSourceHeight
  };
}

function getCCDDisplayPointFromSource(sourceX, sourceY, meta = null) {
  const renderMeta = meta || getCCDRenderableMeta();
  if (!renderMeta) return null;
  const {width, height} = getCCDFrameDimensions(renderMeta);
  return convertCCDSourceToDisplayPoint(sourceX, sourceY, width, height);
}

function convertCCDDisplayToSourcePoint(displayX, displayY, sourceWidth, sourceHeight) {
  const safeSourceWidth = Math.max(1, Number(sourceWidth) || 1);
  const safeSourceHeight = Math.max(1, Number(sourceHeight) || 1);
  const displayWidth = isCCDRotate90CwEnabled() ? safeSourceHeight : safeSourceWidth;
  const displayHeight = isCCDRotate90CwEnabled() ? safeSourceWidth : safeSourceHeight;
  const x = clampCCDNumber(Number(displayX), 0, displayWidth - 1);
  const y = clampCCDNumber(Number(displayY), 0, displayHeight - 1);

  if (isCCDRotate90CwEnabled()) {
    return {
      sourceX: clampCCDNumber((safeSourceWidth - 1) - y, 0, safeSourceWidth - 1),
      sourceY: clampCCDNumber(x, 0, safeSourceHeight - 1)
    };
  }

  return {
    sourceX: clampCCDNumber(x, 0, safeSourceWidth - 1),
    sourceY: clampCCDNumber(y, 0, safeSourceHeight - 1)
  };
}

function convertCCDSourceToCanvasPoint(sourceX, sourceY, canvasWidth, canvasHeight, sourceWidth, sourceHeight) {
  const zoom = getCCDActiveZoomWindow(sourceWidth, sourceHeight);
  const visibleWidth = Math.max(1, zoom.x1 - zoom.x0);
  const visibleHeight = Math.max(1, zoom.y1 - zoom.y0);
  let canvasX;
  let canvasY;

  if (isCCDRotate90CwEnabled()) {
    canvasX = ((sourceY + 0.5 - zoom.y0) / visibleHeight) * canvasWidth;
    canvasY = ((sourceX + 0.5 - zoom.x0) / visibleWidth) * canvasHeight;
  } else {
    canvasX = ((sourceX + 0.5 - zoom.x0) / visibleWidth) * canvasWidth;
    canvasY = (1 - ((sourceY + 0.5 - zoom.y0) / visibleHeight)) * canvasHeight;
  }
  return {canvasX, canvasY};
}

function getCCDCanvasDisplayedImageRect(canvas) {
  const rect = canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;

  const intrinsicWidth = Math.max(1, Number(canvas.width) || rect.width);
  const intrinsicHeight = Math.max(1, Number(canvas.height) || rect.height);
  const objectFit = window.getComputedStyle ? (window.getComputedStyle(canvas).objectFit || "fill") : "fill";

  if (objectFit !== "contain" && objectFit !== "scale-down") {
    return {left: rect.left, top: rect.top, width: rect.width, height: rect.height};
  }

  const scale = Math.min(rect.width / intrinsicWidth, rect.height / intrinsicHeight);
  const contentWidth = intrinsicWidth * scale;
  const contentHeight = intrinsicHeight * scale;
  return {
    left: rect.left + (rect.width - contentWidth) / 2,
    top: rect.top + (rect.height - contentHeight) / 2,
    width: contentWidth,
    height: contentHeight
  };
}

function getCCDPointerCoordinates(event, canvas) {
  const renderMeta = getCCDRenderableMeta();
  if (!canvas || !renderMeta) return null;
  const imageRect = getCCDCanvasDisplayedImageRect(canvas);
  if (!imageRect || imageRect.width <= 0 || imageRect.height <= 0) return null;

  const cssX = clampCCDNumber(event.clientX - imageRect.left, 0, Math.max(0, imageRect.width));
  const cssY = clampCCDNumber(event.clientY - imageRect.top, 0, Math.max(0, imageRect.height));
  const canvasX = clampCCDNumber(
    Math.floor(cssX * canvas.width / imageRect.width),
    0,
    Math.max(0, canvas.width - 1)
  );
  const canvasY = clampCCDNumber(
    Math.floor(cssY * canvas.height / imageRect.height),
    0,
    Math.max(0, canvas.height - 1)
  );
  const {width: sourceWidth, height: sourceHeight} = getCCDFrameDimensions(renderMeta);
  const {sourceX, sourceY} = convertCCDCanvasToSourcePoint(
    canvasX, canvasY, canvas.width, canvas.height, sourceWidth, sourceHeight
  );
  const displayPoint = convertCCDSourceToDisplayPoint(sourceX, sourceY, sourceWidth, sourceHeight);
  return {canvasX, canvasY, cssX, cssY, sourceX, sourceY, ...displayPoint};
}

