// Wiring probe (cell / row / column / paint) → POST /api/probe.

// Runs a probe request; logs instead of throwing (button handlers stay simple).
async function probeRequest(body, what) {
  try {
    return await postProbe(body);
  } catch (err) {
    console.error(`Probe ${what} failed:`, err);
    return null;
  }
}

function buildModuleButtons() {
  probeModuleButtonsEl.innerHTML = "";
  // Module buttons follow the physical install (module_id = row *
  // installModulesX + col), not one long row that's unreadable past a few.
  probeModuleButtonsEl.style.setProperty("--module-cols", String(installModulesX));

  for (let i = 0; i < moduleCount; i++) {
    const btn = document.createElement("button");
    btn.className = "toggle-btn module-btn";
    btn.textContent = String(i);
    btn.title = `Module ${i}`;
    btn.disabled = true;
    btn.addEventListener("click", async () => {
      const data = await probeRequest({ module_id: i }, "module select");
      if (!data) return;
      probeModuleId = data.probe_module_id;
      applyProbeUi();
    });
    probeModuleButtonsEl.appendChild(btn);
  }
}

function applyProbeUi() {
  document.body.classList.toggle("probe-mode", probeEnabled);
  probeToggleBtn.classList.toggle("active", probeEnabled);
  probeStatus.textContent = probeEnabled ? (probeAuto ? "auto" : "on") : "off";
  const painting = probeEnabled && probeMode === "paint";
  document.body.classList.toggle("paint-mode", painting);
  probePrevBtn.disabled = !probeEnabled || painting;
  probeNextBtn.disabled = !probeEnabled || painting;
  probeAutoBtn.disabled = !probeEnabled || painting;
  probeAutoBtn.classList.toggle("active", probeAuto);
  probeClearBtn.disabled = !painting;

  probeModeButtons.forEach((btn) => {
    btn.disabled = !probeEnabled;
    btn.classList.toggle("active", btn.dataset.mode === probeMode);
  });
  Array.from(probeModuleButtonsEl.children).forEach((btn, i) => {
    btn.disabled = !probeEnabled;
    btn.classList.toggle("active", i === probeModuleId);
  });

  if (probeEnabled) previewMode = "off";
  applyPreviewMode();  // probe on → stream off; probe off → stream back if needed
}

function updateProbeReadout(data) {
  if (typeof data.probe_index !== "number") return;
  probeIndexEl.textContent = String(data.probe_index);
  probeTileEl.textContent = String(data.probe_tile ?? 0);
  probeModuleEl.textContent = String(data.probe_module ?? 0);
}

probeToggleBtn.addEventListener("click", async () => {
  const data = await probeRequest({ enabled: !probeEnabled }, "toggle");
  if (!data) return;
  probeEnabled = data.probe_enabled;
  probeAuto = data.probe_auto;
  applyProbeUi();
});

probePrevBtn.addEventListener("click", () => probeRequest({ step: "prev" }, "step"));
probeNextBtn.addEventListener("click", () => probeRequest({ step: "next" }, "step"));

probeAutoBtn.addEventListener("click", async () => {
  const data = await probeRequest({ auto: !probeAuto }, "auto");
  if (!data) return;
  probeAuto = data.probe_auto;
  applyProbeUi();
});

probeModeButtons.forEach((btn) => btn.addEventListener("click", async () => {
  const data = await probeRequest({ mode: btn.dataset.mode }, "mode change");
  if (!data) return;
  probeMode = data.probe_mode;
  applyProbeUi();
}));

// --- Live paint (probe → Paint) ------------------------------------------------
// Press on an unlit cell to paint, on a lit cell to erase; drag to keep going.
// Works with mouse, pen and touch (pointer events). The whole grid is sent to
// the server (throttled) and pushed to the boards like any other frame.
let paintValue = 1;
let paintSendTimer = null;

const emptyPaintGrid = () => Array.from({ length: matrixRows }, () => new Array(matrixCols).fill(0));

function cellAt(x, y) {
  const el = document.elementFromPoint(x, y);
  return el && el.classList && el.classList.contains("grid-cell") ? el : null;
}

function schedulePaintSend() {
  if (paintSendTimer) return;
  paintSendTimer = setTimeout(() => {
    paintSendTimer = null;
    probeRequest({ paint: paintGrid }, "paint send");
  }, PAINT_SEND_MS);
}

function paintCell(cell) {
  const row = Number(cell.dataset.row);
  const col = Number(cell.dataset.col);
  if (!paintGrid[row] || paintGrid[row][col] === paintValue) return;
  paintGrid[row][col] = paintValue;
  cell.classList.toggle("probe-active", paintValue === 1);
  schedulePaintSend();
}

gridDisplay.addEventListener("pointerdown", (e) => {
  if (!(probeEnabled && probeMode === "paint")) return;
  const cell = cellAt(e.clientX, e.clientY);
  if (!cell) return;
  e.preventDefault();
  if (!paintGrid.length) paintGrid = emptyPaintGrid();
  paintValue = paintGrid[Number(cell.dataset.row)][Number(cell.dataset.col)] ? 0 : 1;
  paintPointerId = e.pointerId;
  paintCell(cell);
  try {
    gridDisplay.setPointerCapture(e.pointerId);  // keep the stroke if the finger leaves the grid
  } catch (_) {
    /* pointer already gone — the stroke still works inside the grid */
  }
});

gridDisplay.addEventListener("pointermove", (e) => {
  if (e.pointerId !== paintPointerId) return;
  // Pointer capture keeps the target fixed, so look up the cell under the finger.
  const cell = cellAt(e.clientX, e.clientY);
  if (cell) paintCell(cell);
});

function endPaint(e) {
  if (e.pointerId !== paintPointerId) return;
  paintPointerId = null;
  schedulePaintSend();
}
gridDisplay.addEventListener("pointerup", endPaint);
gridDisplay.addEventListener("pointercancel", endPaint);

probeClearBtn.addEventListener("click", () => {
  paintGrid = emptyPaintGrid();
  gridDisplay.querySelectorAll(".probe-active").forEach((c) => c.classList.remove("probe-active"));
  probeRequest({ clear: true, paint: paintGrid }, "paint clear");
});
