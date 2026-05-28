function normalizeSpectrumTimeText(value) {
  const raw = String(value || "").trim();
  if (!raw) return "";

  const s = raw
    .replace(/／/g, "/")
    .replace(/-/g, "/")
    .replace(/[Tt]/, " ")
    .replace(/[Zz]$/, "")
    .replace(/\s*([+-]\d{2}:?\d{2})$/, "")
    .trim();

  const pad = v => String(v ?? "0").padStart(2, "0");

  // Preferred display/input form: YYYY/MM/DD HH:MM:SS.
  let m = s.match(/^(\d{4})\/(\d{1,2})\/(\d{1,2})(?:\s+(\d{1,2}):(\d{1,2})(?::(\d{1,2})(?:\.\d+)?)?)?/);
  if (m) {
    return `${m[1]}/${pad(m[2])}/${pad(m[3])} ${pad(m[4] || "0")}:${pad(m[5] || "0")}:${pad(m[6] || "0")}`;
  }

  // CoMPASS text metadata may arrive as 'MM DD HH:MM:SS YYYY',
  // for example '12 27 08:32:19 2025'. Convert it before display/use.
  m = s.match(/^(\d{1,2})\s+(\d{1,2})\s+(\d{1,2}):(\d{1,2})(?::(\d{1,2})(?:\.\d+)?)?\s+(\d{4})$/);
  if (m) {
    const month = Number(m[1]);
    const day = Number(m[2]);
    const year = Number(m[6]);
    if (month >= 1 && month <= 12 && day >= 1 && day <= 31) {
      return `${year}/${pad(month)}/${pad(day)} ${pad(m[3])}:${pad(m[4])}:${pad(m[5] || "0")}`;
    }
  }

  // English ctime-like metadata, e.g. 'Sun Apr 26 16:47:02 2026'.
  const parts = s.split(/\s+/);
  const monthMap = {
    jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6,
    jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12
  };
  const monthIndex = parts.findIndex(part => monthMap[part.slice(0, 3).toLowerCase()]);
  if (monthIndex >= 0 && parts.length >= monthIndex + 4) {
    const month = monthMap[parts[monthIndex].slice(0, 3).toLowerCase()];
    const day = Number(parts[monthIndex + 1]);
    const timeParts = String(parts[monthIndex + 2] || "").split(":");
    const year = Number(parts[monthIndex + 3]);
    if (Number.isFinite(year) && Number.isFinite(day) && timeParts.length >= 2) {
      return `${year}/${pad(month)}/${pad(day)} ${pad(timeParts[0])}:${pad(timeParts[1])}:${pad((timeParts[2] || "0").split(".")[0])}`;
    }
  }

  return raw;
}

function parseSpectrumTimeText(value) {
  const s = normalizeSpectrumTimeText(value);
  const m = s.match(/^(\d{4})\/(\d{2})\/(\d{2})\s+(\d{2}):(\d{2}):(\d{2})$/);
  if (!m) return null;
  const d = new Date(
    Number(m[1]),
    Number(m[2]) - 1,
    Number(m[3]),
    Number(m[4]),
    Number(m[5]),
    Number(m[6])
  );
  if (Number.isNaN(d.getTime())) return null;
  return d;
}

function formatSpectrumDate(dateValue) {
  if (!(dateValue instanceof Date) || Number.isNaN(dateValue.getTime())) return "";
  const pad = n => String(n).padStart(2, "0");
  return `${dateValue.getFullYear()}/${pad(dateValue.getMonth() + 1)}/${pad(dateValue.getDate())} ${pad(dateValue.getHours())}:${pad(dateValue.getMinutes())}:${pad(dateValue.getSeconds())}`;
}

function durationToSeconds(value) {
  const s = String(value || "").trim();
  if (!s) return null;

  const iso = s.toUpperCase().match(/^PT(?:(\d+(?:\.\d*)?)H)?(?:(\d+(?:\.\d*)?)M)?(?:(\d+(?:\.\d*)?)S)?$/);
  if (iso) {
    return Number(iso[1] || 0) * 3600 + Number(iso[2] || 0) * 60 + Number(iso[3] || 0);
  }

  const hms = s.match(/^(\d+):(\d{1,2})(?::(\d{1,2}(?:\.\d*)?))?$/);
  if (hms) {
    return Number(hms[1]) * 3600 + Number(hms[2]) * 60 + Number(hms[3] || 0);
  }

  const numericSeconds = Number(s);
  return Number.isFinite(numericSeconds) ? numericSeconds : null;
}

function formatDurationSeconds(seconds) {
  const total = Math.max(0, Math.round(Number(seconds || 0)));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total - hours * 3600) / 60);
  const sec = total - hours * 3600 - minutes * 60;
  const pad = n => String(n).padStart(2, "0");
  return `${pad(hours)}:${pad(minutes)}:${pad(sec)}`;
}

function normalizeSpectrumDurationText(value) {
  const seconds = durationToSeconds(value);
  return seconds === null ? "" : formatDurationSeconds(seconds);
}

function addSecondsToSpectrumTimeText(timeText, seconds) {
  const d = parseSpectrumTimeText(timeText);
  if (!d || !Number.isFinite(Number(seconds))) return "";
  d.setSeconds(d.getSeconds() + Math.round(Number(seconds)));
  return formatSpectrumDate(d);
}

function formatAxisInputNumber(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "";
  if (Math.abs(n) >= 1e5 || (Math.abs(n) > 0 && Math.abs(n) < 1e-4)) return n.toExponential(8).replace(/0+e/, "e");
  return n.toPrecision(10).replace(/0+$/, "").replace(/\.$/, "");
}

function updateAxisInputsFromResponse(data, ids) {
  if (!data || !ids) return;
  const pairs = [
    [ids.min, data.cut_e_min],
    [ids.max, data.cut_e_max],
    [ids.bin, data.bin_width]
  ];
  for (const [id, value] of pairs) {
    const el = byId(id);
    if (!el || value === undefined || value === null) continue;
    el.value = formatAxisInputNumber(value);
  }
  saveInputState();
}

function spectrumDataSourceKey() {
  return JSON.stringify([text("sig_path").trim(), text("ch_source").trim(), text("file_type").trim()]);
}

function setSpectrumTimeMetadata(data, options = {}) {
  if (!data) return;
  const forceTimeWindow = options.forceTimeWindow ?? false;

  let startLocal = "";
  if ("time_start" in data) {
    const el = byId("time_start_str");
    startLocal = normalizeSpectrumTimeText(data.time_start);
    if (el) el.value = startLocal;
  } else {
    startLocal = normalizeSpectrumTimeText(byId("time_start_str")?.value || "");
  }

  if ("time_real" in data) {
    const el = byId("time_real_str");
    if (el) el.value = normalizeSpectrumDurationText(data.time_real) || "";
  }

  const realSeconds = durationToSeconds(data.time_real || text("time_real_str"));
  const defaultMin = normalizeSpectrumTimeText(data.time_min) || startLocal;
  const defaultMax = normalizeSpectrumTimeText(data.time_max) || addSecondsToSpectrumTimeText(startLocal, realSeconds ?? 0);

  const minEl = byId("time_min_str");
  if (minEl && (forceTimeWindow || !minEl.value) && defaultMin) minEl.value = defaultMin;

  const maxEl = byId("time_max_str");
  if (maxEl && (forceTimeWindow || !maxEl.value) && defaultMax) maxEl.value = defaultMax;

  saveInputState();
}

function parseTimeStepSeconds(value) {
  const seconds = durationToSeconds(value);
  return seconds === null ? 0 : Math.max(0, seconds);
}

function shiftSpectrumTimeText(value, deltaSeconds) {
  const d = parseSpectrumTimeText(value);
  if (!d) return "";
  d.setSeconds(d.getSeconds() + Math.round(deltaSeconds));
  return formatSpectrumDate(d);
}

function applySpectrumTimeStep(direction) {
  const stepSeconds = parseTimeStepSeconds(text("time_step_str"));
  if (!stepSeconds) {
    setSpectrumMessage("Time Step is empty or invalid. Use HH:MM:SS.");
    return;
  }

  const stepEl = byId("time_step_str");
  if (stepEl) stepEl.value = formatDurationSeconds(stepSeconds);

  const delta = stepSeconds * direction;
  const target = text("step_target") || "0";
  const minEl = byId("time_min_str");
  const maxEl = byId("time_max_str");

  if ((target === "0" || target === "2") && minEl) {
    const next = shiftSpectrumTimeText(minEl.value, delta);
    if (next) minEl.value = next;
  }
  if ((target === "1" || target === "2") && maxEl) {
    const next = shiftSpectrumTimeText(maxEl.value, delta);
    if (next) maxEl.value = next;
  }

  saveInputState();
  scheduleSpectrumAutoLoad();
}

