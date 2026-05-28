const icsimPlotLabels = {
  spectrum: "Spectrum",
  rbFlux: "Relative Bandwidth / Flux",
  rbFluxRatio: "Relative Bandwidth / Flux ratio",
  spot: "Spot",
  stokes: "Stokes Map"
};

let icsimRunRequestInFlight = false;
let icsimPlotRequestInFlight = false;

const icsimPlotPlaceholders = {
  spectrum: {
    title: "Load output file to display the Spectrum",
    xTitle: "Eγ [MeV]",
    yTitle: "Photons / bin"
  },
  rbFlux: {
    title: "Load output file to display the Relative Bandwidth / Flux",
    xTitle: "Collecting angle [mrad]",
    yTitle: "Relative bandwidth / Flux"
  },
  rbFluxRatio: {
    title: "Load output file to display the Relative Bandwidth / Flux ratio",
    xTitle: "Collecting angle [mrad]",
    yTitle: "Relative bandwidth / Flux ratio"
  },
  spot: {
    title: "Load output file to display the Spot",
    xTitle: "x [cm]",
    yTitle: "y [cm]"
  },
  stokes: {
    title: "Load output file to display the Stokes Map",
    xTitle: "x [cm]",
    yTitle: "y [cm]"
  }
};

function drawICSimPlaceholder(plotKey = "spectrum") {
  const placeholder = icsimPlotPlaceholders[plotKey] || icsimPlotPlaceholders.spectrum;
  drawPlaceholderPlot("icsimSelectedPlot", placeholder.title, placeholder.xTitle, placeholder.yTitle);
}

function activateICSimPlot(plotName = "spectrum") {
  const validPlots = Object.keys(icsimPlotLabels);
  const plot = validPlots.includes(plotName) ? plotName : "spectrum";
  const select = byId("icsimPlotSelect");
  if (select && select.value !== plot) select.value = plot;
  setText("icsimPlotTitle", icsimPlotLabels[plot]);

  const stokesSelect = byId("stokesSelect");
  if (stokesSelect) stokesSelect.classList.toggle("is-hidden", plot !== "stokes");

  drawICSimSelectedPlot();
}

function initializeICSimPanel() {
  drawICSimSelectedPlot();
  updateICSimStatus();
}


function collectSimulationParams() {
  const payload = {};
  for (const id of simParamIds) payload[id] = num(id);
  for (const id of simTextParamIds) payload[id] = text(id);
  return payload;
}

function collectPlotParams() {
  const payload = {};
  for (const id of plotParamIds) payload[id] = num(id);
  return payload;
}

async function updateICSimStatus() {
  const data = await getJSON("/api/icsim/status");
  setText("statePill", data.state || "IDLE");
  setText("messageBox", data.message || "");
  if (data.state !== "RUNNING" && statusTimer) {
    clearInterval(statusTimer);
    statusTimer = null;
  }
}

async function runICSim() {
  if (icsimRunRequestInFlight) return;
  icsimRunRequestInFlight = true;
  const runBtn = byId("runBtn");
  if (runBtn) runBtn.disabled = true;

  try {
    saveInputState();
    setText("messageBox", "Starting simulation...");
    const data = await postJSON("/api/icsim/run", collectSimulationParams());
    if (!data.ok && data.message) alert(data.message);
    await updateICSimStatus();
    if (data.ok && !statusTimer) statusTimer = setInterval(updateICSimStatus, 1000);
  } finally {
    icsimRunRequestInFlight = false;
    if (runBtn) runBtn.disabled = false;
  }
}


async function drawICSimPlots(data, cache = true) {
  lastICSimPlotData = data;

  setText("totalFlux", fmt(data.total_flux, 4));
  setText("collectFlux", fmt(data.collecting_flux ?? data.collecting_flux_calc, 4));
  setText("fluxRatio", fmt(data.flux_ratio ?? data.flux_ratio_calc, 4));
  setText("rbCalc", fmt(data.rb ?? data.rb_calc, 4));

  drawICSimSelectedPlot();

  if (cache) await DashboardCache.set("icsim.plot", data);
}

function drawICSimSelectedPlot() {
  const plotDivId = "icsimSelectedPlot";
  const select = byId("icsimPlotSelect");
  const plotKey = select ? select.value : "spectrum";
  const stokesSelect = byId("stokesSelect");

  setText("icsimPlotTitle", icsimPlotLabels[plotKey] || "Spectrum");
  if (stokesSelect) stokesSelect.classList.toggle("is-hidden", plotKey !== "stokes");

  if (!lastICSimPlotData) {
    drawICSimPlaceholder(plotKey);
    return;
  }
  const data = lastICSimPlotData;

  if (plotKey === "rbFlux" || plotKey === "rbFluxRatio") {
    const useFluxRatio = plotKey === "rbFluxRatio";
    const totalFlux = Number(data.total_flux) || 0;
    const fluxRatioY = Array.isArray(data.flux_ratio_y)
      ? data.flux_ratio_y
      : (Array.isArray(data.flux_y) && totalFlux > 0
        ? data.flux_y.map(v => Number(v) / totalFlux * 100.0)
        : []);
    const rightTraceY = useFluxRatio ? fluxRatioY : data.flux_y;
    const rightTraceName = useFluxRatio ? "Flux ratio [%]" : "Flux";
    const rightAxisTitle = useFluxRatio ? "Flux ratio [%]" : "Flux [photons/pulse]";

    const base = layoutBase("Collecting angle [mrad]", "RB [%]", {
      margin: {t: 46, r: 126, b: 100, l: 92}
    });
    Plotly.react(plotDivId, [
      {
        x: data.flux_RB_x,
        y: data.RB_y,
        type: "scatter",
        mode: "lines",
        name: "RB [%]",
        yaxis: "y"
      },
      {
        x: data.flux_RB_x,
        y: rightTraceY,
        type: "scatter",
        mode: "lines",
        name: rightTraceName,
        yaxis: "y2"
      }
    ], {
      ...base,
      xaxis: mergePlotAxis(base.xaxis, {
        showline: true,
        mirror: false,
        ticks: "outside",
        showgrid: true
      }),
      yaxis: mergePlotAxis(base.yaxis, {
        showline: true,
        mirror: false,
        ticks: "outside"
      }),
      yaxis2: {
        title: axisTitle(rightAxisTitle, 20, 16),
        tickfont: {size: 16},
        overlaying: "y",
        side: "right",
        showline: true,
        mirror: false,
        ticks: "outside",
        showgrid: false,
        zeroline: false,
        automargin: true
      },
      legend: {orientation: "h", x: 0, y: 1.12, xanchor: "left", yanchor: "bottom"}
    }, {responsive: true});
    markPlotReady(plotDivId);
    return;
  }

  if (plotKey === "spot") {
    plotHeatmap(plotDivId, data.img_x, data.img_y, data.img_data, "Intensity", "norm.");
    return;
  }

  if (plotKey === "stokes") {
    drawStokesPlot();
    return;
  }

  Plotly.react(plotDivId, [{
    x: data.spectrum_x,
    y: data.spectrum_y,
    type: "scatter",
    mode: "lines",
    name: "Spectrum"
  }], layoutBase("Eγ [MeV]", "Photons / bin"), {responsive: true});
  markPlotReady(plotDivId);
}

function drawStokesPlot() {
  if (!lastICSimPlotData) return;
  const select = byId("stokesSelect");
  const key = select ? select.value : "img_s1";
  const label = key.replace("img_", "").toUpperCase();
  plotHeatmap("icsimSelectedPlot", lastICSimPlotData.img_x, lastICSimPlotData.img_y, lastICSimPlotData[key], label, label);
}

async function updatePlots() {
  if (icsimPlotRequestInFlight) return;
  icsimPlotRequestInFlight = true;
  const plotBtn = byId("plotBtn");
  if (plotBtn) plotBtn.disabled = true;

  saveInputState();
  setText("statePill", "RUNNING");

  try {
    const data = await postJSON("/api/icsim/plot", collectPlotParams());
    await updateICSimStatus();
    if (!data.ok) {
      alert(data.message);
      return;
    }
    await drawICSimPlots(data, true);
  } catch (err) {
    setText("statePill", "ERROR");
    alert(`ICSim plot update failed: ${err?.message || err}`);
  } finally {
    icsimPlotRequestInFlight = false;
    if (plotBtn) plotBtn.disabled = false;
  }
}

let icsimPanelEventsBound = false;
function bindICSimPanelEvents() {
  if (icsimPanelEventsBound) return;
  icsimPanelEventsBound = true;
  byId("runBtn")?.addEventListener("click", runICSim);
  byId("plotBtn")?.addEventListener("click", updatePlots);
  byId("icsimParamPageSelect")?.addEventListener("change", event => {
    saveInputState();
    activateICSimParamPage(event.target.value);
  });
  byId("icsimPlotSelect")?.addEventListener("change", event => {
    saveInputState();
    activateICSimPlot(event.target.value);
  });
  byId("stokesSelect")?.addEventListener("change", () => {
    saveInputState();
    drawICSimSelectedPlot();
  });
}
