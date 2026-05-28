const DEFAULT_POLAR_TABLE_STATE = {
  headers: ["deg(2min)", "ch5", "ch6", "ch7", "ch8"],
  phi: ["φ [deg]", "0", "180", "90", "270"],
  rows: [
    ["0", "587", "425", "740", "612"],
    ["10", "459", "314", "744", "601"],
    ["20", "368", "228", "833", "712"],
    ["30", "281", "146", "921", "781"],
    ["40", "223", "195", "935", "803"],
    ["50", "300", "208", "953", "805"],
    ["60", "445", "268", "764", "674"],
    ["70", "566", "378", "728", "657"],
    ["80", "673", "461", "782", "641"],
    ["90", "619", "457", "808", "623"],
    ["100", "517", "344", "871", "692"],
    ["110", "365", "212", "901", "751"],
    ["120", "268", "185", "908", "791"],
    ["130", "181", "126", "890", "778"],
    ["140", "289", "178", "872", "782"],
    ["150", "434", "289", "806", "726"],
    ["150", "428", "289", "785", "717"],
    ["160", "504", "329", "655", "642"],
    ["170", "575", "374", "641", "575"]
  ]
};

let polarTableReady = false;
let polarTableState = null;
let polarSyncMuted = false;

function splitPolarLine(line) {
  return String(line || "").trim().split(/[\s,]+/).filter(Boolean);
}

function clonePolarTableState(state) {
  return JSON.parse(JSON.stringify(state));
}

function normalizePolarRow(row, length) {
  const out = Array.isArray(row) ? row.map(value => String(value ?? "")) : [];
  while (out.length < length) out.push("");
  return out.slice(0, length);
}

function normalizePolarTableState(state) {
  const fallback = clonePolarTableState(DEFAULT_POLAR_TABLE_STATE);
  const src = state || fallback;
  const length = Math.max(2, Array.isArray(src.headers) ? src.headers.length : fallback.headers.length);
  const rows = Array.isArray(src.rows) ? src.rows : fallback.rows;
  const normalized = {
    headers: normalizePolarRow(src.headers || fallback.headers, length),
    phi: normalizePolarRow(src.phi || fallback.phi, length),
    rows: rows.length ? rows.map(row => normalizePolarRow(row, length)) : [Array(length).fill("")]
  };
  normalized.phi[0] = "φ [deg]";
  return normalized;
}

function parsePolarAnglesText(angleText, detectorCount) {
  const parts = String(angleText || "").trim().split(/[\s,]+/).filter(Boolean);
  const values = Array(detectorCount).fill("");
  parts.slice(0, detectorCount).forEach((value, index) => { values[index] = value; });
  return values;
}


function detectorAnglesTextFromState(state = polarTableState) {
  if (!state) return "";
  return normalizePolarRow(state.phi || [], state.headers.length).slice(1).map(value => String(value ?? "").trim()).join(" ").trim();
}

function countsTextFromState(state = polarTableState) {
  if (!state) return "";
  const length = state.headers.length;
  const lines = [normalizePolarRow(state.headers, length).join("\t")];
  (state.rows || []).forEach(row => {
    lines.push(normalizePolarRow(row, length).join("\t"));
  });
  return lines.join("\n");
}

function setPolarInputValue(id, value) {
  const el = byId(id);
  if (!el) return;
  const next = String(value ?? "");
  if (el.value !== next) el.value = next;
  if (id === "polar_detector_angles_deg" && typeof syncInputTitle === "function") syncInputTitle(el);
}

function writePolarTextInputsFromState({dataText = true, detectorAngles = true} = {}) {
  if (!polarTableState) return;
  polarSyncMuted = true;
  try {
    if (dataText) setPolarInputValue("polar_data_text", countsTextFromState(polarTableState));
    if (detectorAngles) setPolarInputValue("polar_detector_angles_deg", detectorAnglesTextFromState(polarTableState));
  } finally {
    polarSyncMuted = false;
  }
}

function polarTableStateFromText() {
  const lines = String(text("polar_data_text") || "").split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (lines.length < 2) return clonePolarTableState(DEFAULT_POLAR_TABLE_STATE);

  const headers = splitPolarLine(lines[0]);
  if (headers.length < 2) return clonePolarTableState(DEFAULT_POLAR_TABLE_STATE);

  const detectorCount = headers.length - 1;
  const angleValues = parsePolarAnglesText(text("polar_detector_angles_deg"), detectorCount);
  const phi = ["φ [deg]", ...angleValues];
  const rows = [];

  for (const line of lines.slice(1)) {
    const parts = splitPolarLine(line);
    if (!parts.length) continue;
    rows.push(normalizePolarRow(parts, headers.length));
  }

  return normalizePolarTableState({
    headers: normalizePolarRow(headers, headers.length),
    phi: normalizePolarRow(phi, headers.length),
    rows: rows.length ? rows : [Array(headers.length).fill("")]
  });
}

function getSavedPolarTableState() {
  const raw = text("polar_table_state").trim();
  if (!raw) return null;
  try {
    const state = JSON.parse(raw);
    if (!Array.isArray(state?.headers) || state.headers.length < 2) return null;
    return normalizePolarTableState(state);
  } catch (err) {
    return null;
  }
}

function setSavedPolarTableState() {
  const hidden = byId("polar_table_state");
  if (!hidden || !polarTableState) return;
  hidden.value = JSON.stringify(polarTableState);
}

function getPolarTableStateFromDOM() {
  const table = byId("polarDataTable");
  if (!table) return normalizePolarTableState(polarTableState || DEFAULT_POLAR_TABLE_STATE);

  const headerInputs = [...table.querySelectorAll("input[data-role='header']")];
  const phiInputs = [...table.querySelectorAll("input[data-role='phi']")];
  const rows = [];

  table.querySelectorAll("tbody tr[data-row-index]").forEach(rowEl => {
    const rowInputs = [...rowEl.querySelectorAll("input[data-role='count']")];
    rows.push(rowInputs.map(input => input.value));
  });

  return normalizePolarTableState({
    headers: headerInputs.map(input => input.value),
    phi: ["φ [deg]", ...phiInputs.map(input => input.value)],
    rows
  });
}

function syncPolarTableState(save = true) {
  if (!polarTableReady || polarSyncMuted) return;
  polarTableState = getPolarTableStateFromDOM();
  setSavedPolarTableState();
  writePolarTextInputsFromState();
  if (save && typeof saveInputState === "function") saveInputState();
  adjustPolarTableSize();
}

function handlePolarTableCellInput() {
  syncPolarTableState(true);
}

function makePolarCellInput(value, role, attrs = {}) {
  const input = document.createElement("input");
  input.type = "text";
  input.value = value ?? "";
  input.dataset.role = role;

  const {readOnly = false, ...dataAttrs} = attrs;
  Object.entries(dataAttrs).forEach(([key, val]) => { input.dataset[key] = String(val); });
  if (readOnly) {
    input.readOnly = true;
    input.classList.add("readonly-cell-input");
    input.setAttribute("aria-readonly", "true");
  }

  if (!readOnly) {
    input.addEventListener("input", () => handlePolarTableCellInput());
    input.addEventListener("change", () => handlePolarTableCellInput());
  }
  return input;
}

const POLAR_TABLE_MIN_CELL_WIDTH_PX = 39; // 118 px / 3 from the previous variable-table cell minimum.
const POLAR_TABLE_MIN_HEIGHT_PX = 230;

function getHorizontalBoxExtraPx(element) {
  if (!element) return 0;
  const style = window.getComputedStyle(element);
  return [
    style.paddingLeft,
    style.paddingRight,
    style.borderLeftWidth,
    style.borderRightWidth
  ].reduce((sum, value) => sum + (parseFloat(value) || 0), 0);
}

function getContentBoxWidth(element) {
  if (!element) return 0;
  const rectWidth = element.getBoundingClientRect().width;
  return Math.max(0, rectWidth - getHorizontalBoxExtraPx(element));
}

function getPolarDefaultTableWidth(panel, frame) {
  const plot = document.querySelector(".polar-main-stack .plot-card .plot");
  const plotCard = document.querySelector(".polar-main-stack .plot-card");
  const candidates = [
    plot?.getBoundingClientRect().width,
    getContentBoxWidth(plotCard),
    getContentBoxWidth(panel),
    getContentBoxWidth(frame?.parentElement)
  ].filter(value => Number.isFinite(value) && value > 0);
  return Math.floor(candidates[0] || 0);
}

function resetPolarTableAutoWidth(panel, frame, wrapper, table) {
  panel.style.width = "";
  panel.style.minWidth = "";
  frame.style.width = "";
  frame.style.minWidth = "";
  wrapper.style.width = "";
  wrapper.style.minWidth = "";
  table.style.width = "";
  table.style.minWidth = "";
}

function adjustPolarTableSize() {
  const panel = byId("polar_table_input_panel");
  const frame = panel?.querySelector(".polar-table-resize-frame");
  const wrapper = byId("polarTableWrapper") || panel?.querySelector(".polar-table-wrapper");
  const table = byId("polarDataTable");
  if (!panel || panel.classList.contains("hidden") || !frame || !wrapper || !table) return;

  requestAnimationFrame(() => {
    const columnCount = Math.max(1, table.rows?.[0]?.cells?.length || polarTableState?.headers?.length || 1);

    // Clear the previous auto-expanded width before measuring.
    // Otherwise, after removing columns, the already-expanded table/card width is measured
    // as the new baseline and the table cannot shrink until the page is refreshed.
    resetPolarTableAutoWidth(panel, frame, wrapper, table);

    const defaultWidth = getPolarDefaultTableWidth(panel, frame);
    const minimumTableWidth = Math.ceil(columnCount * POLAR_TABLE_MIN_CELL_WIDTH_PX);
    const targetFrameWidth = Math.max(defaultWidth, minimumTableWidth);
    const contentHeight = Math.max(table.scrollHeight + 4, POLAR_TABLE_MIN_HEIGHT_PX);
    const needsExpansion = targetFrameWidth > defaultWidth + 1;

    if (needsExpansion) {
      const panelTargetWidth = Math.ceil(targetFrameWidth + getHorizontalBoxExtraPx(panel));
      panel.style.width = `${panelTargetWidth}px`;
      panel.style.minWidth = `${panelTargetWidth}px`;
    }

    frame.style.width = targetFrameWidth > 0 ? `${targetFrameWidth}px` : "100%";
    frame.style.minWidth = defaultWidth > 0 ? `${defaultWidth}px` : "100%";
    frame.style.height = `${contentHeight}px`;
    wrapper.style.width = "100%";
    wrapper.style.minWidth = "100%";
    wrapper.style.minHeight = `${contentHeight}px`;
    table.style.width = "100%";
    table.style.minWidth = `${minimumTableWidth}px`;
  });
}

function renderPolarTable() {
  const table = byId("polarDataTable");
  if (!table || !polarTableState) return;

  polarTableState = normalizePolarTableState(polarTableState);
  const length = polarTableState.headers.length;

  table.innerHTML = "";

  const thead = document.createElement("thead");
  const headerRow = document.createElement("tr");
  polarTableState.headers.forEach((value, colIndex) => {
    const cell = document.createElement("th");
    cell.appendChild(makePolarCellInput(value, "header", {colIndex}));
    headerRow.appendChild(cell);
  });
  thead.appendChild(headerRow);

  const phiRow = document.createElement("tr");
  phiRow.className = "polar-phi-row";
  polarTableState.phi.forEach((value, colIndex) => {
    const cell = document.createElement(colIndex === 0 ? "th" : "td");
    if (colIndex === 0) {
      cell.title = "Detector azimuthal position phi in degrees";
      cell.appendChild(makePolarCellInput("φ [deg]", "phi-label", {colIndex, readOnly: true}));
    } else {
      cell.appendChild(makePolarCellInput(value, "phi", {colIndex, detectorIndex: colIndex - 1}));
    }
    phiRow.appendChild(cell);
  });
  thead.appendChild(phiRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  polarTableState.rows.forEach((row, rowIndex) => {
    const tr = document.createElement("tr");
    tr.dataset.rowIndex = String(rowIndex);
    row.forEach((value, colIndex) => {
      const cell = document.createElement(colIndex === 0 ? "th" : "td");
      cell.appendChild(makePolarCellInput(value, "count", {rowIndex, colIndex}));
      tr.appendChild(cell);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);

  setSavedPolarTableState();
  adjustPolarTableSize();
}

function activatePolarInputMode(mode) {
  const selectedMode = mode === "table" ? "table" : "text";
  const select = byId("polar_input_mode");
  if (select && select.value !== selectedMode) select.value = selectedMode;
  byId("polar_text_input_panel")?.classList.toggle("hidden", selectedMode !== "text");
  byId("polar_table_input_panel")?.classList.toggle("hidden", selectedMode !== "table");
  const polarPanel = document.querySelector('.app-panel[data-panel="polar"]');
  polarPanel?.classList.toggle("polar-table-active", selectedMode === "table");
  if (selectedMode === "table") {
    requestAnimationFrame(() => {
      adjustPolarTableSize();
      if (typeof resizeVisiblePlots === "function") resizeVisiblePlots();
    });
  }
}

function inferNextDetectorName(headers) {
  const detectorHeaders = headers.slice(1);
  let maxCh = 0;
  detectorHeaders.forEach(name => {
    const match = String(name || "").match(/^ch\s*(\d+)$/i);
    if (match) maxCh = Math.max(maxCh, Number(match[1]));
  });
  return maxCh > 0 ? `ch${maxCh + 1}` : `ch${detectorHeaders.length + 1}`;
}

function addPolarTableRow() {
  syncPolarTableState(false);
  const length = polarTableState.headers.length;
  const row = Array(length).fill("");
  const lastAlpha = Number(polarTableState.rows.at(-1)?.[0]);
  const prevAlpha = Number(polarTableState.rows.at(-2)?.[0]);
  if (Number.isFinite(lastAlpha)) {
    const step = Number.isFinite(prevAlpha) ? lastAlpha - prevAlpha : 10;
    row[0] = String(lastAlpha + (Number.isFinite(step) && step !== 0 ? step : 10));
  }
  polarTableState.rows.push(row);
  renderPolarTable();
  syncPolarTableState(true);
}

function addPolarTableColumn() {
  syncPolarTableState(false);
  const nextName = inferNextDetectorName(polarTableState.headers);
  polarTableState.headers.push(nextName);
  polarTableState.phi.push("");
  polarTableState.rows.forEach(row => row.push(""));
  renderPolarTable();
  syncPolarTableState(true);
}

function removePolarTableRow() {
  syncPolarTableState(false);
  if (polarTableState.rows.length > 1) polarTableState.rows.pop();
  renderPolarTable();
  syncPolarTableState(true);
}

function removePolarTableColumn() {
  syncPolarTableState(false);
  if (polarTableState.headers.length <= 2) return;
  polarTableState.headers.pop();
  polarTableState.phi.pop();
  polarTableState.rows.forEach(row => row.pop());
  renderPolarTable();
  syncPolarTableState(true);
}

function importPolarTextToTable() {
  polarTableState = polarTableStateFromText();
  renderPolarTable();
  syncPolarTableState(true);
}

function handlePolarDataTextInput() {
  if (polarSyncMuted || !polarTableReady) return;
  polarTableState = polarTableStateFromText();
  renderPolarTable();
  setSavedPolarTableState();
  writePolarTextInputsFromState({dataText: false, detectorAngles: true});
  if (typeof saveInputState === "function") saveInputState();
  adjustPolarTableSize();
}

function handlePolarDetectorAnglesTextInput() {
  if (polarSyncMuted || !polarTableReady) return;

  // Keep the exact text the user is typing in the Detector position [deg] box.
  // Rewriting this field during its own input event normalizes separators, so a
  // just-typed space or comma appears to be rejected.  We only use the text to
  // update the phi row in the variable-size table, while preserving the input
  // value verbatim.
  polarTableState = polarTableStateFromText();
  renderPolarTable();
  setSavedPolarTableState();
  writePolarTextInputsFromState({dataText: false, detectorAngles: false});
  if (typeof syncInputTitle === "function") syncInputTitle("polar_detector_angles_deg");
  if (typeof saveInputState === "function") saveInputState();
  adjustPolarTableSize();
}

function normalizePolarAngleDeg(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  const normalized = ((n % 360) + 360) % 360;
  return Math.abs(normalized) < 1e-10 ? 0 : normalized;
}

function formatPolarAngleDeg(value) {
  const normalized = normalizePolarAngleDeg(value);
  const rounded = Math.round(normalized * 1e8) / 1e8;
  if (Math.abs(rounded - Math.round(rounded)) < 1e-8) return String(Math.round(rounded));
  return String(rounded).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
}

function parsePolarAngleNumber(value) {
  const textValue = String(value ?? "").trim();
  if (!textValue) return null;
  const numeric = Number(textValue);
  return Number.isFinite(numeric) ? numeric : null;
}

function getAutoFillDetectorAnchor(phiValues) {
  const detectorAngles = Array.isArray(phiValues) ? phiValues.slice(1) : [];
  const first = parsePolarAngleNumber(detectorAngles[0]);
  if (first !== null) return {index: 0, value: first};

  let minIndex = -1;
  let minValue = Infinity;
  detectorAngles.forEach((value, index) => {
    const numeric = parsePolarAngleNumber(value);
    if (numeric !== null && numeric < minValue) {
      minValue = numeric;
      minIndex = index;
    }
  });

  if (minIndex >= 0) return {index: minIndex, value: minValue};
  return {index: 0, value: 0};
}

function autoFillPolarDetectorAngles() {
  if (!polarTableReady) setupPolarTableInputUI();

  const mode = text("polar_input_mode") || "text";
  if (mode === "table") {
    syncPolarTableState(false);
  } else {
    polarTableState = polarTableStateFromText();
  }

  polarTableState = normalizePolarTableState(polarTableState || DEFAULT_POLAR_TABLE_STATE);
  const detectorCount = Math.max(0, polarTableState.headers.length - 1);
  if (detectorCount <= 0) return;

  const step = 360 / detectorCount;
  const anchor = getAutoFillDetectorAnchor(polarTableState.phi);
  const filledAngles = Array.from({length: detectorCount}, (_, index) => {
    return formatPolarAngleDeg(anchor.value + (index - anchor.index) * step);
  });
  polarTableState.phi = ["φ [deg]", ...filledAngles];

  renderPolarTable();
  setSavedPolarTableState();
  writePolarTextInputsFromState({dataText: true, detectorAngles: true});
  if (typeof saveInputState === "function") saveInputState();
  adjustPolarTableSize();
}

function setupPolarTableInputUI() {
  if (polarTableReady) return;
  polarTableReady = true;

  polarTableState = getSavedPolarTableState() || polarTableStateFromText();
  renderPolarTable();
  writePolarTextInputsFromState();
  activatePolarInputMode(text("polar_input_mode") || "text");

  byId("polar_input_mode")?.addEventListener("change", event => {
    activatePolarInputMode(event.target.value);
    syncPolarTableState(true);
  });
  byId("polar_data_text")?.addEventListener("input", handlePolarDataTextInput);
  byId("polar_data_text")?.addEventListener("change", handlePolarDataTextInput);
  byId("polar_detector_angles_deg")?.addEventListener("input", handlePolarDetectorAnglesTextInput);
  byId("polar_detector_angles_deg")?.addEventListener("change", handlePolarDetectorAnglesTextInput);
  byId("polarImportTextBtn")?.addEventListener("click", importPolarTextToTable);
  byId("polarAddRowBtn")?.addEventListener("click", addPolarTableRow);
  byId("polarAddColumnBtn")?.addEventListener("click", addPolarTableColumn);
  byId("polarRemoveRowBtn")?.addEventListener("click", removePolarTableRow);
  byId("polarRemoveColumnBtn")?.addEventListener("click", removePolarTableColumn);
  byId("polarAutoFillBtn")?.addEventListener("click", autoFillPolarDetectorAngles);
  window.addEventListener("resize", () => adjustPolarTableSize());
}

function isFiniteNumberString(value) {
  const s = String(value ?? "").trim();
  if (!s) return false;
  const n = Number(s);
  return Number.isFinite(n);
}

function buildPolarPayloadFromTable() {
  syncPolarTableState(false);
  const state = polarTableState;
  const headers = normalizePolarRow(state.headers, state.headers.length).map(value => String(value).trim());

  if (headers.length < 2) throw new Error("The table must contain one alpha column and at least one detector column.");
  if (!headers[0]) headers[0] = "deg";

  const detectors = headers.slice(1);
  const emptyDetectors = detectors.map((det, index) => ({det, index})).filter(item => !item.det);
  if (emptyDetectors.length) throw new Error("Every detector variable name in the first row must be filled.");

  const canonical = detectors.map(det => det.toUpperCase());
  const duplicated = canonical.find((det, index) => canonical.indexOf(det) !== index);
  if (duplicated) throw new Error(`Detector variable names must be unique. Duplicate: ${duplicated}`);

  const detectorAngles = {};
  detectors.forEach((det, index) => {
    const phi = state.phi[index + 1];
    if (!isFiniteNumberString(phi)) throw new Error(`The phi angle for ${det} must be numeric.`);
    detectorAngles[det] = Number(phi);
  });

  const dataLines = [headers.join("\t")];
  let validRowCount = 0;
  state.rows.forEach((row, rowIndex) => {
    const values = normalizePolarRow(row, headers.length).map(value => String(value).trim());
    const isEmpty = values.every(value => value === "");
    if (isEmpty) return;
    values.forEach((value, colIndex) => {
      if (!isFiniteNumberString(value)) {
        const name = colIndex === 0 ? headers[0] : detectors[colIndex - 1];
        throw new Error(`Row ${rowIndex + 3}, column ${name} must be numeric.`);
      }
    });
    dataLines.push(values.join("\t"));
    validRowCount += 1;
  });

  if (!validRowCount) throw new Error("The table must contain at least one numeric data row from row 3 onward.");
  return {
    data_text: dataLines.join("\n"),
    detector_angles_deg: detectorAngles
  };
}

function collectPolarParams() {
  const mode = text("polar_input_mode") || "text";
  if (mode === "table") return buildPolarPayloadFromTable();
  return {
    data_text: text("polar_data_text"),
    detector_angles_deg: text("polar_detector_angles_deg")
  };
}

function initializePolarPanel() {
  setupPolarTableInputUI();
  setPolarState("IDLE");
  drawPlaceholderPlot("polarNormPlot", "Input detector-count data, then click Update Polar.", "α [deg]", "Normalized counts");
  drawPlaceholderPlot("polarMuPlot", "Input detector-count data, then click Update Polar.", "α [deg]", "μ(α)");
  drawPlaceholderPlot("polarAvgMuPlot", "Input detector-count data, then click Update Polar.", "α [deg]", "μ(α)");
}

function drawPolarResults(data, cache = true) {
  const detectors = data.detectors || [];
  const normTraces = [];
  detectors.forEach((det, index) => {
    const color = detectorColor(index);
    normTraces.push({
      x: data.alpha,
      y: data.normalized?.[det] || [],
      type: "scatter",
      mode: "markers",
      marker: {color},
      name: `${det} data`
    });
    normTraces.push({
      x: data.alpha_dense,
      y: data.fit_dense?.[det] || [],
      type: "scatter",
      mode: "lines",
      line: {color},
      name: `${det} fit`
    });
  });
  const normBase = layoutBase("Quarter-wave plate angle α [deg]", "Normalized counts", {
    margin: {l: 110, b: 104}
  });
  Plotly.react("polarNormPlot", normTraces, {
    ...normBase,
    legend: {orientation: "h", x: 0, y: 1.14, xanchor: "left", yanchor: "bottom"}
  }, {responsive: true});
  markPlotReady("polarNormPlot");

  const muTraces = detectors.map((det, index) => ({
    x: data.alpha_dense,
    y: data.mu_dense?.[det] || [],
    type: "scatter",
    mode: "lines",
    line: {color: detectorColor(index)},
    name: det
  }));
  const muBase = layoutBase("Quarter-wave plate angle α [deg]", "μ(α)", {
    margin: {b: 104}
  });
  Plotly.react("polarMuPlot", muTraces, {
    ...muBase,
    yaxis: mergePlotAxis(muBase.yaxis, {range: [-0.05, 1.05]}),
    legend: {orientation: "h", x: 0, y: 1.14, xanchor: "left", yanchor: "bottom"}
  }, {responsive: true});
  markPlotReady("polarMuPlot");

  const avgTraces = [
    {
      x: data.alpha_dense || [],
      y: data.mu_mean || [],
      type: "scatter",
      mode: "lines",
      line: {width: 2},
      hovertemplate: "α=%{x:.3g}°<br>mean curve μ=%{y:.4f}<extra></extra>",
      name: "mean curve"
    },
    {
      x: data.alpha || [],
      y: data.mu_mean_data || [],
      type: "scatter",
      mode: "markers",
      marker: {size: 7},
      error_y: {
        type: "data",
        array: data.mu_std_data || [],
        visible: true,
        thickness: 1.5,
        width: 4
      },
      customdata: data.mu_std_data || [],
      hovertemplate: "α=%{x:.3g}°<br>mean μ(data)=%{y:.4f}<br>SEM=%{customdata:.4f}<extra></extra>",
      name: "data"
    }
  ];
  const avgMuBase = layoutBase("Quarter-wave plate angle α [deg]", "μ(α)", {
    margin: {b: 104}
  });
  Plotly.react("polarAvgMuPlot", avgTraces, {
    ...avgMuBase,
    yaxis: mergePlotAxis(avgMuBase.yaxis, {range: [-0.05, 1.05]}),
    legend: {orientation: "h", x: 0, y: 1.14, xanchor: "left", yanchor: "bottom"}
  }, {responsive: true});
  markPlotReady("polarAvgMuPlot");

  if (cache) DashboardCache.set("polar.current", data);
}

async function updatePolar() {
  saveInputState();
  setPolarState("RUNNING");
  try {
    const data = await postJSON("/api/polar/calc", collectPolarParams());
    setPolarState(data.state || (data.ok ? "DONE" : "ERROR"));
    if (!data.ok) {
      alert(data.message || "Polar calculation failed.");
      return;
    }
    drawPolarResults(data, true);
  } catch (err) {
    setPolarState("ERROR");
    alert(`Polar calculation failed: ${err?.message || err}`);
  }
}

let polarPanelEventsBound = false;
function bindPolarPanelEvents() {
  if (polarPanelEventsBound) return;
  polarPanelEventsBound = true;
  byId("polarCalcBtn")?.addEventListener("click", updatePolar);
}
