// Shared by every debugger script: timings, page elements, UI state, API calls.
// Plain scripts (no build step), loaded in order by index.html:
// state.js → grid.js → controls.js → probe.js → main.js

// Timing (ms)
const POLL_MS = 120;              // how often the page reads /api/state
const SETTINGS_DEBOUNCE_MS = 150; // wait for slider/colour edits to settle before posting
const PAINT_SEND_MS = 30;         // paint mode: max one grid post per this interval

// Layout, from /api/config.
let matrixRows = 0;
let matrixCols = 0;
let tileCols = 8;
let tileRows = 8;
let installModulesX = 1;
let cellAspectW = 1;
let cellAspectH = 1;
let moduleCount = 1;

const $ = (id) => document.getElementById(id);

const gridDisplay = $("grid-display");
const streamImg = $("stream");
const statusFps = $("status-fps");
const statusModel = $("status-model");
const statusBoards = $("status-boards");
const statusHost = $("status-host");

// Sliders: 0–100 in the UI → 0.0–1.0 in the API (key = /api/settings field).
const fixed2 = (v) => v.toFixed(2);
const percent = (v) => `${Math.round(v * 100)}%`;
const SLIDERS = [
  { id: "confidence", key: "confidence", format: fixed2 },
  { id: "cell-coverage", key: "cell_coverage", format: fixed2 },
  { id: "smoothing", key: "smoothing", format: fixed2 },
  { id: "brightness", key: "brightness", format: percent },
].map((s) => ({ ...s, input: $(`${s.id}-slider`), valueEl: $(`${s.id}-value`) }));

const partsButtonsEl = $("parts-buttons");
const skeletonBtn = $("skeleton-btn");
const previewButtons = document.querySelectorAll("#preview-buttons button");
const invertBtn = $("invert-btn");
const boardModeButtons = document.querySelectorAll("#board-mode-buttons button");
const boardModeBanner = $("board-mode-banner");
const ledColorInput = $("led-color-input");
const ledColorValue = $("led-color-value");

const probeToggleBtn = $("probe-toggle-btn");
const probeStatus = $("probe-status");
const probeIndexEl = $("probe-index");
const probeTileEl = $("probe-tile");
const probeModuleEl = $("probe-module");
const probeModuleButtonsEl = $("probe-module-buttons");
const probeModeButtons = document.querySelectorAll("#probe-mode-buttons button");
const probePrevBtn = $("probe-prev-btn");
const probeAutoBtn = $("probe-auto-btn");
const probeNextBtn = $("probe-next-btn");
const probeClearBtn = $("probe-clear-btn");

// UI state (mirrors the server; refreshed by every poll unless being edited).
let invert = false;
let showSkeleton = false;
let selectedParts = new Set();
let displayColor = "#FFFFFF";
let colorEditing = false;
// Preview modes, one button each. off (default) = no camera image: lit cells
// filled in the LED colour + the skeleton if on. overlay = camera + mask.
let previewMode = "off";
// What every board shows: live frames, its own id, or LEDs off.
let boardMode = "live";
let probeEnabled = false;
let probeAuto = false;
let probeMode = "cell";
let probeModuleId = 0;
let sliderEditing = false;
let settingsDirty = false;  // local edits not yet posted — polls don't overwrite them

// Paint (probe → Paint): the local drawing, and the pointer drawing it.
let paintGrid = [];
let paintPointerId = null;

async function postJson(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
}

// Partial bodies are fine: the server only changes the keys it receives.
const postSettings = (body) => postJson("/api/settings", body);
const postProbe = (body) => postJson("/api/probe", body);
