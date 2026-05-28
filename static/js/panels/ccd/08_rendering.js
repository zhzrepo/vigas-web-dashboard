// Canvas/WebGL rendering, color maps, overlays, and pointer interactions.

const CCD_RENDER_TO_DISPLAY_PIXELS = true;
const CCD_WEBGL_AREA_BIN_ENABLED = true;
const CCD_AREA_BIN_MAX_GRID = 64;
const CCD_CANVAS_DPR_MAX = 2;
// Use the CSS display size, not the DPR-expanded drawing-buffer size, to
// determine the raw-source footprint used by exact area-weighted binning.
// This keeps the amount of low-pass filtering stable when the browser page
// zoom changes window.devicePixelRatio; otherwise zooming in raises the
// drawing-buffer resolution, shrinks the raw footprint, and can make EMCCD
// shot noise / single-pixel structure reappear as false clumps.
const CCD_AREA_BIN_FOOTPRINT_USES_CSS_PIXELS = true;

function drawCCDIdleCanvas() {
  const fallbackCanvas = getCCDFallbackCanvas();
  if (!fallbackCanvas) return;
  const width = fallbackCanvas.width || 1024;
  const height = fallbackCanvas.height || 1024;
  const displayDimensions = getCCDDisplayCanvasDimensions(width, height);
  setCCDCanvasStackAspectRatio(displayDimensions.width, displayDimensions.height);
  const canvasDimensions = getCCDDisplayPixelCanvasDimensions(displayDimensions.width, displayDimensions.height);
  resizeCCDRenderCanvases(canvasDimensions.width, canvasDimensions.height, {
    updateAspectRatio: false,
    cssWidth: canvasDimensions.cssWidth,
    cssHeight: canvasDimensions.cssHeight,
    dpr: canvasDimensions.dpr
  });
  ccdTrackedSpotCenter = null;
  setCCDSpotCenterStatus(null);

  const drawIdleText = (ctx, canvas) => {
    const gradient = ctx.createLinearGradient(0, 0, canvas.width, canvas.height);
    gradient.addColorStop(0, "#020617");
    gradient.addColorStop(1, "#1e293b");
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "rgba(226, 232, 240, 0.72)";
    ctx.font = "28px system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Camera preview ready", canvas.width / 2, canvas.height / 2 - 10);
    ctx.font = "18px system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
    ctx.fillText("Click Connect first, then Start Live to receive frames", canvas.width / 2, canvas.height / 2 + 28);
  };

  if (ccdWebGLRenderer) {
    setCCDRendererMode(true);
    ccdWebGLRenderer.clear();
    const overlay = clearCCDOverlayCanvas();
    if (overlay) drawIdleText(overlay.ctx, overlay.canvas);
    return;
  }

  setCCDRendererMode(false);
  const ctx = fallbackCanvas.getContext("2d");
  if (!ctx) return;
  ctx.clearRect(0, 0, fallbackCanvas.width, fallbackCanvas.height);
  drawIdleText(ctx, fallbackCanvas);
}

function getCCDBackendDisplayRange(meta = null) {
  if (!meta) return null;
  const analysis = meta.analysis || {};
  const minValue = Number(meta.display_vmin ?? meta.vmin_auto ?? analysis.display_vmin);
  const maxValue = Number(meta.display_vmax ?? meta.vmax_auto ?? analysis.display_vmax);
  if (Number.isFinite(minValue) && Number.isFinite(maxValue) && maxValue > minValue) {
    return {minValue, maxValue};
  }
  const isFrameMeta = meta.type === "frame_meta" || meta === ccdLastFrameMeta;
  const frameMin = Number(meta.min);
  const frameMax = Number(meta.max);
  if (isFrameMeta && Number.isFinite(frameMin) && Number.isFinite(frameMax) && frameMax > frameMin) {
    return {minValue: frameMin, maxValue: frameMax};
  }
  return null;
}

function getCCDActiveDisplayRange(raw, meta = null) {
  if (isCCDAutoScaleEnabled()) {
    const backendRange = getCCDBackendDisplayRange(meta);
    if (backendRange) {
      ccdCurrentDisplayRange = backendRange;
      setCCDDisplayRangeInputs(ccdCurrentDisplayRange);
      return ccdCurrentDisplayRange;
    }
    // Fallback only for status-only frames before backend analysis metadata is available.
    return ccdCurrentDisplayRange;
  }
  ccdCurrentDisplayRange = getCCDManualRange();
  return ccdCurrentDisplayRange;
}

