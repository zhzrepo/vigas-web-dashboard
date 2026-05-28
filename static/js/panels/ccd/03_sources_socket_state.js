// Camera-source address helpers and local WebSocket state helpers.

function getCCDInstanceQueryString(statusPayload = null) {
  const sourceId = text("ccdCameraSource") || statusPayload?.selected_source || statusPayload?.camera_source || statusPayload?.ws?.source || "fake";
  const agentHost = text("ccdAgentHost") || statusPayload?.agent_host || "";
  const agentPort = text("ccdAgentPort") || statusPayload?.agent_port || "";
  const params = new URLSearchParams();
  params.set("camera_source", sourceId);
  params.set("client_id", ccdClientId);
  if (agentHost) params.set("agent_host", agentHost);
  if (agentPort) params.set("agent_port", agentPort);
  return params.toString();
}

function getCCDWebSocketUrl(statusPayload = null) {
  // Backend-proxy mode: the browser always connects to the VIGAS CCD
  // WebSocket, but the selected camera instance is passed in the query string.
  // The instance is source + Agent host + Agent port, so different windows may
  // drive different CCD agents independently even when the source type is the same.
  const wsInfo = statusPayload?.ws || {};
  const port = wsInfo.port || 20012;
  const path = wsInfo.path || "/ws/ccd";
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  const host = window.location.hostname || "127.0.0.1";
  const sep = path.includes("?") ? "&" : "?";
  return `${protocol}://${host}:${port}${path}${sep}${getCCDInstanceQueryString(statusPayload)}`;
}

function getCCDSourceDefault(sourceId) {
  const descriptor = ccdSourceDescriptors[sourceId] || {};
  const fallback = CCD_SOURCE_FALLBACK_DEFAULTS[sourceId] || CCD_SOURCE_FALLBACK_DEFAULTS.fake;
  return {
    host: descriptor.default_host || fallback.host,
    port: String(descriptor.default_port || fallback.port)
  };
}

function readCCDSourceAddressMemory() {
  try {
    const raw = sessionStorage.getItem(CCD_SOURCE_ADDRESS_STATE_KEY);
    const decoded = raw ? JSON.parse(raw) : {};
    return decoded && typeof decoded === "object" && !Array.isArray(decoded) ? decoded : {};
  } catch (err) {
    return {};
  }
}

function writeCCDSourceAddressMemory(memory) {
  try {
    sessionStorage.setItem(CCD_SOURCE_ADDRESS_STATE_KEY, JSON.stringify(memory || {}));
  } catch (err) {}
}

function normalizeCCDSourceAddress(address = null) {
  if (!address || typeof address !== "object") return null;
  const host = address.host === undefined || address.host === null ? "" : String(address.host).trim();
  const port = address.port === undefined || address.port === null ? "" : String(address.port).trim();
  if (!host && !port) return null;
  return {host, port};
}

function getCCDRememberedSourceAddress(sourceId) {
  const memory = readCCDSourceAddressMemory();
  return normalizeCCDSourceAddress(memory[sourceId]);
}

function rememberCCDSourceAddress(sourceId = null) {
  const source = sourceId || text("ccdCameraSource") || "fake";
  const hostEl = byId("ccdAgentHost");
  const portEl = byId("ccdAgentPort");
  if (!source || !hostEl || !portEl) return;
  const memory = readCCDSourceAddressMemory();
  memory[source] = {
    host: String(hostEl.value || "").trim(),
    port: String(portEl.value || "").trim()
  };
  writeCCDSourceAddressMemory(memory);
}

function applyCCDSourceDefaultAddress({force = false, preferRemembered = true} = {}) {
  const sourceId = text("ccdCameraSource") || "fake";
  const remembered = preferRemembered ? getCCDRememberedSourceAddress(sourceId) : null;
  const defaults = getCCDSourceDefault(sourceId);
  const address = remembered || defaults;
  const hostEl = byId("ccdAgentHost");
  const portEl = byId("ccdAgentPort");
  if (hostEl && (force || !hostEl.value.trim())) hostEl.value = address.host || defaults.host || "";
  if (portEl && (force || !portEl.value.trim())) portEl.value = address.port || defaults.port || "";
  syncCCDAgentInputTitles();
}

function syncCCDAgentInputTitles() {
  ["ccdAgentHost", "ccdAgentPort"].forEach(id => {
    const el = byId(id);
    if (el) el.title = el.value || "";
  });
}

function isCCDWebSocketUsable(socket) {
  return Boolean(socket && [WebSocket.OPEN, WebSocket.CONNECTING].includes(socket.readyState));
}

function isCCDCurrentWebSocket(socket, token) {
  return Boolean(socket && socket === ccdSocket && token === ccdSocketToken);
}

function closeCCDWindowSockets() {
  const sockets = Array.from(ccdWindowSockets);
  ccdWindowSockets.clear();
  sockets.forEach(socket => {
    try { socket.close(); } catch (err) {}
  });
}

function resetCCDLocalLiveSocketState({closeSockets = true} = {}) {
  ccdSocketToken += 1;
  ccdSocket = null;
  ccdPendingMeta = null;
  if (closeSockets) closeCCDWindowSockets();
}

function isCCDLocalViewerActive() {
  const socketViewing = isCCDWebSocketUsable(ccdSocket);
  // The socket is the source of truth for this browser window.  In rare timing
  // races an old WebSocket close event can arrive after a newer stream has
  // already started; using the socket state prevents the UI from flipping to
  // STOPPED while frames are still being received.
  return socketViewing;
}

function syncCCDActionButtonsFromState() {
  const connected = ccdLastMeta?.connected === true;
  const localViewing = isCCDLocalViewerActive();
  const connectBtn = byId("ccdConnectBtn");
  const disconnectBtn = byId("ccdDisconnectBtn");
  const startBtn = byId("ccdStartLiveBtn");
  const singleShotBtn = byId("ccdSingleShotBtn");
  const stopBtn = byId("ccdStopLiveBtn");
  const acquiring = ccdLastMeta?.acquiring === true || ccdLastMeta?.agent_acquiring === true;
  if (connectBtn) connectBtn.disabled = connected || localViewing || ccdSingleShotActive;
  if (disconnectBtn) disconnectBtn.disabled = !connected || localViewing || ccdSingleShotActive || acquiring;
  // Start Live may either start hardware acquisition or join an acquisition
  // already started by another browser window / computer for the same Agent.
  // A global acquiring state must not disable Start in this window.
  if (startBtn) startBtn.disabled = !connected || localViewing || ccdSingleShotActive;
  if (singleShotBtn) singleShotBtn.disabled = !connected || localViewing || ccdSingleShotActive || acquiring;
  // Stop is viewer-scoped now.  It releases this browser's live subscription; it
  // must not let an idle B window stop an acquisition that only A is viewing.
  if (stopBtn) stopBtn.disabled = !connected || (!localViewing && !ccdSingleShotActive);
}

