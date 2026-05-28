// Global CCD state, constants, and shared defaults.

let ccdInitialized = false;
let ccdStatusPollTimer = null;
let ccdSocket = null;
let ccdSocketToken = 0;
const ccdWindowSockets = new Set();
let ccdPendingMeta = null;
let ccdLastMeta = null;
let ccdLastFrameMeta = null;
let ccdLastRaw = null;
let ccdIsLive = false;
let ccdSingleShotActive = false;
let ccdSingleShotProgressTimer = null;
let ccdSingleShotProgressHideTimer = null;
let ccdSingleShotProgressStartedAt = 0;
let ccdSingleShotProgressDurationMs = 1000;
let ccdLiveResumeRequested = false;
let ccdLastWsProblem = "";
let ccdCurrentDisplayRange = {minValue: 0, maxValue: 65535};
let ccdZoomWindow = null;
let ccdIsSelectingZoom = false;
let ccdZoomSelectionStart = null;
let ccdZoomSelectionEnd = null;
let ccdTrackedSpotCenter = null;
let ccdTrackSpotCenterEnabled = false;
let ccdTrackingRoiEnabled = false;
let ccdTrackingRoi = null;
let ccdTrackingRoiUsesDefault = true;
let ccdManualMarker = null;
let ccdManualMarkerVisible = false;
let ccdSourceDescriptors = {};
let ccdMessageLog = [];
let ccdLastMessageText = "";
let ccdLastIdentitySignature = "";
let ccdAnalysisSettingsUpdateTimer = null;
let ccdPercentInputLastValid = {};
let ccdRenderAnimationFrame = null;
let ccdReusableImageData = null;
let ccdReusableImageDataWidth = 0;
let ccdReusableImageDataHeight = 0;
let ccdWebGLRenderer = null;
let ccdWebGLRendererInitialized = false;
let ccdLastRendererModeMessage = "";
let ccdActiveAddressSourceId = null;
let ccdHistogramDraggingHandle = null;
let ccdHistogramLastPointerValue = null;
let ccdHistogramValueMax = 65535;

let ccdCanvasResizeObserver = null;
let ccdDprMediaQuery = null;
let ccdDprMediaQueryHandler = null;
let ccdLastDevicePixelRatio = 1;
const ccdClientId = `ccd-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
const ccdColormapLutCache = {};

const LUT_SIZE = 1024;
const LUT_MAX_INDEX = LUT_SIZE - 1;

const CCD_MESSAGE_LOG_LIMIT = 120;
const CCD_SOURCE_ADDRESS_STATE_KEY = "vigas.ccd.sourceAddresses.v1";
const CCD_VIEWER_STATE_KEY = "vigas.ccd.viewerState.v1";

const CCD_SOURCE_FALLBACK_DEFAULTS = {
  fake: {host: "127.0.0.1", port: "20012"},
  ccd_agent: {host: "127.0.0.1", port: "20013"}
};

const CCD_CENTROID_BACKGROUND_PERCENTILE = 0.10;
const CCD_CENTROID_CLIP_PERCENTILE = 0.995;
const CCD_CENTROID_THRESHOLD_FRACTION = 0.20;
const CCD_CENTROID_RADIUS_FACTOR = 2.0;
const CCD_CENTROID_MIN_RADIUS_FACTOR = 0.1;
const CCD_CENTROID_MAX_RADIUS_FACTOR = 20.0;
const CCD_CENTROID_MIN_RADIUS_PX = 3;
const CCD_CENTROID_SAMPLE_LIMIT = 16384;
const CCD_TRACKING_ROI_MIN_RADIUS_PX = 1.0;
// Minimum drag distance for starting a zoom rectangle, measured in CSS pixels.
// Keep this independent of canvas backing-store size / devicePixelRatio so
// browser zoom and high-DPI displays do not change the pointer feel.
const CCD_ZOOM_MIN_DRAG_CSS_PX = 6;
const CCD_PERCENT_MIN = 0;
const CCD_PERCENT_MAX = 100;
const CCD_DISPLAY_VALUE_MIN = 0;
const CCD_DISPLAY_VALUE_MAX = 65535;
const CCD_DISPLAY_VALUE_GAP = 1;
const CCD_HISTOGRAM_BINS = 256;
const CCD_HISTOGRAM_SAMPLE_LIMIT = 65536;
const CCD_HISTOGRAM_MIN_DYNAMIC_MAX = 16;

const CCD_PERCENT_INPUT_IDS = [
  "ccdAutoLowerPercent",
  "ccdAutoUpperPercent",
  "ccdCentroidBackgroundPercent",
  "ccdCentroidClipPercent",
  "ccdCentroidThresholdPercent"
];

const CCD_PERCENT_INPUT_DEFAULTS = {
  ccdAutoLowerPercent: {value: 1, text: "1"},
  ccdAutoUpperPercent: {value: 99.5, text: "99.5"},
  ccdCentroidBackgroundPercent: {value: CCD_CENTROID_BACKGROUND_PERCENTILE * 100, text: "10"},
  ccdCentroidClipPercent: {value: CCD_CENTROID_CLIP_PERCENTILE * 100, text: "99.5"},
  ccdCentroidThresholdPercent: {value: CCD_CENTROID_THRESHOLD_FRACTION * 100, text: "20"}
};

const CCD_PERCENT_ORDER_PAIRS = [
  {lowId: "ccdAutoLowerPercent", highId: "ccdAutoUpperPercent"},
  {lowId: "ccdCentroidBackgroundPercent", highId: "ccdCentroidClipPercent"}
];

const CCD_SHARED_ANALYSIS_PERCENT_FIELDS = [
  {field: "display_lower_percentile", id: "ccdAutoLowerPercent"},
  {field: "display_upper_percentile", id: "ccdAutoUpperPercent"},
  {field: "centroid_background_percentile", id: "ccdCentroidBackgroundPercent"},
  {field: "centroid_clip_percentile", id: "ccdCentroidClipPercent"},
  {field: "centroid_threshold_fraction", id: "ccdCentroidThresholdPercent"}
];

