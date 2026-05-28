const INPUT_STATE_KEY = "vigas.dashboard.inputs.v2";

const icsInputIds = ["ics_LB", "ics_EE", "ics_THETA_UB", "ics_NDOTS"];
const csInputIds = ["cs_Ei", "cs_THETA_LB", "cs_THETA_UB", "cs_NDOTS", "cs_THETA_INPUT1", "cs_THETA_INPUT2"];
const simParamIds = [
  "E_e", "sigE_e", "nE_e", "sigX_e", "sigY_e", "sigZ_e", "nX_e", "nY_e", "nZ_e",
  "emitX", "emitY", "alphaX", "alphaY", "beamCharge",
  "WL", "sigWL", "nWL_L", "sigX_L", "sigY_L", "sigZ_L", "pulseEnergy", "S1", "S2", "S3",
  "e_i", "Mode", "nSteps", "N_total", "Threads"
];
const simTextParamIds = ["USER", "Output"];
const plotParamIds = ["distance", "collecting_angle", "E_min", "E_max", "N_Bins", "Angle_RB_flux", "ROI_angle", "pixels"];
const spectrumRegularInputIds = [
  "fit_regular", "fit_peak_center", "fit_regular_mu_width", "fit_regular_lambda_mu",
  "fit_regular_rb_center", "fit_regular_rb_min", "fit_regular_rb_max", "fit_regular_lambda_center", "fit_regular_lambda_band",
  "fit_regular_rb_l_center", "fit_regular_rb_l_min", "fit_regular_rb_l_max", "fit_regular_lambda_rb_l_center", "fit_regular_lambda_rb_l_band",
  "fit_regular_rb_r_center", "fit_regular_rb_r_min", "fit_regular_rb_r_max", "fit_regular_lambda_rb_r_center", "fit_regular_lambda_rb_r_band",
  "fit_regular_tau_sigma_max", "fit_regular_lambda_tau"
];
const spectrumInputIds = [
  "spectrumParamPageSelect",
  "sig_path", "ch_source", "file_type", "cal_c0", "cal_c1", "cut_e_min", "cut_e_max", "bin_width",
  "time_start_str", "time_real_str", "time_min_str", "time_max_str", "exclude_path", "time_step_str", "step_target",
  "fit_e_min", "fit_e_max", "fit_plot_e_min", "fit_plot_e_max", "fit_mode", "fit_linear", "fit_wls",
  ...spectrumRegularInputIds,
  "fit_scan_span", "fit_scan_step", "fit_scan_max_fits", "fit_scan_threads", "fit_scan_target_rb", "theta_deg"
];
const fluxRegularInputIds = [
  "flux_fit_regular", "flux_fit_peak_center", "flux_fit_regular_mu_width", "flux_fit_regular_lambda_mu",
  "flux_fit_regular_rb_center", "flux_fit_regular_rb_min", "flux_fit_regular_rb_max", "flux_fit_regular_lambda_center", "flux_fit_regular_lambda_band",
  "flux_fit_regular_rb_l_center", "flux_fit_regular_rb_l_min", "flux_fit_regular_rb_l_max", "flux_fit_regular_lambda_rb_l_center", "flux_fit_regular_lambda_rb_l_band",
  "flux_fit_regular_rb_r_center", "flux_fit_regular_rb_r_min", "flux_fit_regular_rb_r_max", "flux_fit_regular_lambda_rb_r_center", "flux_fit_regular_lambda_rb_r_band",
  "flux_fit_regular_tau_sigma_max", "flux_fit_regular_lambda_tau"
];
const fluxInputIds = [
  "fluxParamPageSelect", "fluxPlotSelect",
  "flux_file_path", "flux_channel", "flux_file_type", "flux_E", "flux_CF",
  "flux_A", "flux_B", "flux_K", "flux_C", "flux_cut_e_min", "flux_cut_e_max", "flux_bin_width",
  "flux_time_start_str", "flux_time_real_str", "flux_time_min_str", "flux_time_max_str",
  "flux_exclude_path", "flux_time_step_str", "flux_step_target",
  "flux_fit_e_min", "flux_fit_e_max", "flux_fit_plot_e_min", "flux_fit_plot_e_max", "flux_fit_mode", "flux_fit_linear", "flux_fit_wls",
  ...fluxRegularInputIds,
  "flux_calc_ratio"
];
const polarInputIds = ["polar_input_mode", "polar_data_text", "polar_detector_angles_deg", "polar_table_state"];
const ccdInputIds = [
  "ccdCameraSource", "ccdAgentHost", "ccdAgentPort", "ccdExposureMs", "ccdGain",
  "ccdColormap", "ccdDisplayControlGroup", "ccdVmin", "ccdVmax", "ccdAutoLowerPercent", "ccdAutoUpperPercent",
  "ccdCentroidBackgroundPercent", "ccdCentroidClipPercent", "ccdCentroidThresholdPercent", "ccdCentroidRmsRadiusFactor"
];
const pathTooltipInputIds = ["sig_path", "exclude_path", "flux_file_path", "flux_exclude_path", "polar_detector_angles_deg"];

function syncInputTitle(elOrId) {
  const el = typeof elOrId === "string" ? byId(elOrId) : elOrId;
  if (!el) return;
  el.title = el.value || "";
}

function setupPathInputTooltips() {
  for (const id of pathTooltipInputIds) {
    const el = byId(id);
    if (!el) continue;
    const update = () => syncInputTitle(el);
    el.addEventListener("input", update);
    el.addEventListener("change", update);
    el.addEventListener("mouseenter", update);
    update();
  }
}

const allInputIds = [
  "calculationModeSelect",
  ...icsInputIds,
  ...csInputIds,
  ...simParamIds,
  ...simTextParamIds, ...plotParamIds, "icsimParamPageSelect", "icsimPlotSelect", "stokesSelect",
  ...spectrumInputIds,
  ...fluxInputIds,
  ...polarInputIds,
  ...ccdInputIds
];

let activePanel = "home";
let initializedPanels = new Set();
let statusTimer = null;
let lastICSimPlotData = null;
let currentSpectrum = null;
let currentSpectrumFit = null;
let csRequestId = 0;
let spectrumLoadRequestId = 0;
let spectrumLoadInFlight = false;
let pendingSpectrumAutoLoad = false;
let pendingSpectrumResetTimeWindow = false;
let pendingSpectrumAutoscale = false;
let pendingSpectrumForceReload = false;
let spectrumLastDataSourceKey = "";
let currentFlux = null;
let currentFluxFit = null;
let fluxLoadRequestId = 0;
let fluxLoadInFlight = false;
let pendingFluxAutoLoad = false;
let pendingFluxResetTimeWindow = false;
let pendingFluxAutoscale = false;
let fluxLastDataSourceKey = "";


function getSavedInputs() {
  try {
    return JSON.parse(sessionStorage.getItem(INPUT_STATE_KEY) || "{}");
  } catch {
    return {};
  }
}

const inputDefaultMigrations = {
  fit_scan_max_fits: { from: "500", to: "10000" },
  fit_scan_threads: { from: "8", to: "16" },
};

function restoreInputState() {
  const saved = getSavedInputs();
  for (const id of allInputIds) {
    const el = byId(id);
    if (!el || !(id in saved)) continue;
    const migration = inputDefaultMigrations[id];
    el.value = migration && String(saved[id]) === migration.from ? migration.to : saved[id];
    if (pathTooltipInputIds.includes(id)) syncInputTitle(el);
  }
}

function saveInputState() {
  const state = getSavedInputs();
  for (const id of allInputIds) {
    const el = byId(id);
    if (!el) continue;
    state[id] = el.value;
  }
  sessionStorage.setItem(INPUT_STATE_KEY, JSON.stringify(state));
}

function bindInputPersistence() {
  for (const id of allInputIds) {
    const el = byId(id);
    if (!el) continue;
    el.addEventListener("input", saveInputState);
    el.addEventListener("change", saveInputState);
  }
}

function getHashCandidate() {
  return (window.location.hash || "#home").replace("#", "").trim().toLowerCase();
}

function getHashCalculationMode() {
  const candidate = getHashCandidate();
  return ["ics", "cs"].includes(candidate) ? candidate : "";
}

function getHashPanel() {
  const candidate = getHashCandidate();
  if (["ics", "cs", "calculation"].includes(candidate)) return "calculation";
  return ["home", "icsim", "spectrum", "flux", "polar", "ccd"].includes(candidate) ? candidate : "home";
}

function showPanel(panelName) {
  activePanel = panelName;
  document.body.dataset.activePanel = panelName;
  document.querySelectorAll(".app-panel").forEach(panel => {
    panel.classList.toggle("active", panel.dataset.panel === panelName);
  });
  document.querySelectorAll("[data-panel-link]").forEach(link => {
    link.classList.toggle("active", link.dataset.panelLink === panelName);
  });
  if (panelName === "calculation") {
    const modeFromHash = getHashCalculationMode();
    if (modeFromHash && typeof activateCalculationMode === "function") {
      activateCalculationMode(modeFromHash, {save: false, resize: false});
    }
  }
  ensurePanelInitialized(panelName);
  setTimeout(resizeVisiblePlots, 50);
}

function resizeVisiblePlots() {
  const panel = document.querySelector(`.app-panel[data-panel="${activePanel}"]`);
  if (!panel || !window.Plotly) return;
  panel.querySelectorAll(".js-plot-ready").forEach(div => {
    try { Plotly.Plots.resize(div); } catch (err) { console.warn("Plot resize failed:", err); }
  });
}

function markPlotReady(divId) {
  const div = byId(divId);
  if (div) div.classList.add("js-plot-ready");
}

function setStatePill(pillId, state) {
  const value = state || "IDLE";
  setText(pillId, value);
}

function setCalculatorState(kind, state) {
  setStatePill(`${kind}StatePill`, state);
}

function setSpectrumState(state) {
  setStatePill("spectrumStatePill", state || "IDLE");
}

function setFluxState(state) {
  setStatePill("fluxStatePill", state || "IDLE");
}

function setFluxMessage(value) {
  setText("fluxMsg", value || "");
}

function appendFluxMessage(value) {
  if (!value) return;
  const el = byId("fluxMsg");
  if (!el) return;
  const current = el.textContent || "";
  el.textContent = current ? `${current}\n${value}` : value;
  el.scrollTop = el.scrollHeight;
}

function setPolarState(state) {
  setStatePill("polarStatePill", state || "IDLE");
}

function setSpectrumMessage(value) {
  setText("specMsg", value || "");
}

function appendSpectrumMessage(value) {
  if (!value) return;
  const el = byId("specMsg");
  if (!el) return;
  const current = el.textContent || "";
  el.textContent = current ? `${current}\n${value}` : value;
  el.scrollTop = el.scrollHeight;
}


function activateICSimParamPage(pageName = "electron") {
  const validPages = ["electron", "laser", "setup"];
  const page = validPages.includes(pageName) ? pageName : "electron";
  const select = byId("icsimParamPageSelect");
  if (select && select.value !== page) select.value = page;

  document.querySelectorAll("[data-param-page]").forEach(panel => {
    panel.classList.toggle("active", panel.dataset.paramPage === page);
  });
}

function activateSpectrumParamPage(pageName = "load") {
  const validPages = ["load", "time", "fit"];
  const page = validPages.includes(pageName) ? pageName : "load";
  const select = byId("spectrumParamPageSelect");
  if (select && select.value !== page) select.value = page;

  document.querySelectorAll("[data-spectrum-param-page]").forEach(panel => {
    panel.classList.toggle("active", panel.dataset.spectrumParamPage === page);
  });
}

function activateFluxParamPage(pageName = "load") {
  const validPages = ["load", "time", "fit"];
  const page = validPages.includes(pageName) ? pageName : "load";
  const select = byId("fluxParamPageSelect");
  if (select && select.value !== page) select.value = page;

  document.querySelectorAll("[data-flux-param-page]").forEach(panel => {
    panel.classList.toggle("active", panel.dataset.fluxParamPage === page);
  });
}

