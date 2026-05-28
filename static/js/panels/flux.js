function fluxDataSourceKey() {
  return JSON.stringify([text("flux_file_path").trim(), text("flux_channel").trim(), text("flux_file_type").trim()]);
}

function setFluxTimeMetadata(data, options = {}) {
  if (!data) return;
  const forceTimeWindow = options.forceTimeWindow ?? false;

  let startLocal = "";
  if ("time_start" in data) {
    const el = byId("flux_time_start_str");
    startLocal = normalizeSpectrumTimeText(data.time_start);
    if (el) el.value = startLocal;
  } else {
    startLocal = normalizeSpectrumTimeText(byId("flux_time_start_str")?.value || "");
  }

  if ("time_real" in data) {
    const el = byId("flux_time_real_str");
    if (el) el.value = normalizeSpectrumDurationText(data.time_real) || "";
  }

  const realSeconds = durationToSeconds(data.time_real || text("flux_time_real_str"));
  const defaultMin = normalizeSpectrumTimeText(data.time_min) || startLocal;
  const defaultMax = normalizeSpectrumTimeText(data.time_max) || addSecondsToSpectrumTimeText(startLocal, realSeconds ?? 0);

  const minEl = byId("flux_time_min_str");
  if (minEl && (forceTimeWindow || !minEl.value) && defaultMin) minEl.value = defaultMin;

  const maxEl = byId("flux_time_max_str");
  if (maxEl && (forceTimeWindow || !maxEl.value) && defaultMax) maxEl.value = defaultMax;

  saveInputState();
}

function applyFluxTimeStep(direction) {
  const stepSeconds = parseTimeStepSeconds(text("flux_time_step_str"));
  if (!stepSeconds) {
    setFluxMessage("Time Step is empty or invalid. Use HH:MM:SS.");
    return;
  }

  const stepEl = byId("flux_time_step_str");
  if (stepEl) stepEl.value = formatDurationSeconds(stepSeconds);

  const delta = stepSeconds * direction;
  const target = text("flux_step_target") || "0";
  const minEl = byId("flux_time_min_str");
  const maxEl = byId("flux_time_max_str");

  if ((target === "0" || target === "2") && minEl) {
    const next = shiftSpectrumTimeText(minEl.value, delta);
    if (next) minEl.value = next;
  }
  if ((target === "1" || target === "2") && maxEl) {
    const next = shiftSpectrumTimeText(maxEl.value, delta);
    if (next) maxEl.value = next;
  }

  saveInputState();
  scheduleFluxAutoLoad();
}

async function browseFluxLocalPath(kind) {
  try {
    const isDirectory = kind === "directory";
    const scope = isDirectory ? "flux.directory" : "flux.file";
    const fallbackDirectory = firstNonEmpty(text("flux_file_path"), getBrowseHistoryPath("flux.directory"));
    const currentPath = isDirectory
      ? firstNonEmpty(text("flux_file_path"), getBrowseHistoryPath(scope))
      : firstNonEmpty(text("flux_exclude_path"), getBrowseHistoryPath(scope), fallbackDirectory);
    const data = await postJSON("/api/browse/path", {kind, scope, current_path: currentPath});
    if (!data.ok) {
      setFluxMessage(data.message || "Browse canceled or unavailable.");
      return;
    }
    setBrowseHistoryPath(scope, data.path);
    if (isDirectory) {
      const el = byId("flux_file_path");
      if (el) {
        el.value = data.path || "";
        syncInputTitle(el);
      }
      await loadFlux({auto: false, showAlert: false, loadingMessage: "Loading flux...", resetTimeWindow: true});
    } else {
      const el = byId("flux_exclude_path");
      if (el) {
        el.value = data.path || "";
        syncInputTitle(el);
      }
      scheduleFluxAutoLoad();
    }
    saveInputState();
  } catch (err) {
    setFluxMessage(`Browse failed: ${err?.message || err}`);
  }
}

async function updateFluxStatus(options = {}) {
  try {
    const data = await getJSON("/api/flux/status");
    setFluxState(data.state || "IDLE");
    setFluxTimeMetadata(data);
    if (options.updateMessage && data.message) setFluxMessage(data.message);
    return data;
  } catch (err) {
    setFluxState("ERROR");
    if (options.updateMessage) setFluxMessage(`Flux status failed: ${err?.message || err}`);
    return null;
  }
}


function formatFluxReadoutX(value, mode = getFluxPlotMode()) {
  if (mode === "flux_time") return SpectrumFluxCommon.formatTimeLikeX(value);
  return fmt(value, 6);
}

function formatFluxReadoutLabel(point, mode = getFluxPlotMode()) {
  return `(${formatFluxReadoutX(point.x, mode)}, ${fmt(point.y, 6)})`;
}

const fluxPinnedReadoutController = SpectrumFluxCommon.createPinnedReadoutController({
  plotId: "fluxPlot",
  idPrefix: "flux-pin",
  warnLabel: "Flux",
  getMode: getFluxPlotMode,
  initialModes: ["counts_flux", "flux_time"],
  normalizeX: value => value,
  normalizeY: value => Number(value),
  validate: (x, y) => x !== undefined && x !== null && Number.isFinite(y),
  formatLabel: formatFluxReadoutLabel,
  xKey: SpectrumFluxCommon.dateAwareXKey,
  yKey: SpectrumFluxCommon.numericKey,
  boundFlag: "__fluxPinnedReadoutEventsBound"
});

const fluxFitToggleController = SpectrumFluxCommon.createFitToggleController({
  linearHiddenId: "flux_fit_linear",
  wlsHiddenId: "flux_fit_wls",
  linearButtonId: "fluxFitLinearToggleBtn",
  wlsButtonId: "fluxFitWlsToggleBtn",
  defaultLinear: true,
  defaultWls: false,
  boundFlag: "__fluxFitToggleBound"
});

const fluxPanelState = SpectrumFluxCommon.createPanelStateController({
  setState: setFluxState,
  setMessage: setFluxMessage
});

function normalizeFluxBool(value, defaultValue = false) {
  const textValue = String(value ?? "").trim().toLowerCase();
  if (["1", "true", "yes", "on"].includes(textValue)) return true;
  if (["0", "false", "no", "off"].includes(textValue)) return false;
  return Boolean(defaultValue);
}

function getFluxFitRegularEnabled() {
  return normalizeFluxBool(text("flux_fit_regular"), false);
}

function getFluxFitMode() {
  const mode = Number(num("flux_fit_mode"));
  if ([0, 2, 3].includes(mode)) return mode;
  const el = byId("flux_fit_mode");
  if (el) el.value = "0";
  return 0;
}

function fluxRegularModeKind(mode = getFluxFitMode()) {
  if (Number(mode) === 2) return "split";
  if (Number(mode) === 3) return "emg";
  return "gauss";
}

function updateFluxFitControlsVisibility() {
  const regularOn = getFluxFitRegularEnabled();
  const kind = fluxRegularModeKind();
  byId("fluxFitRegularParams")?.classList.toggle("is-hidden", !regularOn);
  document.querySelectorAll("#fluxFitRegularParams .regular-rb-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || !(kind === "gauss" || kind === "emg"));
  });
  document.querySelectorAll("#fluxFitRegularParams .regular-gauss-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || kind !== "gauss");
  });
  document.querySelectorAll("#fluxFitRegularParams .regular-split-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || kind !== "split");
  });
  document.querySelectorAll("#fluxFitRegularParams .regular-emg-field").forEach(el => {
    el.classList.toggle("is-hidden", !regularOn || kind !== "emg");
  });
  const button = byId("fluxFitRegularToggleBtn");
  if (button) {
    button.disabled = false;
    button.title = `Enable ${kind}-specific regularized fitting constraints`;
  }
}

function setFluxFitRegularEnabled(enabled, options = {}) {
  const hidden = byId("flux_fit_regular");
  const button = byId("fluxFitRegularToggleBtn");
  const isEnabled = Boolean(enabled);
  if (hidden) hidden.value = isEnabled ? "1" : "0";
  if (button) {
    button.textContent = `Regular ${isEnabled ? "On" : "Off"}`;
    button.classList.toggle("primary", isEnabled);
    button.setAttribute("aria-pressed", isEnabled ? "true" : "false");
    button.dataset.fitRegular = isEnabled ? "true" : "false";
  }
  updateFluxFitControlsVisibility();
  if (options.save !== false) saveInputState();
}

function refreshFluxFitRegularButton() {
  setFluxFitRegularEnabled(getFluxFitRegularEnabled(), {save: false});
}

function getFluxPinnedReadouts(mode = getFluxPlotMode()) {
  return fluxPinnedReadoutController.getReadouts(mode);
}

function makeFluxPinnedAnnotations(mode = getFluxPlotMode()) {
  return fluxPinnedReadoutController.makeAnnotations(mode);
}

function fluxPlotLayout(xTitle, yTitle, options = {}) {
  return fluxPinnedReadoutController.layout(xTitle, yTitle, options);
}

function clearFluxPinnedReadouts(mode = null) {
  fluxPinnedReadoutController.clear(mode);
}

function updateFluxPinnedAnnotations() {
  fluxPinnedReadoutController.update();
}

function addFluxPinnedReadout(pointInfo) {
  fluxPinnedReadoutController.add(pointInfo);
}

function removeFluxPinnedReadoutByAnnotationEvent(eventData) {
  fluxPinnedReadoutController.removeByAnnotationEvent(eventData);
}

function bindFluxPinnedReadoutEvents() {
  fluxPinnedReadoutController.bind();
}

function formatFluxLoadMessage(data) {
  return SpectrumFluxCommon.formatLoadMessage(data, {
    defaultMessage: "Flux loaded.",
    includeEventPoints: true,
    includeCalibration: true
  });
}

function formatFluxFitMessage(data) {
  const base = SpectrumFluxCommon.formatFitMessage(data, {
    defaultMessage: "Fit completed.",
    meanUnit: "ph",
    rmsUnit: "ph"
  });
  const parts = [base];
  if (data?.fit_range_was_default) parts.push(`Auto ROI: [${fmt(data.fit_e_min, 4)}, ${fmt(data.fit_e_max, 4)}] ph`);
  if (Number.isFinite(Number(data?.fit_curve_e_min)) && Number.isFinite(Number(data?.fit_curve_e_max))) {
    const suffix = data?.fit_curve_range_was_default ? "default fit range" : "user curve range";
    parts.push(`Fit curve range: [${fmt(data.fit_curve_e_min, 4)}, ${fmt(data.fit_curve_e_max, 4)}] ph (${suffix})`);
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
    }
  }
  return parts.filter(Boolean).join("\n");
}

function getFluxFitLinearEnabled() {
  return fluxFitToggleController.getLinear();
}

function getFluxFitWlsEnabled() {
  return fluxFitToggleController.getWls();
}

function setFluxFitToggleState(kind, enabled, options = {}) {
  fluxFitToggleController.set(kind, enabled, options);
}

function refreshFluxFitToggleButtons() {
  fluxFitToggleController.refresh();
}

function bindFluxFitToggleButtons() {
  fluxFitToggleController.bind();
}

function collectFluxLoadParams(options = {}) {
  const resetTimeWindow = options.resetTimeWindow ?? false;
  return {
    sig_path: text("flux_file_path"),
    ch_source: num("flux_channel"),
    file_type: num("flux_file_type"),
    flux_E: num("flux_E"),
    flux_CF: num("flux_CF"),
    flux_A: num("flux_A"),
    flux_B: num("flux_B"),
    flux_K: num("flux_K"),
    flux_C: num("flux_C"),
    cut_e_min: num("flux_cut_e_min"),
    cut_e_max: num("flux_cut_e_max"),
    bin_width: num("flux_bin_width"),
    time_min_str: resetTimeWindow ? "" : normalizeSpectrumTimeText(text("flux_time_min_str")),
    time_max_str: resetTimeWindow ? "" : normalizeSpectrumTimeText(text("flux_time_max_str")),
    reset_time_window: resetTimeWindow,
    exclude_path: text("flux_exclude_path"),
    autoscale: Boolean(options.autoscale)
  };
}

function collectFluxFitParams() {
  const mode = getFluxFitMode();
  const kind = fluxRegularModeKind(mode);
  const payload = {
    fit_e_min: num("flux_fit_e_min"),
    fit_e_max: num("flux_fit_e_max"),
    fit_plot_e_min: num("flux_fit_plot_e_min"),
    fit_plot_e_max: num("flux_fit_plot_e_max"),
    fit_mode: mode,
    fit_linear: getFluxFitLinearEnabled(),
    fit_wls: getFluxFitWlsEnabled(),
    fit_regular: getFluxFitRegularEnabled(),
    fit_peak_center: num("flux_fit_peak_center"),
    fit_regular_lambda_mu: num("flux_fit_regular_lambda_mu"),
    fit_regular_mu_width: num("flux_fit_regular_mu_width")
  };
  if (kind === "gauss") {
    Object.assign(payload, {
      fit_regular_rb_center: num("flux_fit_regular_rb_center"),
      fit_regular_rb_min: num("flux_fit_regular_rb_min"),
      fit_regular_rb_max: num("flux_fit_regular_rb_max"),
      fit_regular_lambda_center: num("flux_fit_regular_lambda_center"),
      fit_regular_lambda_band: num("flux_fit_regular_lambda_band")
    });
  } else if (kind === "split") {
    Object.assign(payload, {
      fit_regular_rb_l_center: num("flux_fit_regular_rb_l_center"),
      fit_regular_rb_l_min: num("flux_fit_regular_rb_l_min"),
      fit_regular_rb_l_max: num("flux_fit_regular_rb_l_max"),
      fit_regular_lambda_rb_l_center: num("flux_fit_regular_lambda_rb_l_center"),
      fit_regular_lambda_rb_l_band: num("flux_fit_regular_lambda_rb_l_band"),
      fit_regular_rb_r_center: num("flux_fit_regular_rb_r_center"),
      fit_regular_rb_r_min: num("flux_fit_regular_rb_r_min"),
      fit_regular_rb_r_max: num("flux_fit_regular_rb_r_max"),
      fit_regular_lambda_rb_r_center: num("flux_fit_regular_lambda_rb_r_center"),
      fit_regular_lambda_rb_r_band: num("flux_fit_regular_lambda_rb_r_band")
    });
  } else {
    Object.assign(payload, {
      fit_regular_rb_center: num("flux_fit_regular_rb_center"),
      fit_regular_rb_min: num("flux_fit_regular_rb_min"),
      fit_regular_rb_max: num("flux_fit_regular_rb_max"),
      fit_regular_lambda_center: num("flux_fit_regular_lambda_center"),
      fit_regular_lambda_band: num("flux_fit_regular_lambda_band"),
      fit_regular_lambda_tau: num("flux_fit_regular_lambda_tau"),
      fit_regular_tau_sigma_max: num("flux_fit_regular_tau_sigma_max")
    });
  }
  return payload;
}

function isDefaultFluxFitRange() {
  return SpectrumFluxCommon.isDefaultRange("flux_fit_e_min", "flux_fit_e_max");
}

function updateFluxFitRangeFromResponse(data) {
  SpectrumFluxCommon.updateRangeFromResponse(data, {
    minId: "flux_fit_e_min",
    maxId: "flux_fit_e_max",
    checkDefault: true
  });
}

function resetFluxFitState() {
  currentFluxFit = null;
  restoreFluxResults(null);
  if (currentFlux) drawFlux();
  DashboardCache.set("flux.fit", null);
  saveInputState();
}

function clearFluxCalculationResults() {
  setText("fluxCalcMeanRatio", "—");
}

function updateFluxCalculation() {
  if (!currentFluxFit || !(currentFluxFit.fit_mean || []).length) {
    clearFluxCalculationResults();
    return;
  }

  saveInputState();
  const ratio = num("flux_calc_ratio");
  if (!Number.isFinite(ratio) || Math.abs(ratio) < 1e-15) {
    clearFluxCalculationResults();
    return;
  }

  const calculated = (currentFluxFit.fit_mean || [])
    .map(value => Number(value) / ratio)
    .filter(value => Number.isFinite(value));
  setText("fluxCalcMeanRatio", calculated.length ? calculated.map(value => fmt(value, 5)).join(", ") : "—");
}

function restoreFluxResults(data) {
  if (!data) {
    setText("fluxFitMean", "—");
    setText("fluxFitRms", "—");
    clearFluxCalculationResults();
    return;
  }
  setText("fluxFitMean", (data.fit_mean || []).map(v => fmt(v, 5)).join(", "));
  setText("fluxFitRms", (data.fit_rms || []).map(v => fmt(v, 5)).join(", "));
  updateFluxCalculation();
}

function getFluxPlotMode() {
  return text("fluxPlotSelect") || "counts_flux";
}

function fluxLoadEndpointForMode(mode = getFluxPlotMode()) {
  return mode === "flux_time" ? "/api/flux/load_time_series" : "/api/flux/load_hist";
}

function fluxLoadingMessageForMode(mode = getFluxPlotMode(), autoscale = false) {
  if (mode === "flux_time") return autoscale ? "Autoscaling flux time series..." : "Loading flux time series...";
  return autoscale ? "Autoscaling flux histogram..." : "Loading flux histogram...";
}

function fluxModeHasLoadedData(mode = getFluxPlotMode(), data = currentFlux) {
  if (!data) return false;
  if (data.data_source_key && data.data_source_key !== fluxDataSourceKey()) return false;
  if (mode === "flux_time") {
    // data_kind marks a completed time-series request, including the valid case
    // where timestamps are unavailable and the returned point arrays are empty.
    return data.data_kind === "time_series";
  }
  return data.data_kind === "hist" && Array.isArray(data.e_axis) && Array.isArray(data.spectrum);
}

async function handleFluxPlotModeChange() {
  saveInputState();
  clearFluxPinnedReadouts();
  if (fluxModeHasLoadedData()) {
    drawFlux();
    return;
  }
  await loadFlux({
    auto: false,
    showAlert: false,
    loadingMessage: fluxLoadingMessageForMode(getFluxPlotMode(), false),
    resetTimeWindow: false
  });
}

function getFluxFitTrace() {
  if (!currentFluxFit || !(currentFluxFit.fit_curve || []).length) return null;
  return {
    x: currentFluxFit.e_axis,
    y: currentFluxFit.fit_curve,
    type: "scatter",
    mode: "lines",
    name: "Fit"
  };
}

function drawFluxPlaceholderForMode() {
  const mode = getFluxPlotMode();
  if (mode === "flux_time") {
    drawPlaceholderPlot("fluxPlot", "Load detector data with timestamps to display Photon number vs time", "Time", "Photon number [ph]");
  } else {
    drawPlaceholderPlot("fluxPlot", "Load detector data to display the flux histogram", "Photon number [ph]", "Counts");
  }
}

function fluxTimeBaseMs(data = currentFlux) {
  const start = normalizeSpectrumTimeText(data?.time_start || text("flux_time_start_str"));
  const d = parseSpectrumTimeText(start);
  return d ? d.getTime() : null;
}

function drawFluxHistogram(extraTraces = null) {
  if (!currentFlux || !Array.isArray(currentFlux.e_axis) || !Array.isArray(currentFlux.spectrum)) {
    drawFluxPlaceholderForMode();
    return;
  }
  const fitTrace = getFluxFitTrace();
  const overlays = Array.isArray(extraTraces) ? extraTraces : (fitTrace ? [fitTrace] : []);
  const traces = [{
    x: currentFlux.e_axis,
    y: currentFlux.spectrum,
    type: "scatter",
    mode: "lines",
    name: "Counts"
  }, ...overlays];
  Plotly.react("fluxPlot", traces, fluxPlotLayout("Photon number [ph]", "Counts"), {responsive: true});
  markPlotReady("fluxPlot");
  bindFluxPinnedReadoutEvents();
}

function drawFluxTime() {
  if (!currentFlux) {
    drawFluxPlaceholderForMode();
    return;
  }

  const tRel = currentFlux.event_time_rel || [];
  const values = currentFlux.event_axis_values || [];
  if (!currentFlux.time_available) {
    drawPlaceholderPlot("fluxPlot", "Timestamp data are unavailable for the current flux data", "Time", "Photon number [ph]");
    return;
  }
  if (!tRel.length || !values.length) {
    drawPlaceholderPlot("fluxPlot", "No events in the selected flux/time window", "Time", "Photon number [ph]");
    return;
  }

  const baseMs = fluxTimeBaseMs(currentFlux);
  const useAbsoluteTime = Number.isFinite(baseMs);
  const x = useAbsoluteTime ? tRel.map(t => baseMs + Number(t) * 1000.0) : tRel;
  const layout = fluxPlotLayout(useAbsoluteTime ? "Time" : "Time [s]", "Photon number [ph]");
  if (useAbsoluteTime) {
    layout.xaxis = mergePlotAxis(layout.xaxis, {
      type: "date",
      tickformat: "%H:%M:%S",
      hoverformat: "%Y/%m/%d %H:%M:%S.%L"
    });
  }

  const traces = [{
    x,
    y: values,
    type: "scattergl",
    mode: "markers",
    name: "Photon number",
    marker: {size: 4},
    hovertemplate: useAbsoluteTime
      ? "Time=%{x|%Y/%m/%d %H:%M:%S.%L}<br>Photon number=%{y:.6g} ph<extra></extra>"
      : "Time=%{x:.6g} s<br>Photon number=%{y:.6g} ph<extra></extra>"
  }];
  Plotly.react("fluxPlot", traces, layout, {responsive: true});
  markPlotReady("fluxPlot");
  bindFluxPinnedReadoutEvents();
}

function drawFlux(extraTraces = null) {
  if (getFluxPlotMode() === "flux_time") {
    drawFluxTime();
    return;
  }
  drawFluxHistogram(extraTraces);
}

const scheduleFluxAutoLoad = debounce((options = {}) => {
  const autoscale = options.autoscale ?? false;
  loadFlux({
    auto: true,
    showAlert: false,
    loadingMessage: options.loadingMessage || fluxLoadingMessageForMode(getFluxPlotMode(), autoscale),
    resetTimeWindow: options.resetTimeWindow ?? false,
    autoscale
  });
}, 500);

async function loadFlux(options = {}) {
  const auto = options.auto ?? false;
  const autoscale = options.autoscale ?? false;
  const showAlert = options.showAlert ?? true;
  const mode = options.mode || getFluxPlotMode();
  const loadingMessage = options.loadingMessage ?? fluxLoadingMessageForMode(mode, autoscale);
  const dataSourceKey = fluxDataSourceKey();
  const resetTimeWindow = options.resetTimeWindow ?? (fluxLastDataSourceKey === "" || fluxLastDataSourceKey !== dataSourceKey);
  const payload = collectFluxLoadParams({resetTimeWindow, autoscale});

  if (!String(payload.sig_path || "").trim()) {
    if (!auto) {
      setFluxState("ERROR");
      setFluxMessage("File Path is empty.");
      if (showAlert) alert("File Path is empty.");
    }
    return;
  }

  if (fluxLoadInFlight) {
    pendingFluxAutoLoad = true;
    pendingFluxResetTimeWindow = pendingFluxResetTimeWindow || resetTimeWindow;
    pendingFluxAutoscale = pendingFluxAutoscale || autoscale;
    return;
  }

  const requestId = ++fluxLoadRequestId;
  fluxLoadInFlight = true;
  fluxPanelState.begin(loadingMessage);

  try {
    const data = await postJSON(fluxLoadEndpointForMode(mode), payload);
    if (requestId !== fluxLoadRequestId) return;

    if (!fluxPanelState.applyResponseState(data, "Flux load failed.", {showAlert})) return;
    setFluxTimeMetadata(data, {forceTimeWindow: true});
    updateAxisInputsFromResponse(data, {min: "flux_cut_e_min", max: "flux_cut_e_max", bin: "flux_bin_width"});
    fluxLastDataSourceKey = dataSourceKey;
    if (mode === "flux_time") {
      currentFlux = {
        data_kind: "time_series",
        event_time_rel: data.event_time_rel || [],
        event_axis_values: data.event_axis_values || [],
        n_event_points: data.n_event_points || 0,
        time_start: data.time_start || "",
        time_available: Boolean(data.time_available),
        data_source_key: dataSourceKey
      };
    } else {
      currentFlux = {
        data_kind: "hist",
        e_axis: data.e_axis || [],
        spectrum: data.spectrum || [],
        time_start: data.time_start || "",
        time_available: Boolean(data.time_available),
        data_source_key: dataSourceKey
      };
    }
    currentFluxFit = null;
    clearFluxPinnedReadouts();
    await DashboardCache.set("flux.current", currentFlux);
    await DashboardCache.set("flux.fit", null);
    setFluxMessage(formatFluxLoadMessage(data));
    restoreFluxResults(null);
    drawFlux();
  } catch (err) {
    if (requestId !== fluxLoadRequestId) return;
    fluxPanelState.fail("Flux load failed", err, {showAlert});
  } finally {
    if (requestId === fluxLoadRequestId) fluxLoadInFlight = false;
    if (pendingFluxAutoLoad) {
      const resetPending = pendingFluxResetTimeWindow;
      const autoscalePending = pendingFluxAutoscale;
      pendingFluxAutoLoad = false;
      pendingFluxResetTimeWindow = false;
      pendingFluxAutoscale = false;
      scheduleFluxAutoLoad({resetTimeWindow: resetPending, autoscale: autoscalePending});
    }
  }
}

async function fitFlux() {
  fluxPanelState.begin("Fitting...");

  try {
    const data = await postJSON("/api/flux/fit", collectFluxFitParams());
    if (!fluxPanelState.applyResponseState(data, "Fit failed.")) return;
    currentFluxFit = data;
    updateFluxFitRangeFromResponse(data);
    restoreFluxResults(data);
    await DashboardCache.set("flux.fit", data);
    setFluxMessage(formatFluxFitMessage(data));
    drawFlux();
  } catch (err) {
    fluxPanelState.fail("Fit failed", err);
  }
}

function initializeFluxPanel() {
  refreshFluxFitToggleButtons();
  refreshFluxFitRegularButton();
  updateFluxFitControlsVisibility();
  drawFluxPlaceholderForMode();
  bindFluxPinnedReadoutEvents();
  updateFluxStatus({updateMessage: true});
}

let fluxPanelEventsBound = false;
function bindFluxPanelEvents() {
  if (fluxPanelEventsBound) return;
  fluxPanelEventsBound = true;
  byId("fluxParamPageSelect")?.addEventListener("change", event => {
    saveInputState();
    activateFluxParamPage(event.target.value);
  });
  byId("fluxPlotSelect")?.addEventListener("change", () => {
    if (typeof handleFluxPlotModeChange === "function") {
      handleFluxPlotModeChange();
    } else {
      saveInputState();
      drawFlux();
    }
  });
  byId("flux_fit_mode")?.addEventListener("change", () => {
    resetFluxFitState();
    updateFluxFitControlsVisibility();
  });
  byId("fluxFitRegularToggleBtn")?.addEventListener("click", () => setFluxFitRegularEnabled(!getFluxFitRegularEnabled()));
  if (typeof bindFluxFitToggleButtons === "function") bindFluxFitToggleButtons();
  ["flux_file_path", "flux_channel", "flux_file_type"].forEach(id => {
    const el = byId(id);
    if (!el) return;
    const eventName = el.tagName === "SELECT" ? "change" : "input";
    el.addEventListener(eventName, () => scheduleFluxAutoLoad({resetTimeWindow: true}));
    if (eventName !== "change") el.addEventListener("change", () => scheduleFluxAutoLoad({resetTimeWindow: true}));
  });
  ["flux_E", "flux_CF", "flux_A", "flux_B", "flux_K", "flux_C", "flux_cut_e_min", "flux_cut_e_max", "flux_bin_width", "flux_time_min_str", "flux_time_max_str", "flux_exclude_path"].forEach(id => {
    const el = byId(id);
    if (!el) return;
    const eventName = el.tagName === "SELECT" ? "change" : "input";
    const handleFluxInputChange = () => {
      if (id === "flux_time_min_str" || id === "flux_time_max_str") {
        const normalized = normalizeSpectrumTimeText(el.value);
        if (normalized && normalized !== el.value) el.value = normalized;
      }
      scheduleFluxAutoLoad({resetTimeWindow: false});
    };
    el.addEventListener(eventName, handleFluxInputChange);
    if (eventName !== "change") el.addEventListener("change", handleFluxInputChange);
  });
  byId("browseFluxDirBtn")?.addEventListener("click", () => browseFluxLocalPath("directory"));
  byId("browseFluxExcludeFileBtn")?.addEventListener("click", () => browseFluxLocalPath("file"));
  byId("fluxTimeStepMinusBtn")?.addEventListener("click", () => applyFluxTimeStep(-1));
  byId("fluxTimeStepPlusBtn")?.addEventListener("click", () => applyFluxTimeStep(1));
  byId("loadFluxBtn")?.addEventListener("click", () => loadFlux());
  byId("autoFluxBtn")?.addEventListener("click", () => loadFlux({autoscale: true}));
  ["flux_fit_plot_e_min", "flux_fit_plot_e_max"].forEach(id => {
    byId(id)?.addEventListener("input", debounce(() => {
      saveInputState();
    }, 200));
  });
  const updateFluxCalculationDebounced = debounce(updateFluxCalculation, 300);
  byId("flux_calc_ratio")?.addEventListener("input", updateFluxCalculationDebounced);
  byId("flux_calc_ratio")?.addEventListener("change", updateFluxCalculationDebounced);
  byId("fluxFitBtn")?.addEventListener("click", fitFlux);
}
