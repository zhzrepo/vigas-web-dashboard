const VIGAS_SESSION_ID_KEY = "vigas.window.session.id.v1";
const VIGAS_SESSION_CHANNEL = "vigas-dashboard-session-channel-v1";
let __vigasFallbackSessionId = null;

const VIGAS_BROWSE_HISTORY_KEY = "vigas.dashboard.browse.history.v1";

function getVIGASBrowseHistory() {
  try {
    return JSON.parse(localStorage.getItem(VIGAS_BROWSE_HISTORY_KEY) || "{}");
  } catch (err) {
    return {};
  }
}

function saveVIGASBrowseHistory(history) {
  try {
    localStorage.setItem(VIGAS_BROWSE_HISTORY_KEY, JSON.stringify(history || {}));
  } catch (err) {
    // Ignore storage failures; the backend still receives the visible input path.
  }
}

function getBrowseHistoryPath(scope) {
  const key = String(scope || "").trim();
  if (!key) return "";
  const history = getVIGASBrowseHistory();
  return String(history[key] || "").trim();
}

function setBrowseHistoryPath(scope, selectedPath) {
  const key = String(scope || "").trim();
  const value = String(selectedPath || "").trim();
  if (!key || !value) return;
  const history = getVIGASBrowseHistory();
  history[key] = value;
  saveVIGASBrowseHistory(history);
}

function firstNonEmpty(...values) {
  for (const value of values) {
    const textValue = String(value || "").trim();
    if (textValue) return textValue;
  }
  return "";
}


function byId(id) {
  return document.getElementById(id);
}

function makeVIGASSessionId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return `sid-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function getVIGASSessionId() {
  try {
    let sid = sessionStorage.getItem(VIGAS_SESSION_ID_KEY);
    if (!sid) {
      sid = makeVIGASSessionId();
      sessionStorage.setItem(VIGAS_SESSION_ID_KEY, sid);
    }
    return sid;
  } catch (err) {
    if (!__vigasFallbackSessionId) __vigasFallbackSessionId = makeVIGASSessionId();
    return __vigasFallbackSessionId;
  }
}

function resetVIGASSessionId() {
  const sid = makeVIGASSessionId();
  try {
    sessionStorage.setItem(VIGAS_SESSION_ID_KEY, sid);
  } catch (err) {
    __vigasFallbackSessionId = sid;
  }
  return sid;
}

let __vigasSkipCloseBeaconOnce = false;

function skipVIGASCloseBeaconOnce() {
  __vigasSkipCloseBeaconOnce = true;
}

function peekVIGASSessionId() {
  try {
    return sessionStorage.getItem(VIGAS_SESSION_ID_KEY) || __vigasFallbackSessionId;
  } catch (err) {
    return __vigasFallbackSessionId;
  }
}

function notifyVIGASSessionClosing() {
  if (__vigasSkipCloseBeaconOnce) {
    __vigasSkipCloseBeaconOnce = false;
    return;
  }

  // Do not call getVIGASSessionId() here; closing an untouched page should not
  // create a new session only to delete it.
  const sid = peekVIGASSessionId();
  if (!sid) return;

  const payload = JSON.stringify({session_id: sid});

  if (navigator.sendBeacon) {
    const blob = new Blob([payload], {type: "application/json"});
    navigator.sendBeacon("/api/cache/close-session", blob);
    return;
  }

  try {
    fetch("/api/cache/close-session", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-VIGAS-Session-ID": sid},
      body: payload,
      keepalive: true
    });
  } catch (err) {
    // The backend TTL cleanup will remove stale cache if this request fails.
  }
}

function setupVIGASSessionIsolation(onConflict) {
  if (typeof BroadcastChannel === "undefined") return null;

  const instanceId = makeVIGASSessionId();
  const channel = new BroadcastChannel(VIGAS_SESSION_CHANNEL);

  channel.onmessage = event => {
    const msg = event.data || {};
    const currentSessionId = getVIGASSessionId();

    if (msg.type === "hello" && msg.sessionId === currentSessionId && msg.instanceId !== instanceId) {
      channel.postMessage({
        type: "session-conflict",
        sessionId: currentSessionId,
        targetInstanceId: msg.instanceId,
        responderInstanceId: instanceId
      });
    }

    if (msg.type === "session-conflict" && msg.sessionId === currentSessionId && msg.targetInstanceId === instanceId) {
      if (typeof onConflict === "function") onConflict();
    }
  };

  setTimeout(() => {
    channel.postMessage({type: "hello", sessionId: getVIGASSessionId(), instanceId});
  }, 80);

  return channel;
}

function num(id) {
  const el = byId(id);
  if (!el) return 0;
  const v = Number(el.value);
  return Number.isFinite(v) ? v : 0;
}

function text(id) {
  const el = byId(id);
  return el ? el.value : "";
}

function setText(id, value) {
  const el = byId(id);
  if (el) el.textContent = value;
}

function sessionHeaders(extraHeaders = {}) {
  return {
    "X-VIGAS-Session-ID": getVIGASSessionId(),
    ...extraHeaders
  };
}

async function postJSON(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: sessionHeaders({"Content-Type": "application/json"}),
    body: JSON.stringify(payload)
  });
  return await res.json();
}

async function getJSON(url) {
  const res = await fetch(url, {
    method: "GET",
    headers: sessionHeaders()
  });
  return await res.json();
}

function fmt(value, digits = 6) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  if (Math.abs(n) >= 1e4 || (Math.abs(n) > 0 && Math.abs(n) < 1e-3)) return n.toExponential(4);
  return n.toFixed(digits).replace(/0+$/, "").replace(/\.$/, "");
}

function axisTitle(text, size = 20, standoff = 16) {
  return {
    text,
    font: {size},
    standoff
  };
}

function mergePlotAxis(baseAxis, override = {}) {
  const merged = {...(baseAxis || {}), ...(override || {})};
  if (typeof override.title === "string") {
    merged.title = {...((baseAxis && baseAxis.title) || {}), text: override.title};
  } else if (override.title) {
    merged.title = {...((baseAxis && baseAxis.title) || {}), ...override.title};
  }
  if (merged.automargin === undefined) merged.automargin = true;
  return merged;
}

function layoutBase(xTitle, yTitle, options = {}) {
  const axisTitleSize = 20;
  const tickFontSize = 16;
  const margin = {t: 44, r: 52, b: 96, l: 96, pad: 8, ...(options.margin || {})};

  return {
    autosize: true,
    margin,
    xaxis: {
      title: axisTitle(xTitle, axisTitleSize, 16),
      tickfont: {size: tickFontSize},
      zeroline: false,
      automargin: true
    },
    yaxis: {
      title: axisTitle(yTitle, axisTitleSize, 16),
      tickfont: {size: tickFontSize},
      zeroline: false,
      automargin: true
    },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    legend: {orientation: "h", x: 0, y: 1.12, xanchor: "left", yanchor: "bottom"}
  };
}

function debounce(fn, delay = 400) {
  let timer = null;
  return function (...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), delay);
  };
}
