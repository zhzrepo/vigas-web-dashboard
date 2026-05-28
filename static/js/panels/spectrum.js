async function updateSpectrumStatus(options = {}) {
  try {
    const data = await getJSON("/api/spectrum/status");
    setSpectrumState(data.state || "IDLE");
    setSpectrumTimeMetadata(data);
    if (options.updateMessage && data.message) setSpectrumMessage(data.message);
    return data;
  } catch (err) {
    setSpectrumState("ERROR");
    if (options.updateMessage) setSpectrumMessage(`Spectrum status failed: ${err?.message || err}`);
    return null;
  }
}


let spectrumFitScanRunning = false;
let spectrumFitScanPollTimer = null;
let spectrumFitScanBestTargetKey = "";

function formatSpectrumReadoutLabel(point) {
  return `(${fmt(point.x, 6)}, ${fmt(point.y, 6)})`;
}

const spectrumPinnedReadoutController = SpectrumFluxCommon.createPinnedReadoutController({
  plotId: "specPlot",
  idPrefix: "spectrum-pin",
  warnLabel: "Spectrum",
  normalizeX: value => Number(value),
  normalizeY: value => Number(value),
  validate: (x, y) => Number.isFinite(x) && Number.isFinite(y),
  formatLabel: formatSpectrumReadoutLabel,
  xKey: SpectrumFluxCommon.numericKey,
  yKey: SpectrumFluxCommon.numericKey,
  boundFlag: "__spectrumPinnedReadoutEventsBound"
});

const spectrumFitToggleController = SpectrumFluxCommon.createFitToggleController({
  linearHiddenId: "fit_linear",
  wlsHiddenId: "fit_wls",
  linearButtonId: "fitLinearToggleBtn",
  wlsButtonId: "fitWlsToggleBtn",
  defaultLinear: true,
  defaultWls: false,
  boundFlag: "__spectrumFitToggleBound"
});

const spectrumPanelState = SpectrumFluxCommon.createPanelStateController({
  setState: setSpectrumState,
  setMessage: setSpectrumMessage
});

function normalizeSpectrumBool(value, defaultValue = false) {
  const textValue = String(value ?? "").trim().toLowerCase();
  if (["1", "true", "yes", "on"].includes(textValue)) return true;
  if (["0", "false", "no", "off"].includes(textValue)) return false;
  return Boolean(defaultValue);
}

function getSpectrumFitRegularEnabled() {
  return normalizeSpectrumBool(text("fit_regular"), false);
}

function setSpectrumFitRegularEnabled(enabled, options = {}) {
  const hidden = byId("fit_regular");
  const button = byId("fitRegularToggleBtn");
  const isEnabled = Boolean(enabled);
  if (hidden) hidden.value = isEnabled ? "1" : "0";
  if (button) {
    button.textContent = `Regular ${isEnabled ? "On" : "Off"}`;
    button.classList.toggle("primary", isEnabled);
    button.setAttribute("aria-pressed", isEnabled ? "true" : "false");
    button.dataset.fitRegular = isEnabled ? "true" : "false";
  }
  updateSpectrumFitControlsVisibility();
  if (options.save !== false) saveInputState();
}

function refreshSpectrumFitRegularButton() {
  setSpectrumFitRegularEnabled(getSpectrumFitRegularEnabled(), {save: false});
}

function getSpectrumFitMode() {
  const mode = Number(num("fit_mode"));
  if ([0, 2, 3].includes(mode)) return mode;
  const el = byId("fit_mode");
  if (el) el.value = "0";
  return 0;
}

function spectrumRegularModeKind(mode = getSpectrumFitMode()) {
  if (Number(mode) === 2) return "split";
  if (Number(mode) === 3) return "emg";
  return "gauss";
}

function updateSpectrumFitControlsVisibility() {
  const mode = getSpectrumFitMode();
  const regularOn = getSpectrumFitRegularEnabled();
  const kind = spectrumRegularModeKind(mode);
  byId("fitRegularParams")?.classList.toggle("is-hidden", !regularOn);
  document.querySelectorAll("#fitRegularParams .regular-rb-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || !(kind === "gauss" || kind === "emg"));
  });
  document.querySelectorAll("#fitRegularParams .regular-gauss-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || kind !== "gauss");
  });
  document.querySelectorAll("#fitRegularParams .regular-split-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || kind !== "split");
  });
  document.querySelectorAll("#fitRegularParams .regular-emg-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || kind !== "emg");
  });
  const regularBtn = byId("fitRegularToggleBtn");
  if (regularBtn) {
    regularBtn.disabled = false;
    regularBtn.title = `Enable ${kind}-specific regularized fitting constraints`;
  }
}

function spectrumPlotLayout() {
  return spectrumPinnedReadoutController.layout("Energy [keV]", "Counts");
}

function clearSpectrumPinnedReadouts() {
  spectrumPinnedReadoutController.clear();
}

function updateSpectrumPinnedAnnotations() {
  spectrumPinnedReadoutController.update();
}

function addSpectrumPinnedReadout(pointInfo) {
  spectrumPinnedReadoutController.add(pointInfo);
}

function removeSpectrumPinnedReadoutByAnnotationEvent(eventData) {
  spectrumPinnedReadoutController.removeByAnnotationEvent(eventData);
}

function bindSpectrumPinnedReadoutEvents() {
  spectrumPinnedReadoutController.bind();
}

function getSpectrumFitLinearEnabled() {
  return spectrumFitToggleController.getLinear();
}

function getSpectrumFitWlsEnabled() {
  return spectrumFitToggleController.getWls();
}

function setSpectrumFitToggleState(kind, enabled, options = {}) {
  spectrumFitToggleController.set(kind, enabled, options);
}

function refreshSpectrumFitToggleButtons() {
  spectrumFitToggleController.refresh();
}

function bindSpectrumFitToggleButtons() {
  spectrumFitToggleController.bind();
}

function initializeSpectrumPanel() {
  refreshSpectrumFitToggleButtons();
  refreshSpectrumFitRegularButton();
  updateSpectrumFitControlsVisibility();
  drawPlaceholderPlot("specPlot", "Load detector data to display the spectrum", "Energy [keV]", "Counts");
  bindSpectrumPinnedReadoutEvents();
  updateSpectrumStatus({updateMessage: true});
}

function formatSpectrumLoadMessage(data) {
  return SpectrumFluxCommon.formatLoadMessage(data, {defaultMessage: "Spectrum loaded."});
}

function formatSpectrumFitMessage(data) {
  const base = SpectrumFluxCommon.formatFitMessage(data, {
    defaultMessage: "Fit completed.",
    meanUnit: "keV",
    rmsUnit: "keV"
  });
  const parts = [base];
  if (data?.fit_range_was_default) parts.push(`Auto ROI: [${fmt(data.fit_e_min, 4)}, ${fmt(data.fit_e_max, 4)}] keV`);
  if (Number.isFinite(Number(data?.fit_curve_e_min)) && Number.isFinite(Number(data?.fit_curve_e_max))) {
    const suffix = data?.fit_curve_range_was_default ? "default fit range" : "user curve range";
    parts.push(`Fit curve range: [${fmt(data.fit_curve_e_min, 4)}, ${fmt(data.fit_curve_e_max, 4)}] keV (${suffix})`);
  }
  if (data?.fit_auto_roi) {
    parts.push(`μ used for ROI: ${fmt(data.fit_auto_roi.peak_center, 4)} keV (${data.fit_auto_roi.peak_mode || "auto"})`);
  }
  if (data?.regularization?.enabled) {
    const r = data.regularization;
    const kind = String(r.constraint_mode || "emg");
    if (kind === "gauss") {
      parts.push([
        "Regular Gauss:",
        `RB=${fmt(r.rb_percent, 5)}%`,
        `center=${fmt(r.rb_center, 4)}%`,
        `range=[${fmt(r.rb_min, 4)}, ${fmt(r.rb_max, 4)}]%`,
        `λRB=${fmt(r.lambda_center, 4)}`,
        `λRB range=${fmt(r.lambda_band, 4)}`,
        `λμ=${fmt(r.lambda_mu, 4)}`
      ].join(" "));
      parts.push(`Regular penalties: center=${fmt(r.penalty_center, 6)}, bandLow=${fmt(r.penalty_band_low, 6)}, bandHigh=${fmt(r.penalty_band_high, 6)}, μ=${fmt(r.penalty_mu, 6)}`);
    } else if (kind === "split") {
      parts.push([
        "Regular SplitG:",
        `RB_L=${fmt(r.rb_l_percent, 5)}%`,
        `RB_L center=${fmt(r.rb_l_center, 4)}%`,
        `RB_L range=[${fmt(r.rb_l_min, 4)}, ${fmt(r.rb_l_max, 4)}]%`,
        `λRB_L=${fmt(r.lambda_rb_l_center, 4)}`,
        `λRB_L range=${fmt(r.lambda_rb_l_band, 4)}`,
        `RB_R=${fmt(r.rb_r_percent, 5)}%`,
        `RB_R center=${fmt(r.rb_r_center, 4)}%`,
        `RB_R range=[${fmt(r.rb_r_min, 4)}, ${fmt(r.rb_r_max, 4)}]%`,
        `λRB_R=${fmt(r.lambda_rb_r_center, 4)}`,
        `λRB_R range=${fmt(r.lambda_rb_r_band, 4)}`,
        `λμ=${fmt(r.lambda_mu, 4)}`
      ].join(" "));
      parts.push(`Regular penalties: RB_Lcenter=${fmt(r.penalty_rb_l_center, 6)}, RB_Llow=${fmt(r.penalty_rb_l_low, 6)}, RB_Lhigh=${fmt(r.penalty_rb_l_high, 6)}, RB_Rcenter=${fmt(r.penalty_rb_r_center, 6)}, RB_Rlow=${fmt(r.penalty_rb_r_low, 6)}, RB_Rhigh=${fmt(r.penalty_rb_r_high, 6)}, μ=${fmt(r.penalty_mu, 6)}`);
    } else {
      const regularParts = [
        `RB=${fmt(r.rb_percent, 5)}%`,
        `center=${fmt(r.rb_center, 4)}%`,
        `λcenter=${fmt(r.lambda_center, 4)}`,
        `λband=${fmt(r.lambda_band, 4)}`,
        `λμ=${fmt(r.lambda_mu, 4)}`
      ];
      if (r.tau_constraint_enabled) {
        regularParts.push(`τ/σ max=${fmt(r.tau_sigma_max, 4)}`);
        regularParts.push(`λτ=${fmt(r.lambda_tau, 4)}`);
        regularParts.push(`τ/σ=${fmt(r.tau_sigma, 4)}`);
      }
      parts.push(`Regular EMG: ${regularParts.join(", ")}`);
      const penaltyParts = [
        `center=${fmt(r.penalty_center, 6)}`,
        `bandLow=${fmt(r.penalty_band_low, 6)}`,
        `bandHigh=${fmt(r.penalty_band_high, 6)}`,
        `mu=${fmt(r.penalty_mu, 6)}`
      ];
      if (r.tau_constraint_enabled) penaltyParts.push(`tau=${fmt(r.penalty_tau, 6)}`);
      parts.push(`Regular penalties: ${penaltyParts.join(", ")}`);
    }
  }
  return parts.filter(Boolean).join("\n");
}

function formatSpectrumFitScanRow(row, index) {
  const status = row?.accepted_ok ? "ACCEPT" : (row?.target_ok ? "TARGET" : "--");
  const usedRange = `used fit range=[${fmt(row?.fit_e_min, 4)}, ${fmt(row?.fit_e_max, 4)}] keV`;
  const candMin = Number(row?.scan_candidate_e_min);
  const candMax = Number(row?.scan_candidate_e_max);
  const usedMin = Number(row?.fit_e_min);
  const usedMax = Number(row?.fit_e_max);
  const showCandidate = Number.isFinite(candMin) && Number.isFinite(candMax) &&
    (Math.abs(candMin - usedMin) > 1e-9 || Math.abs(candMax - usedMax) > 1e-9);
  const parts = [
    `${index + 1}. ${usedRange}`,
    `fit RB=${fmt(row?.fit_rb_primary, 5)}%`,
    `ΔE/E=${fmt(row?.e_incident_rb_primary, 5)}%`,
    `E=${fmt(row?.e_incident_primary, 4)} keV`,
    `μ=${fmt(row?.fit_mean_primary, 4)}`,
    `σ=${fmt(row?.fit_rms_primary, 4)}`,
    `mode=${fmt(row?.fit_mode_position, 4)}`,
    `τ/σ=${fmt(row?.tau_sigma, 4)}`,
    `core nRMSE=${fmt(row?.core_nrmse, 5)}`,
    `nRMSE=${fmt(row?.nrmse, 5)}`,
    `mainPeak=${row?.main_peak_ok ? "OK" : "BAD"}`,
    `cover=${row?.coverage_ok ? "OK" : "BAD"}`,
    `shape=${row?.shape_ok ? "OK" : "BAD"}`,
    `mainDist=${fmt(row?.main_peak_distance_sigma, 3)}σ`,
    `cover%=${fmt(Number(row?.coverage_fraction) * 100.0, 3)}`,
    status
  ];
  if (showCandidate) parts.push(`candidate=[${fmt(candMin, 4)}, ${fmt(candMax, 4)}] keV`);
  return parts.join(" | ");
}

function formatSpectrumBestTargetFitLine(fitData, label = "Current best target fit") {
  if (!fitData) return "";
  return `${label}: used fit range=[${fmt(fitData.fit_e_min, 4)}, ${fmt(fitData.fit_e_max, 4)}] keV; fit RB=${fmt(fitData.fit_rb_primary, 5)}%; ΔE/E=${fmt(fitData.e_incident_rb_primary, 5)}%; mode=${fmt(fitData.fit_mode_position, 4)}; τ/σ=${fmt(fitData.tau_sigma, 4)}; core nRMSE=${fmt(fitData.core_nrmse, 5)}; mainPeak=${fitData.main_peak_ok ? "OK" : "BAD"}; cover=${fitData.coverage_ok ? "OK" : "BAD"}; shape=${fitData.shape_ok ? "OK" : "BAD"}; Accepted=${fitData.accepted_ok ? "YES" : "NO"}`;
}

function spectrumFitScanBestTargetSignature(fitData) {
  if (!fitData) return "";
  return [
    fitData.fit_e_min,
    fitData.fit_e_max,
    fitData.e_incident_rb_primary,
    fitData.nrmse,
    (fitData.fit_curve || []).length
  ].map(value => String(value ?? "")).join("|");
}

function drawSpectrumFitScanBestTarget(fitData) {
  if (!currentSpectrum || !fitData || !(fitData.fit_curve || []).length) return;
  const signature = spectrumFitScanBestTargetSignature(fitData);
  if (signature && signature === spectrumFitScanBestTargetKey) return;
  spectrumFitScanBestTargetKey = signature;
  const xAxis = (fitData.e_axis || currentSpectrum.e_axis || []);
  drawSpectrum([{
    x: xAxis,
    y: fitData.fit_curve,
    type: "scatter",
    mode: "lines",
    name: "Best target fit (scanning)"
  }]);
}

function clearSpectrumFitScanBestTargetPlot() {
  spectrumFitScanBestTargetKey = "";
  if (currentSpectrum) drawSpectrum();
}

function formatSpectrumFitScanMessage(data) {
  if (!data) return "";
  const parts = [data.message || "Fit range scan completed."];
  parts.push(`Threshold ΔE/E: ${fmt(data.target_rb, 4)}%`);
  if (data.scan_completed !== undefined) parts.push(`Scanned: ${data.scan_completed || 0}/${data.scan_total || 0}`);
  parts.push(`Fit succeeded: ${data.scan_success || 0}/${data.scan_total || 0}; Fit failed: ${data.scan_failed || 0}`);
  if (data.scan_threads !== undefined) {
    parts.push(`Threads: ${data.scan_threads || 1}`);
  }
  if (data.scan_target_met !== undefined) {
    parts.push(`Threshold-met: ${data.scan_target_met || 0}/${data.scan_total || 0}`);
  }
  if (data.scan_accepted !== undefined) {
    parts.push(`Accepted: ${data.scan_accepted || 0}/${data.scan_total || 0} (threshold + main peak + coverage + shape)`);
  }
  if (Number.isFinite(Number(data.raw_main_peak_center))) {
    parts.push(`Raw main peak: center=${fmt(data.raw_main_peak_center, 4)} keV, sigma=${fmt(data.raw_main_peak_sigma, 4)} keV, body=[${fmt(data.raw_main_peak_body_low, 4)}, ${fmt(data.raw_main_peak_body_high, 4)}] keV`);
  }
  if (data.target_met_csv_path) {
    parts.push(`Threshold-met CSV: ${data.target_met_csv_path}`);
  }
  if (data.target_met_csv_error) {
    parts.push(`Threshold-met CSV export failed: ${data.target_met_csv_error}`);
  }
  if (data.scan_best_target_fit) {
    parts.push(formatSpectrumBestTargetFitLine(data.scan_best_target_fit, "Best target fit"));
  }
  if (data.best && !data.best_applied) {
    const bestLabel = data.best_applied ? "Best applied" : "Best trial not applied";
    parts.push(`${bestLabel}: used fit range=[${fmt(data.best.fit_e_min, 4)}, ${fmt(data.best.fit_e_max, 4)}] keV; fit RB=${fmt(data.best.fit_rb_primary, 5)}%; ΔE/E=${fmt(data.best.e_incident_rb_primary, 5)}%; mode=${fmt(data.best.fit_mode_position, 4)}; τ/σ=${fmt(data.best.tau_sigma, 4)}; core nRMSE=${fmt(data.best.core_nrmse, 5)}; mainPeak=${data.best.main_peak_ok ? "OK" : "BAD"}; cover=${data.best.coverage_ok ? "OK" : "BAD"}; shape=${data.best.shape_ok ? "OK" : "BAD"}; Accepted=${data.best.accepted_ok ? "YES" : "NO"}`);
  }
  const rows = data.scan_results || [];
  if (rows.length) {
    parts.push("Top scan results:");
    rows.slice(0, 20).forEach((row, index) => parts.push(formatSpectrumFitScanRow(row, index)));
    if (data.scan_truncated) parts.push("... more successful ranges omitted.");
  }
  return parts.join("\n");
}


function makeSpectrumFitScanProgressBar(completed, total) {
  const safeTotal = Math.max(Number(total) || 0, 0);
  const safeCompleted = Math.max(Number(completed) || 0, 0);
  const width = 24;
  if (safeTotal <= 0) return "[------------------------]";
  const filled = Math.max(0, Math.min(width, Math.round(width * safeCompleted / safeTotal)));
  return `[${"#".repeat(filled)}${"-".repeat(width - filled)}]`;
}

function formatSpectrumFitScanProgress(data) {
  const completed = Number(data?.scan_completed || 0);
  const total = Number(data?.scan_total || 0);
  const success = Number(data?.scan_success || 0);
  const failed = Number(data?.scan_failed || 0);
  const targetMet = Number(data?.scan_target_met || 0);
  const accepted = Number(data?.scan_accepted || 0);
  const threads = Number(data?.scan_threads || 1);
  const percent = total > 0 ? 100 * completed / total : 0;
  const lines = [data?.message || "Fit range scan running..."];
  lines.push(`scan: ${completed}/${total} (${fmt(percent, 2)}%) ${makeSpectrumFitScanProgressBar(completed, total)}`);
  if (Number.isFinite(Number(data?.raw_main_peak_center))) {
    lines.push(`Raw main peak: center=${fmt(data.raw_main_peak_center, 4)} keV, sigma=${fmt(data.raw_main_peak_sigma, 4)} keV, body=[${fmt(data.raw_main_peak_body_low, 4)}, ${fmt(data.raw_main_peak_body_high, 4)}] keV`);
  }
  lines.push(`Fit succeeded: ${success}; Fit failed: ${failed}; Threshold-met: ${targetMet}; Accepted: ${accepted}; Threads: ${threads}`);
  if (data?.scan_best_target_fit) lines.push(formatSpectrumBestTargetFitLine(data.scan_best_target_fit));
  if (data?.cancel_requested) lines.push("Stop requested. Completed results will be summarized.");
  return lines.join("\n");
}

function setSpectrumFitScanButtonRunning(running) {
  spectrumFitScanRunning = Boolean(running);
  const scanParams = byId("fitScanParams");
  if (scanParams) scanParams.open = spectrumFitScanRunning;
  const btn = byId("fitScanBtn");
  if (!btn) return;
  btn.textContent = spectrumFitScanRunning ? "Scan On" : "Scan Off";
  btn.classList.toggle("primary", spectrumFitScanRunning);
  btn.setAttribute("aria-pressed", spectrumFitScanRunning ? "true" : "false");
}

function clearSpectrumFitScanPollTimer() {
  if (spectrumFitScanPollTimer) {
    clearTimeout(spectrumFitScanPollTimer);
    spectrumFitScanPollTimer = null;
  }
}

function formatSpectrumCalculationMessage(data) {
  if (!data) return "";
  const parts = [data.message || "Calculation updated."];
  if ((data.e_incident || []).length) parts.push(`E [keV]: ${(data.e_incident || []).map(v => fmt(v, 6)).join(", ")}`);
  if ((data.e_incident_rb || []).length) parts.push(`ΔE/E [%]: ${(data.e_incident_rb || []).map(v => fmt(v, 6)).join(", ")}`);
  return parts.join("\n");
}

async function applySpectrumCalibration(options = {}) {
  const force = options.force ?? true;
  const showMessage = options.showMessage ?? false;
  const c0El = byId("cal_c0");
  const c1El = byId("cal_c1");
  if (!c0El || !c1El) return;

  if (!force && (c0El.value.trim() !== "" || c1El.value.trim() !== "")) return;

  const chText = text("ch_source").trim();
  if (!chText) return;

  try {
    const data = await getJSON(`/api/spectrum/calibration?ch=${encodeURIComponent(chText)}`);
    if (!data.ok) {
      if (showMessage) appendSpectrumMessage(data.message || "Calibration lookup failed.");
      return;
    }
    c0El.value = data.cal_c0;
    c1El.value = data.cal_c1;
    saveInputState();
    if (showMessage) {
      setSpectrumMessage(`Loaded calibration for CH${data.ch_source}:\nCAL_C0 = ${data.cal_c0}\nCAL_C1 = ${data.cal_c1}`);
    }
  } catch (err) {
    if (showMessage) setSpectrumMessage(`Calibration lookup failed: ${err?.message || err}`);
  }
}

function collectSpectrumLoadParams(options = {}) {
  const resetTimeWindow = options.resetTimeWindow ?? false;
  const payload = {
    sig_path: text("sig_path"),
    ch_source: num("ch_source"),
    file_type: num("file_type"),
    cut_e_min: num("cut_e_min"),
    cut_e_max: num("cut_e_max"),
    bin_width: num("bin_width"),
    time_min_str: resetTimeWindow ? "" : normalizeSpectrumTimeText(text("time_min_str")),
    time_max_str: resetTimeWindow ? "" : normalizeSpectrumTimeText(text("time_max_str")),
    reset_time_window: resetTimeWindow,
    exclude_path: text("exclude_path"),
    autoscale: Boolean(options.autoscale),
    force_reload: Boolean(options.forceReload)
  };
  const c0 = text("cal_c0").trim();
  const c1 = text("cal_c1").trim();
  if (c0 !== "") payload.cal_c0 = Number(c0);
  if (c1 !== "") payload.cal_c1 = Number(c1);
  return payload;
}

function collectFitParams() {
  const mode = getSpectrumFitMode();
  const kind = spectrumRegularModeKind(mode);
  const payload = {
    ch_source: num("ch_source"),
    fit_e_min: num("fit_e_min"),
    fit_e_max: num("fit_e_max"),
    fit_plot_e_min: num("fit_plot_e_min"),
    fit_plot_e_max: num("fit_plot_e_max"),
    fit_mode: mode,
    fit_linear: getSpectrumFitLinearEnabled(),
    fit_wls: getSpectrumFitWlsEnabled(),
    fit_regular: getSpectrumFitRegularEnabled(),
    theta_deg: text("theta_deg"),
    fit_peak_center: num("fit_peak_center"),
    fit_regular_lambda_mu: num("fit_regular_lambda_mu"),
    fit_regular_mu_width: num("fit_regular_mu_width")
  };
  if (kind === "gauss") {
    Object.assign(payload, {
      fit_regular_rb_center: num("fit_regular_rb_center"),
      fit_regular_rb_min: num("fit_regular_rb_min"),
      fit_regular_rb_max: num("fit_regular_rb_max"),
      fit_regular_lambda_center: num("fit_regular_lambda_center"),
      fit_regular_lambda_band: num("fit_regular_lambda_band")
    });
  } else if (kind === "split") {
    Object.assign(payload, {
      fit_regular_rb_l_center: num("fit_regular_rb_l_center"),
      fit_regular_rb_l_min: num("fit_regular_rb_l_min"),
      fit_regular_rb_l_max: num("fit_regular_rb_l_max"),
      fit_regular_lambda_rb_l_center: num("fit_regular_lambda_rb_l_center"),
      fit_regular_lambda_rb_l_band: num("fit_regular_lambda_rb_l_band"),
      fit_regular_rb_r_center: num("fit_regular_rb_r_center"),
      fit_regular_rb_r_min: num("fit_regular_rb_r_min"),
      fit_regular_rb_r_max: num("fit_regular_rb_r_max"),
      fit_regular_lambda_rb_r_center: num("fit_regular_lambda_rb_r_center"),
      fit_regular_lambda_rb_r_band: num("fit_regular_lambda_rb_r_band")
    });
  } else {
    Object.assign(payload, {
      fit_regular_rb_center: num("fit_regular_rb_center"),
      fit_regular_rb_min: num("fit_regular_rb_min"),
      fit_regular_rb_max: num("fit_regular_rb_max"),
      fit_regular_lambda_center: num("fit_regular_lambda_center"),
      fit_regular_lambda_band: num("fit_regular_lambda_band"),
      fit_regular_lambda_tau: num("fit_regular_lambda_tau"),
      fit_regular_tau_sigma_max: num("fit_regular_tau_sigma_max")
    });
  }
  return payload;
}

function collectFitScanParams() {
  return {
    ...collectFitParams(),
    theta_deg: text("theta_deg"),
    fit_scan_span: num("fit_scan_span"),
    fit_scan_step: num("fit_scan_step"),
    fit_scan_max_fits: num("fit_scan_max_fits"),
    fit_scan_threads: num("fit_scan_threads"),
    fit_scan_target_rb: num("fit_scan_target_rb")
  };
}

function collectSpectrumCalculationParams() {
  return {
    ch_source: num("ch_source"),
    theta_deg: text("theta_deg"),
    fit_mean: currentSpectrumFit?.fit_mean || [],
    fit_rms: currentSpectrumFit?.fit_rms || []
  };
}

function isDefaultSpectrumFitRange() {
  return SpectrumFluxCommon.isDefaultRange("fit_e_min", "fit_e_max");
}

function setSpectrumFitRangeInputs(data) {
  SpectrumFluxCommon.updateRangeFromResponse(data, {
    minId: "fit_e_min",
    maxId: "fit_e_max",
    checkDefault: false
  });
}

function updateSpectrumFitRangeFromResponse(data) {
  SpectrumFluxCommon.updateRangeFromResponse(data, {
    minId: "fit_e_min",
    maxId: "fit_e_max",
    checkDefault: true
  });
}

function resetSpectrumFitState() {
  currentSpectrumFit = null;
  restoreSpectrumResults(null);
  if (currentSpectrum) drawSpectrum();
  DashboardCache.set("spectrum.fit", null);
  saveInputState();
}

function getSpectrumFitCurveRange() {
  const pmin = Number(num("fit_plot_e_min"));
  const pmax = Number(num("fit_plot_e_max"));
  if (Number.isFinite(pmin) && Number.isFinite(pmax) && pmax > pmin) return [pmin, pmax];
  return null;
}

function drawSpectrum(extraTraces = []) {
  if (!currentSpectrum) return;
  const baseTrace = {
    x: currentSpectrum.e_axis,
    y: currentSpectrum.spectrum,
    type: "scatter",
    mode: "lines",
    name: "Spectrum"
  };
  const traces = [baseTrace, ...extraTraces];
  const layout = spectrumPlotLayout();
  Plotly.react("specPlot", traces, layout, {responsive: true});
  markPlotReady("specPlot");
  bindSpectrumPinnedReadoutEvents();
}


async function browseSpectrumLocalPath(kind) {
  try {
    const isDirectory = kind === "directory";
    const scope = isDirectory ? "spectrum.directory" : "spectrum.file";
    const fallbackDirectory = firstNonEmpty(text("sig_path"), getBrowseHistoryPath("spectrum.directory"));
    const currentPath = isDirectory
      ? firstNonEmpty(text("sig_path"), getBrowseHistoryPath(scope))
      : firstNonEmpty(text("exclude_path"), getBrowseHistoryPath(scope), fallbackDirectory);
    const data = await postJSON("/api/browse/path", {kind, scope, current_path: currentPath});
    if (!data.ok) {
      setSpectrumMessage(data.message || "Browse canceled or unavailable.");
      return;
    }
    setBrowseHistoryPath(scope, data.path);
    if (isDirectory) {
      const el = byId("sig_path");
      if (el) {
        el.value = data.path || "";
        syncInputTitle(el);
      }
      await loadSpectrum({auto: false, showAlert: false, loadingMessage: "Loading spectrum...", resetTimeWindow: true});
    } else {
      const el = byId("exclude_path");
      if (el) {
        el.value = data.path || "";
        syncInputTitle(el);
      }
      scheduleSpectrumAutoLoad({resetTimeWindow: false});
    }
    saveInputState();
  } catch (err) {
    setSpectrumMessage(`Browse failed: ${err?.message || err}`);
  }
}

const scheduleSpectrumAutoLoad = debounce((options = {}) => {
  loadSpectrum({
    auto: true,
    showAlert: false,
    loadingMessage: options.autoscale ? "Autoscaling spectrum..." : "Updating spectrum...",
    resetTimeWindow: options.resetTimeWindow ?? false,
    autoscale: options.autoscale ?? false,
    forceReload: options.forceReload ?? false
  });
}, 500);

async function loadSpectrum(options = {}) {
  const auto = options.auto ?? false;
  const autoscale = options.autoscale ?? false;
  const forceReload = options.forceReload ?? false;
  const showAlert = options.showAlert ?? true;
  const loadingMessage = options.loadingMessage ?? (autoscale ? "Autoscaling spectrum..." : "Loading spectrum...");
  const dataSourceKey = spectrumDataSourceKey();
  const resetTimeWindow = options.resetTimeWindow ?? (spectrumLastDataSourceKey === "" || spectrumLastDataSourceKey !== dataSourceKey);
  const payload = collectSpectrumLoadParams({resetTimeWindow, autoscale, forceReload});

  if (!String(payload.sig_path || "").trim()) {
    if (!auto) {
      setSpectrumState("ERROR");
      setSpectrumMessage("File Path is empty.");
      if (showAlert) alert("File Path is empty.");
    }
    return;
  }

  if (spectrumLoadInFlight) {
    pendingSpectrumAutoLoad = true;
    pendingSpectrumResetTimeWindow = pendingSpectrumResetTimeWindow || resetTimeWindow;
    pendingSpectrumAutoscale = pendingSpectrumAutoscale || autoscale;
    pendingSpectrumForceReload = pendingSpectrumForceReload || forceReload;
    return;
  }

  const requestId = ++spectrumLoadRequestId;
  spectrumLoadInFlight = true;
  spectrumPanelState.begin(loadingMessage);

  try {
    const data = await postJSON("/api/spectrum/load", payload);
    if (requestId !== spectrumLoadRequestId) return;

    if (!spectrumPanelState.applyResponseState(data, "Spectrum load failed.", {showAlert})) return;
    setSpectrumTimeMetadata(data, {forceTimeWindow: true});
    updateAxisInputsFromResponse(data, {min: "cut_e_min", max: "cut_e_max", bin: "bin_width"});
    spectrumLastDataSourceKey = dataSourceKey;
    currentSpectrum = {e_axis: data.e_axis, spectrum: data.spectrum};
    currentSpectrumFit = null;
    clearSpectrumPinnedReadouts();
    await DashboardCache.set("spectrum.current", currentSpectrum);
    await DashboardCache.set("spectrum.fit", null);
    setSpectrumMessage(formatSpectrumLoadMessage(data));
    restoreSpectrumResults(null);
    drawSpectrum();
  } catch (err) {
    if (requestId !== spectrumLoadRequestId) return;
    spectrumPanelState.fail("Spectrum load failed", err, {showAlert});
  } finally {
    if (requestId === spectrumLoadRequestId) spectrumLoadInFlight = false;
    if (pendingSpectrumAutoLoad) {
      const resetPending = pendingSpectrumResetTimeWindow;
      const autoscalePending = pendingSpectrumAutoscale;
      const forceReloadPending = pendingSpectrumForceReload;
      pendingSpectrumAutoLoad = false;
      pendingSpectrumResetTimeWindow = false;
      pendingSpectrumAutoscale = false;
      pendingSpectrumForceReload = false;
      scheduleSpectrumAutoLoad({resetTimeWindow: resetPending, autoscale: autoscalePending, forceReload: forceReloadPending});
    }
  }
}
function clearSpectrumCalculationResults() {
  setText("eIncident", "—");
  setText("eIncidentRb", "—");
}

function restoreSpectrumResults(data) {
  if (!data) {
    setText("fitMean", "—");
    setText("fitRms", "—");
    setText("fitRb", "—");
    clearSpectrumCalculationResults();
    return;
  }
  setText("fitMean", (data.fit_mean || []).map(v => fmt(v, 5)).join(", "));
  setText("fitRms", (data.fit_rms || []).map(v => fmt(v, 5)).join(", "));
  setText("fitRb", (data.fit_rb || []).map(v => fmt(v, 5)).join(", "));
  updateSpectrumCalculation({showMessage: false, showAlert: false});
}

async function updateSpectrumCalculation(options = {}) {
  const showMessage = options.showMessage ?? false;
  const showAlert = options.showAlert ?? false;
  if (!currentSpectrumFit || !(currentSpectrumFit.fit_mean || []).length) {
    clearSpectrumCalculationResults();
    return;
  }

  saveInputState();
  try {
    const data = await postJSON("/api/spectrum/calculate", collectSpectrumCalculationParams());
    if (!data.ok) {
      clearSpectrumCalculationResults();
      if (showMessage) setSpectrumMessage(data.message || "Calculation failed.");
      if (showAlert) alert(data.message || "Calculation failed.");
      return;
    }
    setText("eIncident", (data.e_incident || []).map(v => fmt(v, 5)).join(", "));
    setText("eIncidentRb", (data.e_incident_rb || []).map(v => fmt(v, 5)).join(", "));
    if (showMessage) setSpectrumMessage(formatSpectrumCalculationMessage(data));
  } catch (err) {
    clearSpectrumCalculationResults();
    const msg = `Calculation failed: ${err?.message || err}`;
    if (showMessage) setSpectrumMessage(msg);
    if (showAlert) alert(msg);
  }
}

async function fitSpectrum() {
  spectrumPanelState.begin("Fitting...");

  try {
    const data = await postJSON("/api/spectrum/fit", collectFitParams());
    if (!spectrumPanelState.applyResponseState(data, "Fit failed.")) return;
    currentSpectrumFit = data;
    updateSpectrumFitRangeFromResponse(data);
    restoreSpectrumResults(data);
    await DashboardCache.set("spectrum.fit", data);
    setSpectrumMessage(formatSpectrumFitMessage(data));
    await updateSpectrumCalculation({showMessage: false, showAlert: false});
    drawSpectrum([{x: data.e_axis, y: data.fit_curve, type: "scatter", mode: "lines", name: "Fit"}]);
  } catch (err) {
    spectrumPanelState.fail("Fit failed", err);
  }
}

async function finalizeSpectrumFitScanResult(data) {
  const result = data?.result || data;
  if (!result) return;
  setSpectrumState(result.state || (result.ok ? "DONE" : "ERROR"));
  if (!result.ok) {
    setSpectrumMessage(result.message || "Fit range scan failed.");
    alert(result.message || "Fit range scan failed.");
    return;
  }

  const fitData = result.best_fit;
  if (fitData) {
    currentSpectrumFit = fitData;
    setSpectrumFitRangeInputs(fitData);
    restoreSpectrumResults(fitData);
    await DashboardCache.set("spectrum.fit", fitData);
    await updateSpectrumCalculation({showMessage: false, showAlert: false});
    drawSpectrum([{x: fitData.e_axis, y: fitData.fit_curve, type: "scatter", mode: "lines", name: "Fit"}]);
  }
  setSpectrumMessage(formatSpectrumFitScanMessage(result));
}

async function pollSpectrumFitScanStatus() {
  clearSpectrumFitScanPollTimer();
  try {
    const data = await getJSON("/api/spectrum/fit-scan/status");
    if (data?.active) {
      setSpectrumState(data.state || "RUNNING");
      setSpectrumFitScanButtonRunning(true);
      setSpectrumMessage(formatSpectrumFitScanProgress(data));
      drawSpectrumFitScanBestTarget(data.scan_best_target_fit);
      spectrumFitScanPollTimer = setTimeout(pollSpectrumFitScanStatus, 500);
      return;
    }

    setSpectrumFitScanButtonRunning(false);
    if (data?.done && data?.result) {
      await finalizeSpectrumFitScanResult(data.result);
    } else if (data?.message) {
      setSpectrumMessage(data.message);
    }
  } catch (err) {
    setSpectrumFitScanButtonRunning(false);
    setSpectrumState("ERROR");
    const msg = `Fit range scan status failed: ${err?.message || err}`;
    setSpectrumMessage(msg);
    alert(msg);
  }
}

async function startSpectrumFitScan() {
  saveInputState();
  setSpectrumState("RUNNING");
  setSpectrumFitScanButtonRunning(true);
  clearSpectrumFitScanBestTargetPlot();
  setSpectrumMessage("Fit range scan starting...");

  try {
    const data = await postJSON("/api/spectrum/fit-scan/start", collectFitScanParams());
    if (!data.ok) {
      setSpectrumFitScanButtonRunning(false);
      setSpectrumState(data.state || "ERROR");
      setSpectrumMessage(data.message || "Fit range scan failed to start.");
      alert(data.message || "Fit range scan failed to start.");
      return;
    }
    setSpectrumMessage(formatSpectrumFitScanProgress(data));
    drawSpectrumFitScanBestTarget(data.scan_best_target_fit);
    pollSpectrumFitScanStatus();
  } catch (err) {
    setSpectrumFitScanButtonRunning(false);
    setSpectrumState("ERROR");
    const msg = `Fit range scan failed to start: ${err?.message || err}`;
    setSpectrumMessage(msg);
    alert(msg);
  }
}

async function stopSpectrumFitScan() {
  setSpectrumMessage("Stopping fit range scan...");
  try {
    const data = await postJSON("/api/spectrum/fit-scan/cancel", {});
    if (data?.active) {
      setSpectrumMessage(formatSpectrumFitScanProgress(data));
      drawSpectrumFitScanBestTarget(data.scan_best_target_fit);
      pollSpectrumFitScanStatus();
    } else if (data?.done && data?.result) {
      setSpectrumFitScanButtonRunning(false);
      await finalizeSpectrumFitScanResult(data.result);
    } else {
      setSpectrumFitScanButtonRunning(false);
      setSpectrumMessage(data?.message || "No fit range scan is running.");
    }
  } catch (err) {
    setSpectrumFitScanButtonRunning(false);
    setSpectrumState("ERROR");
    const msg = `Fit range scan stop failed: ${err?.message || err}`;
    setSpectrumMessage(msg);
    alert(msg);
  }
}

async function scanSpectrumFitRange() {
  if (spectrumFitScanRunning) {
    await stopSpectrumFitScan();
  } else {
    await startSpectrumFitScan();
  }
}
let spectrumPanelEventsBound = false;
function bindSpectrumPanelEvents() {
  if (spectrumPanelEventsBound) return;
  spectrumPanelEventsBound = true;
  byId("spectrumParamPageSelect")?.addEventListener("change", event => {
    saveInputState();
    activateSpectrumParamPage(event.target.value);
  });
  byId("fit_mode")?.addEventListener("change", () => {
    resetSpectrumFitState();
    updateSpectrumFitControlsVisibility();
  });
  byId("fitRegularToggleBtn")?.addEventListener("click", () => setSpectrumFitRegularEnabled(!getSpectrumFitRegularEnabled()));
  if (typeof bindSpectrumFitToggleButtons === "function") bindSpectrumFitToggleButtons();
  byId("ch_source")?.addEventListener("input", async () => {
    await applySpectrumCalibration({force: true, showMessage: false});
    scheduleSpectrumAutoLoad({resetTimeWindow: true});
  });
  byId("ch_source")?.addEventListener("change", async () => {
    await applySpectrumCalibration({force: true, showMessage: false});
    scheduleSpectrumAutoLoad({resetTimeWindow: true});
  });
  ["sig_path", "file_type"].forEach(id => {
    const el = byId(id);
    if (!el) return;
    const eventName = el.tagName === "SELECT" ? "change" : "input";
    el.addEventListener(eventName, () => scheduleSpectrumAutoLoad({resetTimeWindow: true}));
    if (eventName !== "change") el.addEventListener("change", () => scheduleSpectrumAutoLoad({resetTimeWindow: true}));
  });
  ["cal_c0", "cal_c1", "cut_e_min", "cut_e_max", "bin_width", "time_min_str", "time_max_str", "exclude_path"].forEach(id => {
    const el = byId(id);
    if (!el) return;
    const eventName = el.tagName === "SELECT" ? "change" : "input";
    const handleSpectrumInputChange = () => {
      if (id === "time_min_str" || id === "time_max_str") {
        const normalized = normalizeSpectrumTimeText(el.value);
        if (normalized && normalized !== el.value) el.value = normalized;
      }
      scheduleSpectrumAutoLoad({resetTimeWindow: false});
    };
    el.addEventListener(eventName, handleSpectrumInputChange);
    if (eventName !== "change") el.addEventListener("change", handleSpectrumInputChange);
  });
  byId("browseSpecDirBtn")?.addEventListener("click", () => browseSpectrumLocalPath("directory"));
  byId("browseExcludeFileBtn")?.addEventListener("click", () => browseSpectrumLocalPath("file"));
  byId("timeStepMinusBtn")?.addEventListener("click", () => applySpectrumTimeStep(-1));
  byId("timeStepPlusBtn")?.addEventListener("click", () => applySpectrumTimeStep(1));
  byId("loadSpecBtn")?.addEventListener("click", () => loadSpectrum({resetTimeWindow: true, forceReload: true}));
  byId("autoSpecBtn")?.addEventListener("click", () => loadSpectrum({resetTimeWindow: true, autoscale: true, forceReload: true}));
  byId("fitBtn")?.addEventListener("click", fitSpectrum);
  byId("fitScanBtn")?.addEventListener("click", scanSpectrumFitRange);
  ["fit_plot_e_min", "fit_plot_e_max"].forEach(id => {
    byId(id)?.addEventListener("input", debounce(() => {
      // These inputs control the x range used to generate the fitted curve on
      // the next Fit/Scan draw. They no longer change the spectrum display
      // range, so do not redraw/filter the raw spectrum here.
      saveInputState();
    }, 200));
  });
  ["fit_peak_center", "fit_regular_rb_center", "fit_regular_rb_min", "fit_regular_rb_max", "fit_regular_lambda_center", "fit_regular_lambda_band", "fit_regular_lambda_tau", "fit_regular_lambda_mu", "fit_regular_tau_sigma_max", "fit_regular_mu_width"].forEach(id => {
    const el = byId(id);
    if (!el) return;
    const eventName = el.tagName === "SELECT" ? "change" : "input";
    el.addEventListener(eventName, saveInputState);
  });
  const updateSpectrumCalculationDebounced = debounce(() => updateSpectrumCalculation({showMessage: false, showAlert: false}), 300);
  byId("theta_deg")?.addEventListener("input", updateSpectrumCalculationDebounced);
  byId("theta_deg")?.addEventListener("change", updateSpectrumCalculationDebounced);
}
