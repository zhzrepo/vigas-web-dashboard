async function ensurePanelInitialized(panelName) {
  if (panelName === "calculation") {
    const selectedMode = getHashCalculationMode() || text("calculationModeSelect") || "ics";
    await ensureCalculationModeInitialized(selectedMode);
    initializedPanels.add("calculation");
    return;
  }

  if (initializedPanels.has(panelName)) return;
  initializedPanels.add(panelName);

  if (panelName === "icsim") {
    const cached = await DashboardCache.get("icsim.plot");
    if (cached) {
      await drawICSimPlots(cached, false);
      await updateICSimStatus();
    } else {
      initializeICSimPanel();
    }
  }

  if (panelName === "ccd") {
    if (typeof initializeCCDPanel === "function") await initializeCCDPanel();
  }

  if (panelName === "spectrum") {
    await applySpectrumCalibration({force: false, showMessage: false});
    const cachedSpectrum = await DashboardCache.get("spectrum.current");
    const cachedFit = await DashboardCache.get("spectrum.fit");
    if (cachedSpectrum) {
      currentSpectrum = cachedSpectrum;
      currentSpectrumFit = cachedFit;
      restoreSpectrumResults(cachedFit);
      drawSpectrum(cachedFit?.fit_curve ? [{x: cachedFit.e_axis, y: cachedFit.fit_curve, type: "scatter", mode: "lines", name: "Fit"}] : []);
      setSpectrumState("DONE");
      setSpectrumMessage(cachedFit ? formatSpectrumFitMessage(cachedFit) : "Spectrum restored from cache.");
    } else {
      initializeSpectrumPanel();
    }
  }

  if (panelName === "flux") {
    const cachedFlux = await DashboardCache.get("flux.current");
    const cachedFit = await DashboardCache.get("flux.fit");
    if (cachedFlux) {
      currentFlux = cachedFlux;
      currentFluxFit = cachedFit;
      restoreFluxResults(cachedFit);
      drawFlux();
      setFluxState("DONE");
      setFluxMessage(cachedFit ? formatFluxFitMessage(cachedFit) : "Flux restored from cache.");
    } else {
      initializeFluxPanel();
    }
  }

  if (panelName === "polar") {
    const cachedPolar = await DashboardCache.get("polar.current");
    if (cachedPolar) {
      drawPolarResults(cachedPolar, false);
      setPolarState("DONE");
    } else {
      initializePolarPanel();
    }
  }
}

function bindEvents() {
  if (typeof bindCalculationPanelEvents === "function") bindCalculationPanelEvents();
  if (typeof bindICSimPanelEvents === "function") bindICSimPanelEvents();
  if (typeof bindSpectrumPanelEvents === "function") bindSpectrumPanelEvents();
  if (typeof bindFluxPanelEvents === "function") bindFluxPanelEvents();
  if (typeof bindPolarPanelEvents === "function") bindPolarPanelEvents();
  // CCD binds its many source/lifecycle/canvas handlers from initializeCCDPanel(),
  // because the CCD panel needs restored camera/viewer state before binding.

  document.querySelectorAll("[data-panel-card]").forEach(card => {
    card.addEventListener("click", event => {
      event.preventDefault();
      const panel = card.dataset.panelCard;
      window.location.hash = panel;
    });
  });

  window.addEventListener("hashchange", () => showPanel(getHashPanel()));
  window.addEventListener("resize", debounce(resizeVisiblePlots, 120));
}


async function clearDashboardCache() {
  sessionStorage.removeItem(INPUT_STATE_KEY);
  await DashboardCache.clear();
  // The cache has already been explicitly cleared; do not send a close beacon
  // for the same session while reloading.
  skipVIGASCloseBeaconOnce();
  window.location.reload();
}

window.clearVIGASDashboardCache = clearDashboardCache;

// Best-effort close cleanup. The backend waits a short grace period before
// deleting cache/<sessionId>/, so a normal refresh can cancel the deletion by
// touching the same session again.
window.addEventListener("pagehide", notifyVIGASSessionClosing);

window.addEventListener("DOMContentLoaded", () => {
  getVIGASSessionId();
  setupVIGASSessionIsolation(() => {
    // A duplicated tab/window may copy sessionStorage, including the old session id.
    // Give the duplicated window a new id so its frontend cache and backend services
    // are independent from the already-open window.
    // A duplicated tab may temporarily share the original window's session id.
    // Do not mark that original session as closed while this duplicated tab
    // resets itself and reloads.
    skipVIGASCloseBeaconOnce();
    resetVIGASSessionId();
    sessionStorage.removeItem(INPUT_STATE_KEY);
    window.location.reload();
  });

  restoreInputState();
  if (typeof setupPolarTableInputUI === "function") setupPolarTableInputUI();
  setupPathInputTooltips();
  activateCalculationMode(getHashCalculationMode() || text("calculationModeSelect") || "ics", {save: false, resize: false});
  activateICSimParamPage(text("icsimParamPageSelect") || "electron");
  activateSpectrumParamPage(text("spectrumParamPageSelect") || "load");
  activateFluxParamPage(text("fluxParamPageSelect") || "load");
  activateICSimPlot(text("icsimPlotSelect") || "spectrum");
  bindInputPersistence();
  bindEvents();
  showPanel(getHashPanel());
});
