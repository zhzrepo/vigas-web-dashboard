const CALCULATION_MODE_TITLES = {
  ics: "ICS Gamma Energy vs Scattering Angle",
  cs: "Compton Scattering Energy vs Scattering Angle"
};

function normalizeCalculationMode(mode) {
  return mode === "cs" ? "cs" : "ics";
}

function activateCalculationMode(mode, options = {}) {
  const selectedMode = normalizeCalculationMode(mode);
  const save = options.save ?? true;
  const resize = options.resize ?? true;

  const select = byId("calculationModeSelect");
  if (select && select.value !== selectedMode) select.value = selectedMode;
  setText("calculationTitle", CALCULATION_MODE_TITLES[selectedMode] || "Calculation");

  document.querySelectorAll(".calculation-page").forEach(page => {
    page.classList.toggle("active", page.dataset.calculationPage === selectedMode);
  });
  document.querySelectorAll(".calculator-state-pill").forEach(pill => {
    pill.classList.toggle("active", pill.dataset.calculationPage === selectedMode);
  });

  if (save) saveInputState();
  if (resize) setTimeout(resizeVisiblePlots, 50);
  return selectedMode;
}

async function ensureCalculationModeInitialized(mode) {
  const selectedMode = activateCalculationMode(mode, {save: false, resize: false});
  const initKey = `calculation.${selectedMode}`;
  if (initializedPanels.has(initKey)) return selectedMode;
  initializedPanels.add(initKey);

  if (selectedMode === "ics") {
    const cached = await DashboardCache.get("ics.calc");
    if (cached) {
      drawICS(cached, false);
      setCalculatorState("ics", "DONE");
    } else {
      calculateICS();
    }
  } else {
    const cached = await DashboardCache.get("cs.calc");
    if (cached) {
      drawCS(cached, false);
      setCalculatorState("cs", "DONE");
    } else {
      calculateCS();
    }
  }
  return selectedMode;
}

function getICSPayload() {
  return {
    LB: num("ics_LB"),
    EE: num("ics_EE"),
    THETA_UB: num("ics_THETA_UB"),
    NDOTS: num("ics_NDOTS")
  };
}

async function calculateICS() {
  saveInputState();
  setCalculatorState("ics", "RUNNING");

  try {
    const data = await postJSON("/api/ics/calc", getICSPayload());
    if (!data.ok) {
      setCalculatorState("ics", "ERROR");
      if (data.message) alert(data.message);
      return;
    }

    await drawICS(data, true);
    setCalculatorState("ics", "DONE");
  } catch (err) {
    setCalculatorState("ics", "ERROR");
    alert(`ICS calculation failed: ${err?.message || err}`);
  }
}

async function drawICS(data, cache = true) {
  setText("ics_egMax", fmt(data.eg_max, 4));
  Plotly.react("icsPlot", [{
    x: data.theta,
    y: data.eg,
    type: "scatter",
    mode: "lines",
    name: "Eγ"
  }], layoutBase("θ [mrad]", "Eγ [MeV]"), {responsive: true});
  markPlotReady("icsPlot");
  if (cache) await DashboardCache.set("ics.calc", data);
}

function getCSPayload() {
  return {
    Ei: num("cs_Ei"),
    THETA_LB: num("cs_THETA_LB"),
    THETA_UB: num("cs_THETA_UB"),
    THETA_INPUT1: num("cs_THETA_INPUT1"),
    THETA_INPUT2: num("cs_THETA_INPUT2"),
    NDOTS: num("cs_NDOTS")
  };
}

async function calculateCS(options = {}) {
  saveInputState();
  const redrawPlot = options.redrawPlot ?? true;
  const showAlert = options.showAlert ?? true;
  const requestId = ++csRequestId;
  setCalculatorState("cs", "RUNNING");

  try {
    const data = await postJSON("/api/cs/calc", getCSPayload());
    if (requestId !== csRequestId) return;

    if (!data.ok) {
      setCalculatorState("cs", "ERROR");
      if (showAlert && data.message) alert(data.message);
      return;
    }

    setText("cs_eg1", fmt(data.eg_output1, 4));
    setText("cs_eg2", fmt(data.eg_output2, 4));

    if (redrawPlot) {
      await drawCS(data, true);
    } else {
      const cached = await DashboardCache.get("cs.calc");
      await DashboardCache.set("cs.calc", {...(cached || {}), ...data});
    }
    setCalculatorState("cs", "DONE");
  } catch (err) {
    if (requestId !== csRequestId) return;
    setCalculatorState("cs", "ERROR");
    if (showAlert) alert(`CS calculation failed: ${err?.message || err}`);
  }
}

async function drawCS(data, cache = true) {
  setText("cs_eg1", fmt(data.eg_output1, 4));
  setText("cs_eg2", fmt(data.eg_output2, 4));
  Plotly.react("csPlot", [{
    x: data.theta,
    y: data.eg,
    type: "scatter",
    mode: "lines",
    name: "Eγ"
  }], layoutBase("θ [deg]", "Eγ [MeV]"), {responsive: true});
  markPlotReady("csPlot");
  if (cache) await DashboardCache.set("cs.calc", data);
}

let calculationPanelEventsBound = false;
function bindCalculationPanelEvents() {
  if (calculationPanelEventsBound) return;
  calculationPanelEventsBound = true;
  byId("ics_calcBtn")?.addEventListener("click", calculateICS);
  byId("cs_calcBtn")?.addEventListener("click", () => calculateCS());
  const updateSingleThetaResults = debounce(() => calculateCS({redrawPlot: false, showAlert: false}), 400);
  byId("cs_THETA_INPUT1")?.addEventListener("input", updateSingleThetaResults);
  byId("cs_THETA_INPUT2")?.addEventListener("input", updateSingleThetaResults);
  byId("calculationModeSelect")?.addEventListener("change", async event => {
    const selectedMode = activateCalculationMode(event.target.value);
    await ensureCalculationModeInitialized(selectedMode);
  });
}
