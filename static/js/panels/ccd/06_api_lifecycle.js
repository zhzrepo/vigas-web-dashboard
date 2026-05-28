// Panel initialization, HTTP API calls, status polling, and live-control actions.

async function initializeCCDPanel() {
  if (ccdInitialized) return;
  ccdInitialized = true;
  restoreCCDViewerState();
  await loadCCDSources();
  restoreCCDViewerState();
  await refreshCCDStatus();
  prebuildCCDColormapLUTs();
  initializeCCDRendering();
  drawCCDIdleCanvas();
  setCCDAutoScaleEnabled(isCCDAutoScaleEnabled());
  syncCCDManualInputsDisabledState();
  syncCCDAllNumericInputs({force: false});
  attachCCDCanvasInteractions();
  attachCCDHistogramInteractions();
  initializeCCDResponsiveRenderingWatchers();
  updateCCDDisplayHistogram();
  setCCDMessage("CCD message log ready.");
  startCCDStatusPolling();

  byId("ccdConnectBtn")?.addEventListener("click", connectCCDCamera);
  byId("ccdDisconnectBtn")?.addEventListener("click", disconnectCCDCamera);
  byId("ccdStartLiveBtn")?.addEventListener("click", startCCDLive);
  byId("ccdSingleShotBtn")?.addEventListener("click", singleShotCCD);
  byId("ccdStopLiveBtn")?.addEventListener("click", stopCCDLive);
  byId("ccdSnapBtn")?.addEventListener("click", saveCCDSnapshot);
  byId("ccdSnapRawBtn")?.addEventListener("click", saveCCDRawSnapshot);
  byId("ccdResetZoomBtn")?.addEventListener("click", resetCCDZoom);
  byId("ccdDisplayControlGroup")?.addEventListener("change", () => {
    syncCCDDisplayControlPanel();
    saveCCDViewerState();
  });
  byId("ccdSpotTrackingToggleBtn")?.addEventListener("click", toggleCCDSpotTracking);
  byId("ccdTrackingRoiToggleBtn")?.addEventListener("click", toggleCCDTrackingRoi);
  ["ccdCentroidBackgroundPercent", "ccdCentroidClipPercent", "ccdCentroidThresholdPercent"].forEach(id => {
    const el = byId(id);
    el?.addEventListener("input", handleCCDPercentInputEvent);
    el?.addEventListener("change", handleCCDPercentInputEvent);
    el?.addEventListener("blur", handleCCDPercentInputEvent);
    el?.addEventListener("keydown", event => {
      if (event.key === "Enter") event.currentTarget.blur();
    });
  });
  byId("ccdCentroidRmsRadiusFactor")?.addEventListener("change", refreshCCDBackendAnalysisSettings);
  byId("ccdCentroidRmsRadiusFactor")?.addEventListener("input", refreshCCDBackendAnalysisSettings);
  ["ccdTrackingRoiCenterX", "ccdTrackingRoiCenterY", "ccdTrackingRoiRadius"].forEach(id => {
    const el = byId(id);
    el?.addEventListener("input", handleCCDTrackingRoiInput);
    el?.addEventListener("change", handleCCDTrackingRoiInput);
    el?.addEventListener("blur", handleCCDTrackingRoiInput);
    el?.addEventListener("keydown", event => {
      if (event.key === "Enter") event.currentTarget.blur();
    });
  });
  syncCCDCentroidRadiusFactorInput();
  syncCCDTrackingRoiUI();
  ccdTrackSpotCenterEnabled = getCCDSpotTrackingEnabledFromUI();
  syncCCDDisplayControlPanel();
  syncCCDRotate90CwUI();
  syncCCDManualMarkerUI();
  syncCCDTrackingRoiUI();
  syncCCDSpotTrackingUI();
  setCCDSpotCenterStatus(null);
  setCCDManualMarkerStatus(ccdManualMarker);
  updateCCDZoomUI();

  byId("ccdCameraSource")?.addEventListener("change", () => {
    const previousSourceId = ccdActiveAddressSourceId;
    if (previousSourceId) rememberCCDSourceAddress(previousSourceId);
    ccdActiveAddressSourceId = text("ccdCameraSource") || "fake";
    if (isCCDLocalViewerActive()) {
      stopCCDLive();
    }
    markCCDLiveResumeRequested(false);
    applyCCDSourceDefaultAddress({force: true, preferRemembered: true});
    rememberCCDSourceAddress(ccdActiveAddressSourceId);
    if (typeof saveInputState === "function") saveInputState();
    ccdLastMeta = null;
    ccdLastFrameMeta = null;
    ccdPendingMeta = null;
    ccdLastRaw = null;
    ccdTrackedSpotCenter = null;
    ccdTrackingRoi = null;
    ccdTrackingRoiUsesDefault = true;
    syncCCDTrackingRoiUI();
    setCCDSpotCenterStatus(null);
    setCCDConnectionState("CHECKING");
    setCCDState("STOPPED");
    syncCCDActionButtonsFromState();
    setCCDMessage("Camera source changed in this window only. Other windows keep their own source and live-view state.");
    refreshCCDStatus();
  });
  ["ccdAgentHost", "ccdAgentPort"].forEach(id => {
    byId(id)?.addEventListener("input", () => {
      syncCCDAgentInputTitles();
      rememberCCDSourceAddress(ccdActiveAddressSourceId || text("ccdCameraSource") || "fake");
    });
    byId(id)?.addEventListener("change", () => {
      syncCCDAgentInputTitles();
      rememberCCDSourceAddress(ccdActiveAddressSourceId || text("ccdCameraSource") || "fake");
      if (isCCDLocalViewerActive()) stopCCDLive();
      markCCDLiveResumeRequested(false);
      ccdLastMeta = null;
      ccdLastFrameMeta = null;
      ccdPendingMeta = null;
      ccdLastRaw = null;
      ccdTrackedSpotCenter = null;
      ccdTrackingRoi = null;
      ccdTrackingRoiUsesDefault = true;
      syncCCDTrackingRoiUI();
      setCCDSpotCenterStatus(null);
      setCCDConnectionState("CHECKING");
      setCCDState("STOPPED");
      syncCCDActionButtonsFromState();
      setCCDMessage("Agent address changed in this window only. This now refers to a different camera instance.");
      refreshCCDStatus();
    });
  });
  ["ccdExposureMs", "ccdGain"].forEach(id => {
    byId(id)?.addEventListener("change", () => updateCCDSettings({showErrors: true}));
  });

  byId("ccdColormap")?.addEventListener("change", requestCCDRedraw);
  byId("ccdRotate90CwToggleBtn")?.addEventListener("click", toggleCCDRotate90Cw);
  byId("ccdMarkerToggleBtn")?.addEventListener("click", toggleCCDManualMarkerVisible);
  byId("ccdAutoScaleBtn")?.addEventListener("click", toggleCCDAutoScale);
  ["ccdAutoLowerPercent", "ccdAutoUpperPercent"].forEach(id => {
    const el = byId(id);
    el?.addEventListener("input", handleCCDPercentInputEvent);
    el?.addEventListener("change", handleCCDPercentInputEvent);
    el?.addEventListener("blur", handleCCDPercentInputEvent);
    el?.addEventListener("keydown", event => {
      if (event.key === "Enter") event.currentTarget.blur();
    });
  });
  ["ccdVmin", "ccdVmax"].forEach(id => {
    const el = byId(id);
    el?.addEventListener("input", handleCCDManualRangeInput);
    el?.addEventListener("change", handleCCDManualRangeInput);
    el?.addEventListener("blur", handleCCDManualRangeInput);
    el?.addEventListener("keydown", event => {
      if (event.key === "Enter") event.currentTarget.blur();
    });
  });

  if (ccdLiveResumeRequested && ccdLastMeta?.connected === true) {
    window.setTimeout(() => startCCDLive({fromRestore: true}), 0);
  }
}

async function loadCCDSources() {
  try {
    const payload = await getJSON("/api/ccd/sources");
    const select = byId("ccdCameraSource");
    if (!select) return;
    const savedSource = select.value;
    ccdSourceDescriptors = {};
    select.innerHTML = "";
    (payload.sources || []).forEach(source => {
      ccdSourceDescriptors[source.id] = source;
      const option = document.createElement("option");
      option.value = source.id;
      option.textContent = source.label || source.id;
      option.disabled = source.available === false;
      option.title = source.description || "";
      option.dataset.defaultHost = source.default_host || "";
      option.dataset.defaultPort = source.default_port || "";
      select.appendChild(option);
    });
    select.value = savedSource || payload.default || payload.active || "fake";
    if (select.selectedIndex < 0) select.value = payload.default || payload.active || "fake";
    if (select.selectedIndex < 0 && select.options.length > 0) select.selectedIndex = 0;
    ccdActiveAddressSourceId = select.value || payload.default || payload.active || "fake";
    const hasRememberedAddress = Boolean(getCCDRememberedSourceAddress(ccdActiveAddressSourceId));
    applyCCDSourceDefaultAddress({force: hasRememberedAddress, preferRemembered: true});
    rememberCCDSourceAddress(ccdActiveAddressSourceId);
    if (typeof saveInputState === "function") saveInputState();
  } catch (err) {
    setCCDConnectionState("ERROR");
    setCCDState("STOPPED");
    setCCDMessage(`Failed to load CCD sources: ${err.message || err}`);
  }
}

async function refreshCCDStatus() {
  try {
    const query = getCCDInstanceQueryString();
    const payload = await getJSON(`/api/ccd/status?${query}`);
    updateCCDStatusUI(payload);
    return payload;
  } catch (err) {
    setCCDConnectionState("ERROR");
    setCCDState("ERROR");
    setCCDMessage(`Failed to read CCD status: ${err.message || err}`);
    return null;
  }
}

function startCCDStatusPolling() {
  if (ccdStatusPollTimer !== null) return;
  ccdStatusPollTimer = window.setInterval(() => {
    // Live windows receive metadata through the frame WebSocket.  Stopped
    // windows still poll so shared CONNECTED / ACQUIRING / DISCONNECTED state
    // changes from other windows are reflected.
    if (!isCCDLocalViewerActive()) refreshCCDStatus();
  }, 1200);
}

async function updateCCDSettings({showErrors = false} = {}) {
  try {
    const payload = await postJSON("/api/ccd/settings", getCCDSettingsPayload());
    updateCCDStatusUI(payload);
  } catch (err) {
    if (showErrors) setCCDMessage(`Failed to update CCD settings: ${err.message || err}`);
  }
}

async function updateCCDAnalysisSettings({showErrors = false, clientActiveOverride = null} = {}) {
  try {
    const payload = await postJSON("/api/ccd/analysis-settings", getCCDSettingsPayload({clientActiveOverride}));
    updateCCDStatusUI(payload);
  } catch (err) {
    if (showErrors) setCCDMessage(`Failed to update CCD analysis settings: ${err.message || err}`);
  }
}

async function connectCCDCamera() {
  const connectBtn = byId("ccdConnectBtn");
  const disconnectBtn = byId("ccdDisconnectBtn");
  if (connectBtn) connectBtn.disabled = true;
  setCCDConnectionState("CONNECTING");
  setCCDState("STOPPED");
  setCCDBadge("Connecting camera...");
  setCCDMessage("Connecting this window’s selected camera instance through the VIGAS backend Camera Manager...");
  try {
    const payload = await postJSON("/api/ccd/connect", getCCDSettingsPayload());
    if (payload.ok === false) throw new Error(payload.error || "Failed to connect CCD camera");
    updateCCDStatusUI(payload);
    setCCDConnectionState(payload.acquiring ? "ACQUIRING" : "CONNECTED");
    setCCDState("STOPPED");
    setCCDBadge("Camera connected");
    maybeLogCCDCameraIdentity(payload);
    setCCDMessage(`Camera connected. Frame stream path: ${payload.agent_frame_stream || "internal/backend"} → VIGAS /ws/ccd → frontend.`);
    if (disconnectBtn) disconnectBtn.disabled = false;
  } catch (err) {
    setCCDConnectionState("ERROR");
    setCCDState("STOPPED");
    setCCDBadge("Connect failed");
    setCCDMessage(`Connect failed: ${err.message || err}`);
  } finally {
    if (connectBtn) connectBtn.disabled = false;
    syncCCDActionButtonsFromState();
  }
}

async function disconnectCCDCamera() {
  const connectBtn = byId("ccdConnectBtn");
  const disconnectBtn = byId("ccdDisconnectBtn");
  setCCDConnectionState("DISCONNECTING");
  setCCDState("STOPPING");
  setCCDBadge("Disconnecting...");
  ccdIsLive = false;
  markCCDLiveResumeRequested(false);
  updateCCDAnalysisSettings({showErrors: false, clientActiveOverride: false});
  ccdTrackedSpotCenter = null;
  setCCDSpotCenterStatus(null);
  resetCCDLocalLiveSocketState({closeSockets: true});
  try {
    const payload = await postJSON("/api/ccd/disconnect", getCCDSettingsPayload());
    updateCCDStatusUI(payload);
    setCCDConnectionState("DISCONNECTED");
    setCCDState("STOPPED");
    setCCDBadge("Disconnected");
    setCCDMessage("Camera disconnected. Stop Live does not disconnect; Disconnect releases the selected camera source.");
  } catch (err) {
    setCCDConnectionState("ERROR");
    setCCDState("ERROR");
    setCCDBadge("Disconnect failed");
    setCCDMessage(`Disconnect failed: ${err.message || err}`);
  } finally {
    if (connectBtn) connectBtn.disabled = false;
    if (disconnectBtn) disconnectBtn.disabled = false;
    syncCCDActionButtonsFromState();
  }
}

async function startCCDLive({fromRestore = false} = {}) {
  const startBtn = byId("ccdStartLiveBtn");
  const stopBtn = byId("ccdStopLiveBtn");
  const singleShotBtn = byId("ccdSingleShotBtn");

  if (ccdLastMeta && ccdLastMeta.connected !== true) {
    setCCDConnectionState("DISCONNECTED");
    setCCDState("STOPPED");
    setCCDBadge("Connect required");
    setCCDMessage("Start Live requires a connected camera. Click Connect first and wait until the camera state is CONNECTED.");
    return;
  }

  markCCDLiveResumeRequested(true);

  if (startBtn) startBtn.disabled = true;
  if (singleShotBtn) singleShotBtn.disabled = true;
  if (stopBtn) stopBtn.disabled = false;

  setCCDState("STARTING");
  setCCDBadge("Starting camera...");
  setCCDMessage("Starting or joining this window’s selected camera instance. Other windows keep their own source, Agent address, and live-view state.");

  try {
    const payload = await postJSON("/api/ccd/start", getCCDSettingsPayload({clientActiveOverride: true}));
    if (payload.ok === false) throw new Error(payload.error || "Failed to start CCD live stream");
    updateCCDStatusUI(payload);
    if (payload.ws && payload.ws.error) {
      throw new Error(payload.ws.error);
    }
    ccdIsLive = true;
    markCCDLiveResumeRequested(true);
    connectCCDWebSocket(payload);
  } catch (err) {
    ccdIsLive = false;
    markCCDLiveResumeRequested(false);
    updateCCDAnalysisSettings({showErrors: false, clientActiveOverride: false});
    resetCCDLocalLiveSocketState({closeSockets: true});
    if (ccdLastMeta && ccdLastMeta.connected !== true) setCCDConnectionState("DISCONNECTED");
    setCCDState("ERROR");
    setCCDBadge("Start failed");
    setCCDMessage(`Start Live failed: ${err.message || err}`);
    syncCCDActionButtonsFromState();
  }
}

async function singleShotCCD() {
  const startBtn = byId("ccdStartLiveBtn");
  const singleShotBtn = byId("ccdSingleShotBtn");
  const stopBtn = byId("ccdStopLiveBtn");

  if (ccdLastMeta && ccdLastMeta.connected !== true) {
    setCCDConnectionState("DISCONNECTED");
    setCCDState("STOPPED");
    setCCDBadge("Connect required");
    setCCDMessage("Single Shot requires a connected camera. Click Connect first and wait until the camera state is CONNECTED.");
    return;
  }

  ccdSingleShotActive = true;
  ccdIsLive = false;
  markCCDLiveResumeRequested(false);
  resetCCDLocalLiveSocketState({closeSockets: true});

  if (startBtn) startBtn.disabled = true;
  if (singleShotBtn) singleShotBtn.disabled = true;
  if (stopBtn) stopBtn.disabled = false;

  setCCDState("STARTING");
  startCCDSingleShotProgress();
  setCCDBadge("Single shot...");
  setCCDMessage("Starting one single-shot exposure. Click Stop to abort the exposure.");

  try {
    const payload = await postJSON("/api/ccd/single-shot", getCCDSettingsPayload({clientActiveOverride: true}));
    if (payload.ok === false) throw new Error(payload.error || "Failed to start CCD single shot");
    updateCCDStatusUI(payload);
    if (payload.ws && payload.ws.error) {
      throw new Error(payload.ws.error);
    }
    connectCCDWebSocket(payload, {singleShot: true});
  } catch (err) {
    ccdSingleShotActive = false;
    resetCCDSingleShotProgress({hidden: false, labelText: "Single Shot failed"});
    updateCCDAnalysisSettings({showErrors: false, clientActiveOverride: false});
    resetCCDLocalLiveSocketState({closeSockets: true});
    if (ccdLastMeta && ccdLastMeta.connected !== true) setCCDConnectionState("DISCONNECTED");
    setCCDState("ERROR");
    setCCDBadge("Single shot failed");
    setCCDMessage(`Single Shot failed: ${err.message || err}`);
    syncCCDActionButtonsFromState();
  }
}

async function stopCCDLive() {
  setCCDState("STOPPING");
  setCCDBadge("Stopping...");
  ccdIsLive = false;
  ccdSingleShotActive = false;
  resetCCDSingleShotProgress({hidden: true});
  markCCDLiveResumeRequested(false);
  updateCCDAnalysisSettings({showErrors: false, clientActiveOverride: false});

  resetCCDLocalLiveSocketState({closeSockets: true});

  try {
    const payload = await postJSON("/api/ccd/stop", getCCDSettingsPayload({clientActiveOverride: false}));
    updateCCDStatusUI(payload);
    if (ccdLastMeta) {
      ccdLastMeta.local_acquiring = false;
      ccdLastMeta.single_shot = false;
      ccdLastMeta.single_shot_done = false;
    }
    const stillAcquiring = payload?.acquiring === true || payload?.agent_acquiring === true;
    setCCDConnectionState(!payload.connected ? "DISCONNECTED" : (stillAcquiring ? "ACQUIRING" : "CONNECTED"));
    setCCDState("STOPPED");
    setCCDBadge(stillAcquiring ? "Released this viewer" : "Stopped");
    setCCDMessage(stillAcquiring
      ? "This browser has stopped viewing. The EMCCD Agent is still acquiring because another user is active."
      : "This browser has stopped viewing. No active users remain, so the EMCCD Agent stopped acquisition.");
  } catch (err) {
    setCCDState("ERROR");
    setCCDBadge("Stop failed");
    setCCDMessage(`Stop failed: ${err.message || err}`);
  } finally {
    syncCCDActionButtonsFromState();
    window.setTimeout(() => refreshCCDStatus(), 900);
  }
}
