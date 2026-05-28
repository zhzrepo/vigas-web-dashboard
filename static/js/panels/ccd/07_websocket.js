// Browser WebSocket lifecycle and frame metadata handling.

function connectCCDWebSocket(statusPayload = null, options = {}) {
  const singleShot = options && options.singleShot === true;
  if (isCCDWebSocketUsable(ccdSocket)) {
    ccdIsLive = !singleShot;
    setCCDState(singleShot ? "STARTING" : "LIVE");
    syncCCDActionButtonsFromState();
    return;
  }

  resetCCDLocalLiveSocketState({closeSockets: true});

  const url = getCCDWebSocketUrl(statusPayload);
  const socket = new WebSocket(url);
  const socketToken = ++ccdSocketToken;
  let socketOpened = false;
  let analysisClientDeactivated = false;
  const getAnalysisPayloadForThisSocket = clientActiveOverride => {
    const payload = getCCDSettingsPayload({clientActiveOverride});
    const sourceId = statusPayload?.selected_source || statusPayload?.camera_source || statusPayload?.ws?.source;
    if (sourceId) payload.camera_source = sourceId;
    if (statusPayload && Object.prototype.hasOwnProperty.call(statusPayload, "agent_host")) {
      payload.agent_host = statusPayload.agent_host || null;
    }
    if (statusPayload && Object.prototype.hasOwnProperty.call(statusPayload, "agent_port")) {
      payload.agent_port = statusPayload.agent_port || null;
    }
    return payload;
  };
  const updateAnalysisClientForThisSocket = (clientActiveOverride, {updateUi = true} = {}) => {
    postJSON("/api/ccd/analysis-settings", getAnalysisPayloadForThisSocket(clientActiveOverride))
      .then(payload => {
        if (updateUi) updateCCDStatusUI(payload);
      })
      .catch(() => {});
  };
  const deactivateAnalysisClientForThisSocket = () => {
    if (analysisClientDeactivated) return;
    analysisClientDeactivated = true;
    // /api/ccd/start may already have registered this window as an active
    // analysis client before the WebSocket finishes its own lifecycle.  If the
    // WebSocket handshake fails or closes unexpectedly, explicitly clear that
    // per-window analysis state so the backend does not keep doing auto/tracking
    // work for a viewer that is no longer receiving frames.  Use the socket's
    // original camera instance, not whatever source the controls may show later.
    updateAnalysisClientForThisSocket(false, {updateUi: false});
  };
  ccdSocket = socket;
  ccdWindowSockets.add(socket);
  ccdLastWsProblem = "";
  socket.binaryType = "arraybuffer";
  setCCDMessage(`Connecting to ${url}`);

  socket.onopen = () => {
    if (!isCCDCurrentWebSocket(socket, socketToken)) {
      try { socket.close(); } catch (err) {}
      return;
    }
    socketOpened = true;
    analysisClientDeactivated = false;
    ccdIsLive = !singleShot;
    ccdLastWsProblem = "";
    setCCDState(singleShot ? "STARTING" : "LIVE");
    setCCDBadge(singleShot ? "Waiting for single shot" : "WebSocket connected");
    syncCCDActionButtonsFromState();
    updateAnalysisClientForThisSocket(true);
    setCCDMessage(singleShot
      ? `Connected to ${url}
Waiting for one single-shot frame; click Stop to abort.`
      : `Connected to ${url}
Data stream: camera agent → VIGAS backend → frontend; backend sends JSON metadata/analyzed_meta + binary raw frames.`);
  };

  socket.onmessage = event => {
    if (!isCCDCurrentWebSocket(socket, socketToken)) return;
    if (typeof event.data === "string") {
      handleCCDMetaMessage(event.data);
      return;
    }
    handleCCDBinaryFrame(event.data);
    if (singleShot) {
      const frameId = ccdLastFrameMeta?.frame_id ?? "—";
      ccdSingleShotActive = false;
      ccdIsLive = false;
      markCCDLiveResumeRequested(false);
      deactivateAnalysisClientForThisSocket();
      try { socket.close(); } catch (err) {}
      setCCDState("STOPPED");
      completeCCDSingleShotProgress();
      setCCDBadge(`Single shot frame ${frameId}`);
      setCCDMessage(`Single Shot completed. Frame ${frameId} is displayed.`);
      syncCCDActionButtonsFromState();
    }
  };

  socket.onerror = () => {
    if (!isCCDCurrentWebSocket(socket, socketToken)) return;
    ccdLastWsProblem = "WebSocket error. Check whether the VIGAS CCD WebSocket sidecar is listening on port 20012, and make sure no old VIGAS process is occupying that port.";
    if (!socketOpened) deactivateAnalysisClientForThisSocket();
    if (singleShot) {
      ccdSingleShotActive = false;
      resetCCDSingleShotProgress({hidden: false, labelText: "Single Shot error"});
    }
    setCCDState("ERROR");
    setCCDBadge("WebSocket error");
    setCCDMessage(ccdLastWsProblem);
    syncCCDActionButtonsFromState();
  };

  socket.onclose = () => {
    ccdWindowSockets.delete(socket);
    if (!isCCDCurrentWebSocket(socket, socketToken)) return;
    const wasLocalLive = ccdIsLive;
    ccdSocket = null;
    ccdPendingMeta = null;
    if (wasLocalLive || !socketOpened || ccdLastWsProblem) {
      deactivateAnalysisClientForThisSocket();
    }
    if (singleShot) {
      ccdSingleShotActive = false;
      ccdIsLive = false;
      if (!ccdLastWsProblem && ccdLastFrameMeta) {
        setCCDState("STOPPED");
      } else {
        resetCCDSingleShotProgress({hidden: true});
      }
    } else if (wasLocalLive) {
      if (ccdLastWsProblem) {
        setCCDState("ERROR");
        setCCDBadge("WebSocket failed");
        setCCDMessage(ccdLastWsProblem);
      } else {
        setCCDState("ERROR");
        setCCDBadge("WebSocket closed");
        setCCDMessage("WebSocket closed while this window was viewing live data.");
      }
      ccdIsLive = false;
    }
    syncCCDActionButtonsFromState();
  };
}

function handleCCDMetaMessage(textPayload) {
  let meta = null;
  try {
    meta = JSON.parse(textPayload);
  } catch (err) {
    setCCDMessage(`Invalid CCD metadata JSON: ${err.message || err}`);
    return;
  }
  ccdLastMeta = meta;
  updateCCDStatusUI(meta);
  if (meta.type === "frame_meta") ccdPendingMeta = meta;
}

function handleCCDBinaryFrame(buffer) {
  if (!ccdPendingMeta) return;
  const meta = ccdPendingMeta;
  ccdPendingMeta = null;
  const raw = new Uint16Array(buffer);
  const expectedLength = Number(meta.width) * Number(meta.height);
  if (raw.length !== expectedLength) {
    setCCDMessage(`Frame size mismatch: got ${raw.length}, expected ${expectedLength}`);
    return;
  }
  ccdLastRaw = raw;
  ccdLastMeta = meta;
  ccdLastFrameMeta = meta;
  ccdTrackedSpotCenter = getCCDBackendSpotCenter(meta);
  setCCDSpotCenterStatus(ccdTrackedSpotCenter);
  requestCCDRedraw();
  setCCDState("LIVE");
  setCCDBadge(`Frame ${meta.frame_id}`);
}

function updateCCDStatusUI(meta) {
  if (!meta) return;
  const settings = meta.settings || {};
  const sourceEl = byId("ccdCameraSource");
  const metaSource = meta.camera_source || meta.backend || meta.selected_source || meta.active_source;
  // Do not synchronize the selector from backend metadata. The source selector
  // is local to each browser window, so one window must never change another
  // window's effective source through a global backend state.
  if (sourceEl && !sourceEl.value && metaSource) {
    sourceEl.value = metaSource;
  }
  // Agent host/port are intentionally local UI inputs.  Do not write backend
  // metadata back into them; otherwise one camera instance could visually
  // overwrite the address this window is preparing to use.
  syncCCDAgentInputTitles();

  const exposureEl = byId("ccdExposureMs");
  const gainEl = byId("ccdGain");
  if (exposureEl && document.activeElement !== exposureEl && settings.exposure_ms !== undefined) {
    exposureEl.value = Number(settings.exposure_ms).toFixed(0);
  }
  if (gainEl && document.activeElement !== gainEl && settings.gain !== undefined) {
    gainEl.value = Number(settings.gain).toFixed(0);
  }

  const connected = meta.connected === true;
  const acquiring = meta.acquiring === true || meta.agent_acquiring === true;
  const localViewingBeforeStateSync = isCCDLocalViewerActive();
  if (!connected && localViewingBeforeStateSync) {
    ccdIsLive = false;
    resetCCDLocalLiveSocketState({closeSockets: true});
    setCCDMessage("This camera instance became DISCONNECTED. This window’s live view was stopped automatically.");
  }
  ccdLastMeta = meta;
  syncCCDManualRangeLimits();
  syncCCDSharedAnalysisConfigFromBackend(meta);
  const backendRange = getCCDBackendDisplayRange(meta);
  const canSyncDisplayRange = meta.type === "frame_meta" || meta === ccdLastFrameMeta;
  if (canSyncDisplayRange && backendRange && isCCDAutoScaleEnabled()) {
    ccdCurrentDisplayRange = backendRange;
    setCCDDisplayRangeInputs(backendRange);
  }
  if (meta.type === "frame_meta" || meta.analysis) {
    ccdTrackedSpotCenter = getCCDBackendSpotCenter(meta);
    setCCDSpotCenterStatus(ccdTrackedSpotCenter);
  }
  setCCDConnectionState(!connected ? "DISCONNECTED" : (acquiring ? "ACQUIRING" : "CONNECTED"));
  const localViewing = isCCDLocalViewerActive();
  updateCCDImageStatusGeometry(meta);
  setText("ccdFrameId", meta.frame_id ?? "—");
  setCCDState(localViewing ? "LIVE" : "STOPPED");
  syncCCDActionButtonsFromState();
  maybeLogCCDCameraIdentity(meta);
  if (meta.error) setCCDMessage(`Error: ${meta.error}`);
  else if (meta.warning) setCCDMessage(`Warning: ${meta.warning}`);
}

