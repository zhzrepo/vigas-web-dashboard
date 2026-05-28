const SpectrumFluxCommon = (() => {
  const PIN_OFFSETS = [
    [48, -42], [-48, -42], [48, 42], [-48, 42],
    [0, -58], [58, 0], [-58, 0], [0, 58]
  ];

  function normalizeFitToggleValue(value, defaultValue = false) {
    const textValue = String(value ?? "").trim().toLowerCase();
    if (["1", "true", "yes", "on"].includes(textValue)) return true;
    if (["0", "false", "no", "off"].includes(textValue)) return false;
    return Boolean(defaultValue);
  }

  function createFitToggleController(config = {}) {
    const linearHiddenId = config.linearHiddenId;
    const wlsHiddenId = config.wlsHiddenId;
    const linearButtonId = config.linearButtonId;
    const wlsButtonId = config.wlsButtonId;
    const defaultLinear = config.defaultLinear ?? true;
    const defaultWls = config.defaultWls ?? false;
    const boundFlag = config.boundFlag || "__spectrumFluxFitToggleBound";

    function get(kind) {
      const isLinear = kind === "linear";
      return normalizeFitToggleValue(text(isLinear ? linearHiddenId : wlsHiddenId), isLinear ? defaultLinear : defaultWls);
    }

    function set(kind, enabled, options = {}) {
      const isLinear = kind === "linear";
      const hiddenId = isLinear ? linearHiddenId : wlsHiddenId;
      const buttonId = isLinear ? linearButtonId : wlsButtonId;
      const label = isLinear ? "Linear" : "WLS";
      const hidden = byId(hiddenId);
      const button = byId(buttonId);

      if (hidden) hidden.value = enabled ? "1" : "0";
      if (button) {
        button.textContent = `${label} ${enabled ? "On" : "Off"}`;
        button.classList.toggle("primary", Boolean(enabled));
        button.setAttribute("aria-pressed", enabled ? "true" : "false");
        button.dataset[isLinear ? "fitLinear" : "fitWls"] = enabled ? "true" : "false";
      }
      if (options.save !== false && typeof saveInputState === "function") saveInputState();
    }

    function refresh() {
      set("linear", get("linear"), {save: false});
      set("wls", get("wls"), {save: false});
    }

    function bind() {
      const linearBtn = byId(linearButtonId);
      if (linearBtn && !linearBtn[boundFlag]) {
        linearBtn.addEventListener("click", () => set("linear", !get("linear")));
        linearBtn[boundFlag] = true;
      }

      const wlsBtn = byId(wlsButtonId);
      if (wlsBtn && !wlsBtn[boundFlag]) {
        wlsBtn.addEventListener("click", () => set("wls", !get("wls")));
        wlsBtn[boundFlag] = true;
      }
      refresh();
    }

    return {
      getLinear: () => get("linear"),
      getWls: () => get("wls"),
      set,
      refresh,
      bind
    };
  }

  function numericKey(value) {
    const n = Number(value);
    return Number.isFinite(n) ? `num:${n}` : `text:${String(value)}`;
  }

  function dateAwareXKey(value) {
    const dateMs = Date.parse(value);
    if (Number.isFinite(dateMs)) return `date:${dateMs}`;
    return numericKey(value);
  }

  function defaultPointLabel(point) {
    return `(${fmt(point.x, 6)}, ${fmt(point.y, 6)})`;
  }

  function formatTimeLikeX(value) {
    const dateMs = Date.parse(value);
    if (Number.isFinite(dateMs)) return formatSpectrumDate(new Date(dateMs));
    const n = Number(value);
    if (Number.isFinite(n) && Math.abs(n) > 1e11) return formatSpectrumDate(new Date(n));
    if (Number.isFinite(n)) return `${fmt(n, 6)} s`;
    return String(value ?? "");
  }

  function createPinnedReadoutController(config = {}) {
    const plotId = config.plotId;
    const idPrefix = config.idPrefix || `${plotId || "plot"}-pin`;
    const getMode = typeof config.getMode === "function" ? config.getMode : () => "default";
    const initialModes = config.initialModes || ["default"];
    const formatLabel = typeof config.formatLabel === "function" ? config.formatLabel : defaultPointLabel;
    const xKey = typeof config.xKey === "function" ? config.xKey : numericKey;
    const yKey = typeof config.yKey === "function" ? config.yKey : numericKey;
    const normalizeX = typeof config.normalizeX === "function" ? config.normalizeX : value => Number(value);
    const normalizeY = typeof config.normalizeY === "function" ? config.normalizeY : value => Number(value);
    const validate = typeof config.validate === "function"
      ? config.validate
      : (x, y) => Number.isFinite(Number(x)) && Number.isFinite(Number(y));
    const warnLabel = config.warnLabel || plotId || "Plot";
    const boundFlag = config.boundFlag || `__${idPrefix.replace(/[^A-Za-z0-9_]/g, "_")}PinnedReadoutEventsBound`;

    let readoutsByMode = {};
    initialModes.forEach(mode => { readoutsByMode[mode] = []; });
    let seq = 0;
    let suppressNextPlotClick = false;

    function getReadouts(mode = getMode()) {
      if (!readoutsByMode[mode]) readoutsByMode[mode] = [];
      return readoutsByMode[mode];
    }

    function makeAnnotations(mode = getMode()) {
      return getReadouts(mode).map((point, index) => {
        const [ax, ay] = PIN_OFFSETS[index % PIN_OFFSETS.length];
        return {
          name: point.id,
          xref: "x",
          yref: "y",
          x: point.x,
          y: point.y,
          text: formatLabel(point, mode),
          showarrow: true,
          arrowhead: 2,
          arrowsize: 1,
          arrowwidth: 1.2,
          ax,
          ay,
          bgcolor: "rgba(255,255,255,0.96)",
          bordercolor: "rgba(31, 119, 180, 0.95)",
          borderwidth: 1,
          borderpad: 4,
          font: {size: 13, color: "#101828"},
          align: "left",
          captureevents: true
        };
      });
    }

    function layout(xTitle, yTitle, options = {}) {
      return {
        ...layoutBase(xTitle, yTitle, options),
        annotations: makeAnnotations()
      };
    }

    function clear(mode = null) {
      if (mode) {
        readoutsByMode[mode] = [];
      } else {
        readoutsByMode = {};
        initialModes.forEach(initialMode => { readoutsByMode[initialMode] = []; });
      }
      update();
    }

    function update() {
      const div = byId(plotId);
      if (!div || !window.Plotly) return;
      try {
        Plotly.relayout(div, {annotations: makeAnnotations()});
      } catch (err) {
        console.warn(`${warnLabel} pinned readout update failed:`, err);
      }
    }

    function add(pointInfo) {
      if (!pointInfo) return;
      const mode = getMode();
      const x = normalizeX(pointInfo.x, pointInfo, mode);
      const y = normalizeY(pointInfo.y, pointInfo, mode);
      if (!validate(x, y, pointInfo, mode)) return;

      const readouts = getReadouts(mode);
      const curveNumber = Number.isInteger(pointInfo.curveNumber) ? pointInfo.curveNumber : null;
      const pointNumber = Number.isInteger(pointInfo.pointNumber) ? pointInfo.pointNumber : null;
      const traceName = pointInfo.data?.name || "";
      const pointXKey = xKey(x, mode);
      const pointYKey = yKey(y, mode);

      const duplicate = readouts.some(point => (
        point.curveNumber === curveNumber &&
        point.pointNumber === pointNumber &&
        point.traceName === traceName &&
        point.xKey === pointXKey &&
        point.yKey === pointYKey
      ));
      if (duplicate) return;

      readouts.push({
        id: `${idPrefix}-${++seq}`,
        mode,
        x,
        y,
        xKey: pointXKey,
        yKey: pointYKey,
        traceName,
        curveNumber,
        pointNumber
      });
      update();
    }

    function removeByAnnotationEvent(eventData) {
      const mode = getMode();
      const readouts = getReadouts(mode);
      const candidates = [eventData?.annotation, eventData?.fullAnnotation, eventData];
      const annotation = candidates.find(item => item && (item.name || item.text || item.x !== undefined || item.y !== undefined)) || null;
      let index = -1;

      if (annotation?.name) {
        index = readouts.findIndex(point => point.id === annotation.name);
      }
      if (index < 0 && Number.isInteger(eventData?.index)) {
        index = eventData.index;
      }
      if (index < 0 && annotation) {
        index = readouts.findIndex(point => (
          formatLabel(point, mode) === annotation.text &&
          xKey(point.x, mode) === xKey(annotation.x, mode) &&
          yKey(point.y, mode) === yKey(annotation.y, mode)
        ));
      }

      if (index < 0 || index >= readouts.length) return;
      readouts.splice(index, 1);
      suppressNextPlotClick = true;
      update();
      window.setTimeout(() => { suppressNextPlotClick = false; }, 0);
    }

    function bind() {
      const div = byId(plotId);
      if (!div || typeof div.on !== "function" || div[boundFlag]) return;

      div.on("plotly_click", eventData => {
        if (suppressNextPlotClick) {
          suppressNextPlotClick = false;
          return;
        }
        const point = eventData?.points?.[0];
        if (!point) return;
        add(point);
      });

      div.on("plotly_clickannotation", eventData => {
        removeByAnnotationEvent(eventData);
      });

      div[boundFlag] = true;
    }

    return {
      getReadouts,
      makeAnnotations,
      layout,
      clear,
      update,
      add,
      removeByAnnotationEvent,
      bind
    };
  }

  function formatFileList(data) {
    return (data?.files || []).join("\n");
  }

  function formatLoadMessage(data, options = {}) {
    if (!data) return "";
    const parts = [data.message || options.defaultMessage || "Data loaded."];
    if (data.n_events !== undefined) parts.push(`Events: ${data.n_events}`);
    if (data.n_selected !== undefined) parts.push(`Selected events: ${fmt(data.n_selected, options.selectedDigits ?? 2)}`);
    if (data.time_start) parts.push(`Start Time: ${data.time_start}`);
    if (data.time_real) parts.push(`Real Time: ${data.time_real}`);
    if (data.time_min || data.time_max) parts.push(`Time Window: ${data.time_min || "—"} to ${data.time_max || "—"}`);
    if (data.autoscale) parts.push(`Auto axis: min=${fmt(data.cut_e_min, 8)}, max=${fmt(data.cut_e_max, 8)}, bin width=${fmt(data.bin_width, 8)}`);
    if (data.exclude_count) parts.push(`Time Exclude ranges: ${data.exclude_count}`);
    if (options.includeEventPoints && data.n_event_points !== undefined) parts.push(`Flux-time points: ${data.n_event_points}`);
    if (options.includeCalibration && data.calibration?.slope !== undefined) {
      parts.push(`Calibration slope: ${fmt(data.calibration.slope, 6)} ph/channel`);
    }
    if (data.warning) parts.push(`Warning: ${data.warning}`);
    const files = formatFileList(data);
    if (files) parts.push(`Files:\n${files}`);
    return parts.join("\n");
  }

  function formatFitMessage(data, options = {}) {
    if (!data) return "";
    const meanUnit = options.meanUnit || "";
    const rmsUnit = options.rmsUnit || meanUnit;
    const meanLabel = meanUnit ? `Mean [${meanUnit}]` : "Mean";
    const rmsLabel = rmsUnit ? `RMS [${rmsUnit}]` : "RMS";
    const parts = [data.message || options.defaultMessage || "Fit completed."];
    if ((data.fit_mean || []).length) parts.push(`${meanLabel}: ${(data.fit_mean || []).map(v => fmt(v, 6)).join(", ")}`);
    if ((data.fit_rms || []).length) parts.push(`${rmsLabel}: ${(data.fit_rms || []).map(v => fmt(v, 6)).join(", ")}`);
    if ((data.fit_rb || []).length) parts.push(`RB [%]: ${(data.fit_rb || []).map(v => fmt(v, 6)).join(", ")}`);
    if (data.fit_linear !== undefined || data.fit_wls !== undefined) {
      parts.push(`Options: Linear ${data.fit_linear ? "On" : "Off"}, WLS ${data.fit_wls ? "On" : "Off"}`);
    }
    if (data.peaks) parts.push(`Fit JSON:\n${JSON.stringify(data.peaks, null, 2)}`);
    return parts.join("\n");
  }

  function isDefaultRange(minId, maxId) {
    const minEl = byId(minId);
    const maxEl = byId(maxId);
    return minEl && maxEl && Number(minEl.value) === 0 && Number(maxEl.value) === 0;
  }

  function updateRangeFromResponse(data, config = {}) {
    const minId = config.minId;
    const maxId = config.maxId;
    const checkDefault = config.checkDefault ?? true;
    if (!data || (checkDefault && !isDefaultRange(minId, maxId))) return false;
    const fitMin = Number(data[config.responseMinKey || "fit_e_min"]);
    const fitMax = Number(data[config.responseMaxKey || "fit_e_max"]);
    if (!Number.isFinite(fitMin) || !Number.isFinite(fitMax) || fitMax <= fitMin) return false;
    const minEl = byId(minId);
    const maxEl = byId(maxId);
    if (minEl) minEl.value = fmt(fitMin, config.digits ?? 6);
    if (maxEl) maxEl.value = fmt(fitMax, config.digits ?? 6);
    if (typeof saveInputState === "function") saveInputState();
    return true;
  }

  function createPanelStateController(config = {}) {
    const setState = typeof config.setState === "function" ? config.setState : () => {};
    const setMessage = typeof config.setMessage === "function" ? config.setMessage : () => {};

    function begin(message = "Running...") {
      if (typeof saveInputState === "function") saveInputState();
      setState("RUNNING");
      setMessage(message);
    }

    function applyResponseState(data, fallbackErrorMessage = "Operation failed.", options = {}) {
      setState(data?.state || (data?.ok ? "DONE" : "ERROR"));
      if (!data?.ok) {
        const message = data?.message || fallbackErrorMessage;
        setMessage(message);
        if (options.showAlert !== false) alert(message);
        return false;
      }
      return true;
    }

    function fail(prefix, err, options = {}) {
      setState("ERROR");
      const message = `${prefix}: ${err?.message || err}`;
      setMessage(message);
      if (options.showAlert !== false) alert(message);
      return message;
    }

    return {begin, applyResponseState, fail};
  }

  return {
    normalizeFitToggleValue,
    createFitToggleController,
    createPinnedReadoutController,
    createPanelStateController,
    numericKey,
    dateAwareXKey,
    formatTimeLikeX,
    formatLoadMessage,
    formatFitMessage,
    isDefaultRange,
    updateRangeFromResponse
  };
})();

window.SpectrumFluxCommon = SpectrumFluxCommon;
