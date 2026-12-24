// Start-up (/api/config) and the state poll (/api/state) that keeps the page
// in step with the server.

let pollInFlight = false;

function applyStatus(data) {
  if (Array.isArray(data.boards)) {
    statusBoards.textContent = data.boards.length
      ? `Boards: ${data.boards.map((b) => b.ip).join(", ")}`
      : "Boards: none";
  }
  statusFps.textContent = probeEnabled
    ? `Probe: ${data.probe_index}/${data.probe_max}`
    : `FPS: ${data.fps.toFixed(1)}`;
  if (probeEnabled) statusModel.textContent = "Model: paused";
  else statusModel.textContent = data.model_ready ? `Model: ${data.model}` : "Model: loading…";
}

function applyProbeState(data) {
  if (typeof data.probe_enabled !== "boolean") return;
  probeEnabled = data.probe_enabled;
  probeAuto = !!data.probe_auto;
  if (typeof data.probe_mode === "string") probeMode = data.probe_mode;
  if (typeof data.probe_module_id === "number") probeModuleId = data.probe_module_id;
  applyProbeUi();
  updateProbeReadout(data);
}

// Settings follow the server unless being edited here (or paused by the probe).
function applySettingsState(data) {
  if (typeof data.board_mode === "string" && data.board_mode !== boardMode) {
    boardMode = data.board_mode;
    applyBoardMode();
  }
  if (typeof data.display_color === "string" && !settingsDirty && !colorEditing
      && data.display_color.toUpperCase() !== displayColor) {
    applyDisplayColor(data.display_color);
  }
  if (settingsDirty) return;

  if (!probeEnabled) {
    if (typeof data.invert === "boolean") {
      invert = data.invert;
      invertBtn.classList.toggle("active", invert);
    }
    if (typeof data.preview_mode === "string" && data.preview_mode !== previewMode) {
      previewMode = data.preview_mode;
      applyPreviewMode();
    }
    if (!sliderEditing) {
      SLIDERS.forEach((s) => {
        if (typeof data[s.key] !== "number") return;
        s.input.value = Math.round(data[s.key] * 100);
        updateSliderFill(s);
      });
    }
  }
  if (Array.isArray(data.parts)) {
    selectedParts = new Set(data.parts);
    if (typeof data.show_skeleton === "boolean" && data.show_skeleton !== showSkeleton) {
      showSkeleton = data.show_skeleton;
      applyPreviewMode();
    }
    applyPartsUi();
  }
}

async function pollState() {
  // A slow server must not pile up overlapping polls.
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    const data = await (await fetch("/api/state")).json();
    document.body.classList.remove("loading");  // controls now show server values

    applyProbeState(data);
    applyStatus(data);
    applySettingsState(data);

    // While painting, the local drawing is the truth; otherwise follow the server.
    if (paintPointerId !== null) return;
    if (probeEnabled && probeMode === "paint") paintGrid = data.grid.map((row) => row.slice());
    renderGrid(data.grid);
  } catch (err) {
    console.error("State poll failed:", err);
  } finally {
    pollInFlight = false;
  }
}

async function init() {
  try {
    const cfg = await (await fetch("/api/config")).json();
    matrixRows = cfg.matrix_rows;
    matrixCols = cfg.matrix_cols;
    tileCols = cfg.tile_cols;
    tileRows = cfg.tile_rows;
    installModulesX = cfg.install_modules_x;
    if (typeof cfg.module_count === "number") moduleCount = cfg.module_count;
    if (typeof cfg.cell_aspect_w === "number") cellAspectW = cfg.cell_aspect_w;
    if (typeof cfg.cell_aspect_h === "number") cellAspectH = cfg.cell_aspect_h;
    if (typeof cfg.display_color === "string") applyDisplayColor(cfg.display_color);
    buildPartButtons(cfg.parts_available ?? []);
    setMatrixLayout(matrixRows, matrixCols);
    statusHost.textContent = `Host: ${window.location.host}`;
    buildGrid();
    buildModuleButtons();
    SLIDERS.forEach(updateSliderFill);
    applyPreviewMode();
    applyBoardMode();
    applyProbeUi();
    setInterval(pollState, POLL_MS);
  } catch (err) {
    console.error("Config load failed:", err);
  }
}

init();
