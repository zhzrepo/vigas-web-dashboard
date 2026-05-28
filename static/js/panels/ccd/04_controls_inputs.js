// Display controls, numeric input validation, and shared analysis inputs.


function readCCDViewerState() {
  try {
    const raw = sessionStorage.getItem(CCD_VIEWER_STATE_KEY);
    const decoded = raw ? JSON.parse(raw) : {};
    return decoded && typeof decoded === "object" && !Array.isArray(decoded) ? decoded : {};
  } catch (err) {
    return {};
  }
}

function isValidCCDPoint(value) {
  return Boolean(
    value &&
    typeof value === "object" &&
    Number.isFinite(Number(value.x)) &&
    Number.isFinite(Number(value.y))
  );
}

function normalizeCCDStoredRange(value) {
  if (!value || typeof value !== "object") return null;
  const minValue = Number(value.minValue);
  const maxValue = Number(value.maxValue);
  if (!Number.isFinite(minValue) || !Number.isFinite(maxValue) || maxValue <= minValue) return null;
  return {minValue, maxValue};
}

function normalizeCCDStoredZoomWindow(value) {
  if (!value || typeof value !== "object") return null;
  const x0 = Number(value.x0);
  const y0 = Number(value.y0);
  const x1 = Number(value.x1);
  const y1 = Number(value.y1);
  if (![x0, y0, x1, y1].every(Number.isFinite) || x1 <= x0 || y1 <= y0) return null;
  return {x0, y0, x1, y1};
}

function normalizeCCDStoredTrackingRoi(value) {
  if (!value || typeof value !== "object") return null;
  const x = Number(value.x);
  const y = Number(value.y);
  const radius = Number(value.radius ?? value.r ?? value.radiusPx);
  if (![x, y, radius].every(Number.isFinite) || radius <= 0) return null;
  return {x, y, radius};
}

function writeCCDViewerState(state) {
  try {
    sessionStorage.setItem(CCD_VIEWER_STATE_KEY, JSON.stringify(state || {}));
  } catch (err) {}
}

function saveCCDViewerState(extra = {}) {
  const previous = readCCDViewerState();
  const state = {
    ...previous,
    autoScaleEnabled: isCCDAutoScaleEnabled(),
    spotTrackingEnabled: Boolean(ccdTrackSpotCenterEnabled),
    trackingRoiEnabled: Boolean(ccdTrackingRoiEnabled),
    trackingRoi: normalizeCCDStoredTrackingRoi(ccdTrackingRoi) || previous.trackingRoi || null,
    trackingRoiUsesDefault: Boolean(ccdTrackingRoiUsesDefault),
    rotate90CwEnabled: isCCDRotate90CwEnabled(),
    manualMarkerVisible: Boolean(ccdManualMarkerVisible),
    manualMarker: ccdManualMarker && isValidCCDPoint(ccdManualMarker)
      ? {x: Number(ccdManualMarker.x), y: Number(ccdManualMarker.y)}
      : null,
    zoomWindow: ccdZoomWindow ? {...ccdZoomWindow} : null,
    displayRange: normalizeCCDStoredRange(ccdCurrentDisplayRange) || previous.displayRange || null,
    displayControlGroup: text("ccdDisplayControlGroup") || previous.displayControlGroup || "image",
    liveRequested: Boolean(ccdLiveResumeRequested),
    ...extra
  };
  if (state.liveRequested !== undefined) ccdLiveResumeRequested = Boolean(state.liveRequested);
  writeCCDViewerState(state);
  if (typeof saveInputState === "function") saveInputState();
}

function markCCDLiveResumeRequested(value) {
  ccdLiveResumeRequested = Boolean(value);
  saveCCDViewerState({liveRequested: ccdLiveResumeRequested});
}

function restoreCCDViewerState() {
  const state = readCCDViewerState();

  if (typeof state.autoScaleEnabled === "boolean") setCCDAutoScaleEnabled(state.autoScaleEnabled);

  if (typeof state.spotTrackingEnabled === "boolean") {
    ccdTrackSpotCenterEnabled = state.spotTrackingEnabled;
  }
  if (typeof state.trackingRoiEnabled === "boolean") {
    ccdTrackingRoiEnabled = state.trackingRoiEnabled;
  }
  const storedTrackingRoi = normalizeCCDStoredTrackingRoi(state.trackingRoi);
  if (storedTrackingRoi) {
    ccdTrackingRoi = storedTrackingRoi;
    ccdTrackingRoiUsesDefault = state.trackingRoiUsesDefault === true ? true : false;
  } else {
    ccdTrackingRoiUsesDefault = true;
  }

  const rotateButton = byId("ccdRotate90CwToggleBtn");
  if (rotateButton && typeof state.rotate90CwEnabled === "boolean") {
    rotateButton.dataset.rotate90Cw = state.rotate90CwEnabled ? "true" : "false";
  }

  const storedMarker = isValidCCDPoint(state.manualMarker)
    ? {x: Number(state.manualMarker.x), y: Number(state.manualMarker.y)}
    : null;
  ccdManualMarker = storedMarker;
  if (typeof state.manualMarkerVisible === "boolean") {
    ccdManualMarkerVisible = state.manualMarkerVisible;
  }

  const storedRange = normalizeCCDStoredRange(state.displayRange);
  if (storedRange) {
    ccdCurrentDisplayRange = storedRange;
    setCCDDisplayRangeInputs(storedRange);
  }

  const storedZoom = normalizeCCDStoredZoomWindow(state.zoomWindow);
  ccdZoomWindow = storedZoom;

  const displayGroup = byId("ccdDisplayControlGroup");
  if (displayGroup && typeof state.displayControlGroup === "string" && state.displayControlGroup) {
    displayGroup.value = state.displayControlGroup;
  }

  ccdLiveResumeRequested = Boolean(state.liveRequested);
  syncCCDManualInputsDisabledState();
  syncCCDRotate90CwUI();
  syncCCDManualMarkerUI();
  syncCCDTrackingRoiUI();
  syncCCDSpotTrackingUI();
  syncCCDDisplayControlPanel();
  updateCCDZoomUI();
  return state;
}

function isCCDAutoScaleEnabled() {
  return byId("ccdAutoScaleBtn")?.dataset.autoScale !== "false";
}

function setCCDAutoScaleEnabled(enabled) {
  const button = byId("ccdAutoScaleBtn");
  if (!button) return;
  const isEnabled = Boolean(enabled);
  button.dataset.autoScale = isEnabled ? "true" : "false";
  button.setAttribute("aria-pressed", isEnabled ? "true" : "false");
  button.textContent = isEnabled ? "Auto On" : "Auto Off";
  button.classList.toggle("primary", isEnabled);
}

function toggleCCDAutoScale() {
  const nextEnabled = !isCCDAutoScaleEnabled();
  setCCDAutoScaleEnabled(nextEnabled);
  syncCCDManualInputsDisabledState();
  refreshCCDBackendAnalysisSettings();
  if (nextEnabled) {
    setCCDDisplayRangeInputs(ccdCurrentDisplayRange);
  }
  saveCCDViewerState();
}

const CCD_ALLOWED_COLORMAPS = new Set(["gray", "viridis", "cividis", "inferno", "magma", "plasma", "turbo", "jet", "andor-false1", "andor-false2"]);

function getCCDColormapName() {
  const colormap = text("ccdColormap") || "gray";
  return CCD_ALLOWED_COLORMAPS.has(colormap) ? colormap : "gray";
}

function isCCDRotate90CwEnabled() {
  return byId("ccdRotate90CwToggleBtn")?.dataset.rotate90Cw === "true";
}

function syncCCDRotate90CwUI() {
  const button = byId("ccdRotate90CwToggleBtn");
  if (!button) return;
  const enabled = isCCDRotate90CwEnabled();
  button.dataset.rotate90Cw = enabled ? "true" : "false";
  button.setAttribute("aria-pressed", enabled ? "true" : "false");
  button.textContent = enabled ? "Rotation 90° CW" : "Rotation Off";
  button.classList.toggle("primary", enabled);
}

function toggleCCDRotate90Cw() {
  const button = byId("ccdRotate90CwToggleBtn");
  if (!button) return;
  button.dataset.rotate90Cw = isCCDRotate90CwEnabled() ? "false" : "true";
  syncCCDRotate90CwUI();
  if (typeof refreshCCDCoordinateStatusBoxes === "function") refreshCCDCoordinateStatusBoxes();
  if (typeof syncCCDTrackingRoiInputs === "function") syncCCDTrackingRoiInputs({force: true});
  saveCCDViewerState();
  requestCCDRedraw();
}

function isCCDManualMarkerVisible() {
  return ccdManualMarkerVisible;
}

function syncCCDManualMarkerUI() {
  const button = byId("ccdMarkerToggleBtn");
  if (button) {
    button.dataset.markerVisible = ccdManualMarkerVisible ? "true" : "false";
    button.setAttribute("aria-pressed", ccdManualMarkerVisible ? "true" : "false");
    button.textContent = ccdManualMarkerVisible ? "Marker On" : "Marker Off";
    button.classList.toggle("primary", ccdManualMarkerVisible);
  }
  if (typeof setCCDManualMarkerStatus === "function") setCCDManualMarkerStatus(ccdManualMarker);
}

function setCCDManualMarkerVisible(visible, {redraw = true} = {}) {
  ccdManualMarkerVisible = Boolean(visible);
  syncCCDManualMarkerUI();
  saveCCDViewerState();
  if (redraw) requestCCDRedraw();
}

function toggleCCDManualMarkerVisible() {
  setCCDManualMarkerVisible(!ccdManualMarkerVisible);
}

function getCCDManualRange() {
  return syncCCDManualRangeInputs({force: true});
}

function getCCDAutoDisplayPercentiles() {
  const range = syncCCDAutoPercentInputs({force: true});
  return {
    lowerPercentile: range.low / 100,
    upperPercentile: range.high / 100
  };
}


function refreshCCDAutoDisplayRange() {
  refreshCCDBackendAnalysisSettings();
}

function syncCCDManualInputsDisabledState() {
  const disabled = isCCDAutoScaleEnabled();
  ["ccdVmin", "ccdVmax"].forEach(id => {
    const el = byId(id);
    if (el) el.disabled = disabled;
  });
}

function setCCDDisplayRangeInputs(range, {force = false} = {}) {
  if (!range) return;
  const normalized = normalizeCCDDisplayRange(range);
  syncCCDManualRangeLimits();
  const vminEl = byId("ccdVmin");
  const vmaxEl = byId("ccdVmax");
  if (vminEl && (force || document.activeElement !== vminEl)) vminEl.value = String(Math.round(normalized.minValue));
  if (vmaxEl && (force || document.activeElement !== vmaxEl)) vmaxEl.value = String(Math.round(normalized.maxValue));
  syncCCDManualRangeInputs({force});
  if (typeof updateCCDHistogramRangeLabel === "function") updateCCDHistogramRangeLabel(normalized);
}

function requestCCDRedraw() {
  const renderMeta = typeof getCCDRenderableMeta === "function" ? getCCDRenderableMeta() : ccdLastMeta;
  if (!ccdLastRaw || !renderMeta) return;
  if (ccdRenderAnimationFrame !== null) return;
  ccdRenderAnimationFrame = window.requestAnimationFrame(() => {
    ccdRenderAnimationFrame = null;
    const nextMeta = typeof getCCDRenderableMeta === "function" ? getCCDRenderableMeta() : ccdLastMeta;
    if (ccdLastRaw && nextMeta) {
      renderCCDRawFrame(ccdLastRaw, nextMeta);
    }
  });
}

function clampCCDNumber(value, minValue, maxValue) {
  return Math.min(maxValue, Math.max(minValue, value));
}

function formatCCDNumberForInput(value, digits = 3) {
  if (!Number.isFinite(value)) return "";
  const rounded = Number(value.toFixed(digits));
  return String(rounded);
}

function normalizeCCDSharedPercentValue(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return NaN;
  const percent = Math.abs(parsed) <= 1 ? parsed * 100 : parsed;
  return clampCCDNumber(percent, CCD_PERCENT_MIN, CCD_PERCENT_MAX);
}

function setCCDSharedPercentInputValue(id, percentValue, {force = false} = {}) {
  const value = clampCCDNumber(Number(percentValue), CCD_PERCENT_MIN, CCD_PERCENT_MAX);
  if (!Number.isFinite(value)) return false;
  const textValue = formatCCDNumberForInput(value, 3);
  ccdPercentInputLastValid[id] = {value, text: textValue};

  const el = byId(id);
  if (!el) return false;
  el.setCustomValidity("");
  if (!force && document.activeElement === el) return false;

  const changed = el.value !== textValue;
  if (changed) el.value = textValue;
  return changed;
}

function setCCDSharedNumberInputValue(id, value, {digits = 3, minValue = -Infinity, maxValue = Infinity, force = false} = {}) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return false;
  const bounded = clampCCDNumber(parsed, minValue, maxValue);
  const textValue = formatCCDNumberForInput(bounded, digits);
  const el = byId(id);
  if (!el) return false;
  el.setCustomValidity("");
  if (!force && document.activeElement === el) return false;
  const changed = el.value !== textValue;
  if (changed) el.value = textValue;
  return changed;
}

function getCCDSharedAnalysisConfig(meta = null) {
  if (!meta) return null;
  const config = meta.analysis_config || meta.analysisConfig || meta.shared_analysis_config;
  return config && typeof config === "object" ? config : null;
}

function syncCCDSharedAnalysisConfigFromBackend(meta = null) {
  const config = getCCDSharedAnalysisConfig(meta);
  if (!config) return false;

  let changed = false;
  CCD_SHARED_ANALYSIS_PERCENT_FIELDS.forEach(({field, id}) => {
    if (!(field in config)) return;
    const percentValue = normalizeCCDSharedPercentValue(config[field]);
    if (!Number.isFinite(percentValue)) return;
    changed = setCCDSharedPercentInputValue(id, percentValue) || changed;
  });

  if ("centroid_radius_factor" in config) {
    changed = setCCDSharedNumberInputValue("ccdCentroidRmsRadiusFactor", config.centroid_radius_factor, {
      digits: 2,
      minValue: CCD_CENTROID_MIN_RADIUS_FACTOR,
      maxValue: CCD_CENTROID_MAX_RADIUS_FACTOR
    }) || changed;
  }

  // The enabled flags are deliberately *not* synchronized here.  Numeric analysis
  // parameters belong to the camera instance, while Auto On/Off and Tracking On/Off
  // are still local viewer choices.
  return changed;
}

function setCCDNumberInputValue(el, value, {digits = 3, integer = false, force = false} = {}) {
  if (!el) return;
  if (!force && document.activeElement === el) return;
  const nextValue = integer ? String(Math.round(value)) : formatCCDNumberForInput(value, digits);
  if (el.value !== nextValue) el.value = nextValue;
}

function getCCDDisplayValueMax() {
  const bitDepth = getCCDBitDepth(ccdLastMeta);
  if (Number.isFinite(bitDepth) && bitDepth > 0 && bitDepth <= 30) {
    return Math.max(1, Math.round(Math.pow(2, bitDepth) - 1));
  }
  return CCD_DISPLAY_VALUE_MAX;
}

function syncCCDManualRangeLimits() {
  const valueMax = getCCDDisplayValueMax();
  const vminEl = byId("ccdVmin");
  const vmaxEl = byId("ccdVmax");
  if (vminEl) {
    vminEl.min = String(CCD_DISPLAY_VALUE_MIN);
    vminEl.max = String(Math.max(CCD_DISPLAY_VALUE_MIN, valueMax - CCD_DISPLAY_VALUE_GAP));
  }
  if (vmaxEl) {
    vmaxEl.min = String(CCD_DISPLAY_VALUE_MIN + CCD_DISPLAY_VALUE_GAP);
    vmaxEl.max = String(valueMax);
  }
  return valueMax;
}

function syncCCDOrderedNumberInputs(lowId, highId, {
  minValue,
  maxValue,
  minGap,
  lowFallback,
  highFallback,
  digits = 3,
  integer = false,
  force = false
}) {
  const lowEl = byId(lowId);
  const highEl = byId(highId);
  let low = Number(lowEl?.value);
  let high = Number(highEl?.value);
  if (!Number.isFinite(low)) low = lowFallback;
  if (!Number.isFinite(high)) high = highFallback;
  low = clampCCDNumber(low, minValue, maxValue);
  high = clampCCDNumber(high, minValue, maxValue);

  const activeId = document.activeElement?.id || "";
  if (high - low < minGap) {
    if (activeId === highId) {
      low = Math.max(minValue, high - minGap);
      if (high - low < minGap) high = Math.min(maxValue, low + minGap);
    } else {
      high = Math.min(maxValue, low + minGap);
      if (high - low < minGap) low = Math.max(minValue, high - minGap);
    }
  }

  low = clampCCDNumber(low, minValue, maxValue);
  high = clampCCDNumber(high, minValue, maxValue);
  if (high - low < minGap) {
    low = minValue;
    high = Math.min(maxValue, minValue + minGap);
  }

  setCCDNumberInputValue(lowEl, low, {digits, integer, force});
  setCCDNumberInputValue(highEl, high, {digits, integer, force});
  lowEl?.setCustomValidity("");
  highEl?.setCustomValidity("");
  return {low, high};
}

function syncCCDManualRangeInputs({force = false} = {}) {
  const valueMax = syncCCDManualRangeLimits();
  const range = syncCCDOrderedNumberInputs("ccdVmin", "ccdVmax", {
    minValue: CCD_DISPLAY_VALUE_MIN,
    maxValue: valueMax,
    minGap: CCD_DISPLAY_VALUE_GAP,
    lowFallback: CCD_DISPLAY_VALUE_MIN,
    highFallback: valueMax,
    digits: 0,
    integer: true,
    force
  });
  return {minValue: range.low, maxValue: range.high};
}

function getCCDPercentDefaultState(id) {
  const fallback = CCD_PERCENT_INPUT_DEFAULTS[id] || {value: 0, text: "0"};
  return {value: fallback.value, text: fallback.text};
}

function initializeCCDPercentInputState(id) {
  if (ccdPercentInputLastValid[id] && Number.isFinite(ccdPercentInputLastValid[id].value)) {
    return ccdPercentInputLastValid[id];
  }

  const el = byId(id);
  const raw = String(el?.value ?? "").trim();
  const value = Number(raw);
  if (raw !== "" && Number.isFinite(value) && value >= CCD_PERCENT_MIN && value <= CCD_PERCENT_MAX) {
    ccdPercentInputLastValid[id] = {value, text: raw};
  } else {
    ccdPercentInputLastValid[id] = getCCDPercentDefaultState(id);
    if (el) el.value = ccdPercentInputLastValid[id].text;
  }
  return ccdPercentInputLastValid[id];
}

function initializeCCDPercentInputStates() {
  CCD_PERCENT_INPUT_IDS.forEach(initializeCCDPercentInputState);
}

function getCCDLastValidPercentNumber(id) {
  return initializeCCDPercentInputState(id).value;
}

function readCCDPercentInput(id) {
  const el = byId(id);
  const state = initializeCCDPercentInputState(id);
  if (!el) return {id, valid: true, value: state.value, text: state.text, missing: true};

  const raw = String(el.value ?? "").trim();
  if (raw === "") {
    return {id, valid: false, value: NaN, text: raw, incomplete: true, reason: "empty"};
  }

  const value = Number(raw);
  if (!Number.isFinite(value)) {
    return {id, valid: false, value: NaN, text: raw, reason: "not numeric"};
  }
  if (value < CCD_PERCENT_MIN || value > CCD_PERCENT_MAX) {
    return {id, valid: false, value, text: raw, reason: "out of range"};
  }
  return {id, valid: true, value, text: raw};
}

function getCCDPercentValidation({activeId = null} = {}) {
  initializeCCDPercentInputStates();
  const values = {};
  const invalidIds = new Set();

  CCD_PERCENT_INPUT_IDS.forEach(id => {
    const parsed = readCCDPercentInput(id);
    values[id] = parsed;
    if (!parsed.valid) invalidIds.add(id);
  });

  CCD_PERCENT_ORDER_PAIRS.forEach(pair => {
    const low = values[pair.lowId];
    const high = values[pair.highId];
    if (!low?.valid || !high?.valid) return;
    if (!(low.value < high.value)) {
      if (activeId === pair.lowId || activeId === pair.highId) {
        invalidIds.add(activeId);
      } else {
        invalidIds.add(pair.lowId);
        invalidIds.add(pair.highId);
      }
    }
  });

  return {valid: invalidIds.size === 0, invalidIds, values};
}

function commitCCDPercentInputState(id, parsed) {
  if (!parsed || !parsed.valid) return;
  ccdPercentInputLastValid[id] = {value: parsed.value, text: parsed.text};
  const el = byId(id);
  if (el) el.setCustomValidity("");
}

function restoreCCDPercentInput(id) {
  const el = byId(id);
  const state = initializeCCDPercentInputState(id);
  if (el) {
    el.value = state.text;
    el.setCustomValidity("");
  }
}

function syncCCDPercentInputs({activeId = null, repairInvalid = false, repairActive = false} = {}) {
  let validation = getCCDPercentValidation({activeId});

  if (!validation.valid && repairInvalid) {
    const focusedId = document.activeElement?.id || null;
    const protectedActiveId = repairActive ? null : (activeId || focusedId);
    let idsToRepair = validation.invalidIds.size ? Array.from(validation.invalidIds) : CCD_PERCENT_INPUT_IDS;

    // Background refreshes and backend-setting syncs should not interrupt an
    // actively edited field. They can continue using the previous valid value
    // until the user commits or fixes the input.
    if (protectedActiveId) idsToRepair = idsToRepair.filter(id => id !== protectedActiveId);

    idsToRepair.forEach(restoreCCDPercentInput);
    validation = getCCDPercentValidation({activeId: protectedActiveId});

    const remainingInvalidIds = Array.from(validation.invalidIds || []);
    const onlyProtectedActiveInvalid = protectedActiveId
      && remainingInvalidIds.length > 0
      && remainingInvalidIds.every(id => id === protectedActiveId);

    if (!validation.valid && !onlyProtectedActiveInvalid) {
      // Last-resort recovery should never normally run, but it prevents a
      // corrupted state from leaking bad analysis settings to the backend.
      CCD_PERCENT_INPUT_IDS.forEach(id => {
        if (id === protectedActiveId) return;
        ccdPercentInputLastValid[id] = getCCDPercentDefaultState(id);
        restoreCCDPercentInput(id);
      });
      validation = getCCDPercentValidation({activeId: protectedActiveId});
    }
  }

  if (validation.valid) {
    CCD_PERCENT_INPUT_IDS.forEach(id => commitCCDPercentInputState(id, validation.values[id]));
  } else {
    validation.invalidIds.forEach(id => {
      const el = byId(id);
      if (el) el.setCustomValidity("Enter a percentage in [0, 100] and keep the lower value smaller than the upper value.");
    });
  }

  return {
    valid: validation.valid,
    autoLow: getCCDLastValidPercentNumber("ccdAutoLowerPercent"),
    autoHigh: getCCDLastValidPercentNumber("ccdAutoUpperPercent"),
    background: getCCDLastValidPercentNumber("ccdCentroidBackgroundPercent"),
    clip: getCCDLastValidPercentNumber("ccdCentroidClipPercent"),
    threshold: getCCDLastValidPercentNumber("ccdCentroidThresholdPercent")
  };
}

function handleCCDPercentInputEvent(event) {
  const id = event?.currentTarget?.id;
  if (!id) return;

  const validation = getCCDPercentValidation({activeId: id});
  const isCommitEvent = event.type === "change" || event.type === "blur";

  if (validation.valid) {
    syncCCDPercentInputs({activeId: id, repairInvalid: false});
    refreshCCDBackendAnalysisSettings();
    return;
  }

  // Do not repair relational constraints during typing. For example, when
  // Auto low = 8 and Auto high is edited from 90 to 70, the intermediate
  // value "7" is temporarily smaller than Auto low but should remain
  // editable so the user can finish typing "70". Invalid values are
  // restored only when the field is committed by blur/change.
  if (isCommitEvent) {
    syncCCDPercentInputs({activeId: id, repairInvalid: true, repairActive: true});
    refreshCCDBackendAnalysisSettings();
    return;
  }

  event.currentTarget.setCustomValidity("Enter a percentage in [0, 100] and keep the lower value smaller than the upper value.");
}

function syncCCDAutoPercentInputs({force = false} = {}) {
  const values = syncCCDPercentInputs({repairInvalid: force});
  return {low: values.autoLow, high: values.autoHigh};
}

function syncCCDCentroidPercentInputs({force = false} = {}) {
  const values = syncCCDPercentInputs({repairInvalid: force});
  return {
    background: values.background,
    clip: values.clip,
    threshold: values.threshold
  };
}

function syncCCDAllNumericInputs({force = false} = {}) {
  syncCCDManualRangeInputs({force});
  syncCCDAutoPercentInputs({force});
  syncCCDCentroidPercentInputs({force});
  syncCCDCentroidRadiusFactorInput({force});
  syncCCDTrackingRoiInputs({force});
}

function normalizeCCDDisplayRange(range, {fallback = ccdCurrentDisplayRange} = {}) {
  const valueMax = syncCCDManualRangeLimits();
  const fallbackMin = Number(fallback?.minValue);
  const fallbackMax = Number(fallback?.maxValue);
  let minValue = Number(range?.minValue);
  let maxValue = Number(range?.maxValue);
  if (!Number.isFinite(minValue)) minValue = Number.isFinite(fallbackMin) ? fallbackMin : CCD_DISPLAY_VALUE_MIN;
  if (!Number.isFinite(maxValue)) maxValue = Number.isFinite(fallbackMax) ? fallbackMax : valueMax;
  minValue = clampCCDNumber(minValue, CCD_DISPLAY_VALUE_MIN, valueMax);
  maxValue = clampCCDNumber(maxValue, CCD_DISPLAY_VALUE_MIN, valueMax);
  if (maxValue - minValue < CCD_DISPLAY_VALUE_GAP) {
    if (Number.isFinite(Number(range?.maxValue)) && !Number.isFinite(Number(range?.minValue))) {
      minValue = Math.max(CCD_DISPLAY_VALUE_MIN, maxValue - CCD_DISPLAY_VALUE_GAP);
    } else {
      maxValue = Math.min(valueMax, minValue + CCD_DISPLAY_VALUE_GAP);
      if (maxValue - minValue < CCD_DISPLAY_VALUE_GAP) {
        minValue = Math.max(CCD_DISPLAY_VALUE_MIN, maxValue - CCD_DISPLAY_VALUE_GAP);
      }
    }
  }
  return {minValue, maxValue};
}

function applyCCDManualDisplayRange(range, {
  turnOffAuto = true,
  updateInputs = true,
  forceInputs = true,
  save = true,
  redraw = true,
  updateHistogram = true
} = {}) {
  const normalized = normalizeCCDDisplayRange(range);
  const wasAuto = isCCDAutoScaleEnabled();
  ccdCurrentDisplayRange = normalized;
  if (updateInputs) setCCDDisplayRangeInputs(normalized, {force: forceInputs});
  if (turnOffAuto && wasAuto) {
    setCCDAutoScaleEnabled(false);
    syncCCDManualInputsDisabledState();
    refreshCCDBackendAnalysisSettings();
  }
  if (save) saveCCDViewerState({displayRange: normalized});
  if (updateHistogram && typeof updateCCDDisplayHistogram === "function") {
    updateCCDDisplayHistogram(ccdLastRaw, normalized);
  }
  if (redraw) requestCCDRedraw();
  return normalized;
}

function handleCCDManualRangeInput() {
  const range = syncCCDManualRangeInputs({force: true});
  applyCCDManualDisplayRange(range, {turnOffAuto: true, updateInputs: false});
}

