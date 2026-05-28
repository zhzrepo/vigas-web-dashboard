// Small UI/status helpers and settings payload builders.

function setCCDState(state) {
  setText("ccdStatePill", state || "STOPPED");
}

function setCCDConnectionState(state) {
  setText("ccdConnectStatePill", state || "DISCONNECTED");
}

function setCCDBadge(textValue) {
  // Message header status badge was removed from the CCD UI.
  // Keep this no-op so existing acquisition/status flow stays unchanged.
}

function renderCCDMessageLog() {
  const el = byId("ccdWsMessage");
  if (!el) return;
  el.textContent = ccdMessageLog.length ? ccdMessageLog.join("\n") : "";
  el.scrollTop = el.scrollHeight;
}

function setCCDMessage(textValue) {
  if (textValue === null || textValue === undefined || textValue === "") return;
  const message = String(textValue);
  if (message === ccdLastMessageText) return;
  ccdLastMessageText = message;
  const stamp = new Date().toLocaleTimeString([], {hour12: false});
  ccdMessageLog.push(`[${stamp}] ${message}`);
  if (ccdMessageLog.length > CCD_MESSAGE_LOG_LIMIT) {
    ccdMessageLog = ccdMessageLog.slice(-CCD_MESSAGE_LOG_LIMIT);
  }
  renderCCDMessageLog();
}

function getCCDSingleShotEstimatedDurationMs() {
  const exposureEl = byId("ccdExposureMs");
  const exposureMs = Number(exposureEl ? exposureEl.value : NaN);
  const safeExposureMs = Number.isFinite(exposureMs) && exposureMs > 0 ? exposureMs : 100;
  const readoutMarginMs = Math.max(250, Math.min(1500, safeExposureMs * 0.05));
  return Math.max(800, safeExposureMs + readoutMarginMs);
}

function setCCDSingleShotProgress(percentValue, labelText = "Single Shot", {hidden = false} = {}) {
  const wrap = byId("ccdSingleShotProgress");
  const label = byId("ccdSingleShotProgressLabel");
  const percent = byId("ccdSingleShotProgressPercent");
  const bar = byId("ccdSingleShotProgressBar");
  const track = wrap ? wrap.querySelector(".ccd-single-shot-progress-track") : null;
  const clampedPercent = Math.max(0, Math.min(100, Number(percentValue) || 0));
  if (wrap) wrap.hidden = Boolean(hidden);
  if (label) label.textContent = labelText || "Single Shot";
  if (percent) percent.textContent = `${Math.round(clampedPercent)}%`;
  if (bar) bar.style.width = `${clampedPercent}%`;
  if (track) track.setAttribute("aria-valuenow", String(Math.round(clampedPercent)));
}

function clearCCDSingleShotProgressTimers() {
  if (ccdSingleShotProgressTimer) {
    window.clearInterval(ccdSingleShotProgressTimer);
    ccdSingleShotProgressTimer = null;
  }
  if (ccdSingleShotProgressHideTimer) {
    window.clearTimeout(ccdSingleShotProgressHideTimer);
    ccdSingleShotProgressHideTimer = null;
  }
}

function startCCDSingleShotProgress() {
  clearCCDSingleShotProgressTimers();
  ccdSingleShotProgressStartedAt = Date.now();
  ccdSingleShotProgressDurationMs = getCCDSingleShotEstimatedDurationMs();
  setCCDSingleShotProgress(0, "Single Shot exposure");
  ccdSingleShotProgressTimer = window.setInterval(() => {
    const elapsed = Date.now() - ccdSingleShotProgressStartedAt;
    const fraction = elapsed / Math.max(1, ccdSingleShotProgressDurationMs);
    // Do not show 100% until an actual frame arrives from the WebSocket.
    const estimatedPercent = Math.min(95, fraction * 100);
    const label = estimatedPercent >= 95 ? "Waiting for frame" : "Single Shot exposure";
    setCCDSingleShotProgress(estimatedPercent, label);
  }, 120);
}

function completeCCDSingleShotProgress() {
  clearCCDSingleShotProgressTimers();
  setCCDSingleShotProgress(100, "Single Shot completed");
  ccdSingleShotProgressHideTimer = window.setTimeout(() => {
    setCCDSingleShotProgress(0, "Single Shot", {hidden: true});
    ccdSingleShotProgressHideTimer = null;
  }, 1500);
}

function resetCCDSingleShotProgress({hidden = true, labelText = "Single Shot"} = {}) {
  clearCCDSingleShotProgressTimers();
  setCCDSingleShotProgress(0, labelText, {hidden});
}

function getCCDCameraModel(meta = null) {
  if (!meta) return "—";
  return meta.camera_model || meta.model || meta.cameraName || meta.camera_name || "—";
}

function getCCDCameraType(meta = null) {
  if (!meta) return "—";
  return meta.camera_type || meta.sensor_type || "—";
}

function getCCDBitDepth(meta = null) {
  if (!meta) return null;
  const explicit = meta.bit_depth ?? meta.bitDepth;
  if (Number.isFinite(Number(explicit))) return Number(explicit);
  if (String(meta.dtype || "").toLowerCase() === "uint16") return 16;
  if (String(meta.dtype || "").toLowerCase() === "uint8") return 8;
  return null;
}

function getCCDSensorSize(meta = null) {
  if (!meta) return null;
  if (Array.isArray(meta.sensor_size) && meta.sensor_size.length >= 2) {
    return `${meta.sensor_size[0]} × ${meta.sensor_size[1]}`;
  }
  if (Number.isFinite(Number(meta.width)) && Number.isFinite(Number(meta.height))) {
    return `${Number(meta.width)} × ${Number(meta.height)}`;
  }
  return null;
}

function formatCCDCameraIdentityMessage(meta = null) {
  if (!meta) return "";
  const model = getCCDCameraModel(meta);
  const type = getCCDCameraType(meta);
  const connection = meta.connected === true ? "CONNECTED" : "DISCONNECTED";
  const sensor = getCCDSensorSize(meta);
  const bitDepth = getCCDBitDepth(meta);
  const lines = [
    `Camera model: ${model}`,
    `Camera type: ${type}`,
    `Connection: ${connection}`
  ];
  if (sensor) lines.push(`Sensor size: ${sensor}`);
  if (bitDepth) lines.push(`Bit depth: ${bitDepth}`);
  return lines.join("\n");
}

function maybeLogCCDCameraIdentity(meta = null) {
  if (!meta) return;
  const signature = [
    getCCDCameraModel(meta),
    getCCDCameraType(meta),
    getCCDSensorSize(meta) || "",
    getCCDBitDepth(meta) || "",
    meta.connected === true ? "1" : "0",
    meta.active_source || meta.camera_source || "",
    meta.agent_host || "",
    meta.agent_port || ""
  ].join("|");
  if (signature === ccdLastIdentitySignature) return;
  ccdLastIdentitySignature = signature;
  setCCDMessage(formatCCDCameraIdentityMessage(meta));
}

function getCCDSourceRawValueAt(x, y, meta = null) {
  const renderMeta = meta || (typeof getCCDRenderableMeta === "function" ? getCCDRenderableMeta() : ccdLastMeta);
  if (!ccdLastRaw || !renderMeta) return null;
  const {width, height} = getCCDFrameDimensions(renderMeta);
  const sourceX = clampCCDNumber(Math.round(Number(x)), 0, width - 1);
  const sourceY = clampCCDNumber(Math.round(Number(y)), 0, height - 1);
  if (!Number.isFinite(sourceX) || !Number.isFinite(sourceY)) return null;
  const idx = sourceY * width + sourceX;
  if (idx < 0 || idx >= ccdLastRaw.length) return null;
  const value = ccdLastRaw[idx];
  return Number.isFinite(Number(value)) ? Number(value) : null;
}

function formatCCDPointCoordinate(value, digits = 1) {
  const numberValue = Number(value);
  if (!Number.isFinite(numberValue)) return "—";
  return numberValue.toFixed(digits);
}

function getCCDStatusDisplayPointFromSource(x, y, meta = null) {
  if (typeof getCCDDisplayPointFromSource !== "function") {
    return {displayX: Number(x), displayY: Number(y)};
  }
  return getCCDDisplayPointFromSource(x, y, meta) || {displayX: Number(x), displayY: Number(y)};
}

function refreshCCDCoordinateStatusBoxes() {
  setCCDSpotCenterStatus(ccdTrackedSpotCenter);
  setCCDManualMarkerStatus(ccdManualMarker);
  if (typeof syncCCDTrackingRoiInputs === "function") syncCCDTrackingRoiInputs({force: false});
  setCCDHoverReadout(null);
}

function setCCDSpotCenterStatus(center = null) {
  const el = byId("ccdSpotCenterStatus");
  if (!el) return;
  const centerToShow = center || ccdTrackedSpotCenter;
  if (!ccdTrackSpotCenterEnabled) {
    el.hidden = true;
    return;
  }

  el.hidden = false;
  if (!centerToShow || !Number.isFinite(Number(centerToShow.x)) || !Number.isFinite(Number(centerToShow.y))) {
    el.textContent = "Center : (—, —, —)";
    return;
  }

  const adu = getCCDSourceRawValueAt(centerToShow.x, centerToShow.y);
  const aduText = adu === null ? "—" : String(adu);
  const displayPoint = getCCDStatusDisplayPointFromSource(centerToShow.x, centerToShow.y);
  el.textContent = `Center : (${formatCCDPointCoordinate(displayPoint.displayX)}, ${formatCCDPointCoordinate(displayPoint.displayY)}, ${aduText})`;
}

function setCCDManualMarkerStatus(marker = null) {
  const el = byId("ccdManualMarkerStatus");
  if (!el) return;
  const markerToShow = marker || ccdManualMarker;
  if (!ccdManualMarkerVisible) {
    el.hidden = true;
    return;
  }

  el.hidden = false;
  if (!markerToShow || !Number.isFinite(Number(markerToShow.x)) || !Number.isFinite(Number(markerToShow.y))) {
    el.textContent = "Marker : (—, —)";
    return;
  }

  const displayPoint = getCCDStatusDisplayPointFromSource(markerToShow.x, markerToShow.y);
  el.textContent = `Marker : (${Math.round(Number(displayPoint.displayX))}, ${Math.round(Number(displayPoint.displayY))})`;
}

function setCCDHoverReadout(point = null, rawValue = null) {
  if (!point) {
    setText("ccdHoverReadoutStatus", "(—, —, —)");
    setText("ccdHoverCoord", "—");
    setText("ccdHoverValue", "—");
    return;
  }
  const valueText = rawValue === null || rawValue === undefined ? "—" : String(rawValue);
  const displayX = Number.isFinite(Number(point.displayX)) ? Math.round(Number(point.displayX)) : point.sourceX;
  const displayY = Number.isFinite(Number(point.displayY)) ? Math.round(Number(point.displayY)) : point.sourceY;
  setText("ccdHoverReadoutStatus", `(${displayX}, ${displayY}, ${valueText})`);
  setText("ccdHoverCoord", `${displayX}, ${displayY}`);
  setText("ccdHoverValue", valueText);
}

function syncCCDDisplayControlPanel() {
  const mode = byId("ccdDisplayControlGroup")?.value || "image";
  const imageControls = byId("ccdDisplayImageControls");
  const trackingControls = byId("ccdDisplayTrackingControls");
  const pictureControls = byId("ccdDisplayPictureControls");
  if (imageControls) imageControls.hidden = mode !== "image";
  if (trackingControls) trackingControls.hidden = mode !== "tracking";
  if (pictureControls) pictureControls.hidden = mode !== "pictures";
  if (typeof saveCCDViewerState === "function") saveCCDViewerState({displayControlGroup: mode});
}

function getCCDSpotTrackingEnabledFromUI() {
  return ccdTrackSpotCenterEnabled;
}

function syncCCDSpotTrackingUI() {
  const button = byId("ccdSpotTrackingToggleBtn");
  if (button) {
    button.textContent = ccdTrackSpotCenterEnabled ? "Tracking On" : "Tracking Off";
    button.setAttribute("aria-pressed", ccdTrackSpotCenterEnabled ? "true" : "false");
    button.classList.toggle("primary", ccdTrackSpotCenterEnabled);
  }
  setCCDSpotCenterStatus(ccdTrackedSpotCenter);
}

function refreshCCDSpotTrackingSettings() {
  refreshCCDBackendAnalysisSettings();
}

function toggleCCDSpotTracking() {
  ccdTrackSpotCenterEnabled = !ccdTrackSpotCenterEnabled;
  syncCCDSpotTrackingUI();
  saveCCDViewerState();
  refreshCCDSpotTrackingSettings();
}

function getCCDBackendSpotCenter(meta = null) {
  if (!meta || !ccdTrackSpotCenterEnabled) return null;
  const analysis = meta.analysis || {};
  const backendTrackingEnabled = meta.backend_spot_tracking_enabled ?? analysis.spot_tracking_enabled;
  if (backendTrackingEnabled !== true) return null;
  const x = Number(meta.spot_center_x ?? meta.center_x ?? analysis.spot_center_x ?? analysis.center_x);
  const y = Number(meta.spot_center_y ?? meta.center_y ?? analysis.spot_center_y ?? analysis.center_y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
  return {
    x,
    y,
    rmsRadius: Number(meta.rms_radius ?? analysis.rms_radius),
    radius: Number(meta.centroid_roi_radius_px ?? analysis.centroid_roi_radius_px),
    backendAnalysis: true
  };
}

function refreshCCDSpotCenterFromCurrentFrame() {
  ccdTrackedSpotCenter = getCCDBackendSpotCenter(getCCDRenderableMeta ? getCCDRenderableMeta() : ccdLastMeta);
  setCCDSpotCenterStatus(ccdTrackedSpotCenter);
}

function scheduleCCDBackendAnalysisSettingsUpdate() {
  if (ccdAnalysisSettingsUpdateTimer) window.clearTimeout(ccdAnalysisSettingsUpdateTimer);
  ccdAnalysisSettingsUpdateTimer = window.setTimeout(() => {
    ccdAnalysisSettingsUpdateTimer = null;
    updateCCDAnalysisSettings({showErrors: false});
  }, 150);
}

function refreshCCDBackendAnalysisSettings() {
  syncCCDAllNumericInputs({force: true});
  scheduleCCDBackendAnalysisSettingsUpdate();
  refreshCCDSpotCenterFromCurrentFrame();
  requestCCDRedraw();
}

function getCCDBackendAnalysisPayload({clientActiveOverride = null} = {}) {
  const auto = getCCDAutoDisplayPercentiles();
  const centroid = getCCDCentroidConfig();
  const trackingRoi = getCCDTrackingRoiConfig();
  const clientActive = clientActiveOverride === null
    ? Boolean(ccdIsLive || isCCDLocalViewerActive())
    : Boolean(clientActiveOverride);
  return {
    client_id: ccdClientId,
    client_active: clientActive,
    auto_scale_enabled: isCCDAutoScaleEnabled(),
    spot_tracking_enabled: ccdTrackSpotCenterEnabled,
    display_lower_percentile: auto.lowerPercentile,
    display_upper_percentile: auto.upperPercentile,
    centroid_background_percentile: centroid.backgroundPercentile,
    centroid_clip_percentile: centroid.clipPercentile,
    centroid_threshold_fraction: centroid.thresholdFraction,
    centroid_radius_factor: centroid.radiusFactor,
    centroid_min_radius_px: centroid.minRadiusPx,
    tracking_roi_enabled: trackingRoi.enabled,
    tracking_roi_center_x: trackingRoi.centerX,
    tracking_roi_center_y: trackingRoi.centerY,
    tracking_roi_radius_px: trackingRoi.radiusPx
  };
}


function getCCDSettingsPayload({clientActiveOverride = null} = {}) {
  const agentPort = num("ccdAgentPort");
  const exposureMs = num("ccdExposureMs");
  const gain = num("ccdGain");
  return {
    client_id: ccdClientId,
    camera_source: text("ccdCameraSource") || "fake",
    agent_host: text("ccdAgentHost") || null,
    agent_port: Number.isFinite(agentPort) ? agentPort : null,
    exposure_ms: Number.isFinite(exposureMs) ? exposureMs : 100,
    gain: Number.isFinite(gain) ? gain : 0,
    analysis: getCCDBackendAnalysisPayload({clientActiveOverride})
  };
}

