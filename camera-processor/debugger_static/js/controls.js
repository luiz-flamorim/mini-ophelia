// Detection, preview, LED and board controls → POST /api/settings.

const PART_LABELS = {
  person: "Person",
  hair: "Hair",
  face: "Face",
  skin: "Skin",
  clothes: "Clothes",
  other: "Other",
  hands: "Hands",
};
const BOARD_MODE_BANNERS = {
  id: "Boards showing their ID",
  off: "Board LEDs off",
};
let settingsTimer = null;

// --- Settings ----------------------------------------------------------------

function settingsBody() {
  const body = {
    invert,
    preview_mode: previewMode,
    display_color: displayColor,
    parts: Array.from(selectedParts),
    show_skeleton: showSkeleton,
  };
  SLIDERS.forEach((s) => {
    body[s.key] = parseInt(s.input.value, 10) / 100;
  });
  return body;
}

async function pushSettings() {
  try {
    await postSettings(settingsBody());
    settingsDirty = false;
  } catch (err) {
    console.error("Settings update failed:", err);
  }
}

function scheduleSettings() {
  settingsDirty = true;
  if (settingsTimer) clearTimeout(settingsTimer);
  settingsTimer = setTimeout(pushSettings, SETTINGS_DEBOUNCE_MS);
}

// --- Sliders -----------------------------------------------------------------

function updateSliderFill(slider) {
  const max = parseFloat(slider.input.max);
  const value = parseFloat(slider.input.value);
  slider.input.parentElement.style.setProperty("--slider-value", max > 0 ? value / max : 0);
  slider.valueEl.textContent = slider.format(value / 100);
}

const startSliderEdit = () => { sliderEditing = true; };
const endSliderEdit = () => { sliderEditing = false; };

SLIDERS.forEach((s) => {
  const el = s.input;
  ["pointerdown", "touchstart"].forEach((type) => el.addEventListener(type, startSliderEdit, { passive: true }));
  ["pointerup", "pointercancel", "touchend", "touchcancel"].forEach((type) => el.addEventListener(type, endSliderEdit));
  el.addEventListener("change", () => {
    endSliderEdit();
    scheduleSettings();
  });
  el.addEventListener("input", () => {
    updateSliderFill(s);
    scheduleSettings();
  });
});

// --- Body parts + skeleton ---------------------------------------------------

function buildPartButtons(available) {
  partsButtonsEl.innerHTML = "";
  available.forEach((part) => {
    const btn = document.createElement("button");
    btn.className = "toggle-btn part-btn";
    btn.dataset.part = part;
    btn.textContent = PART_LABELS[part] ?? part;
    btn.addEventListener("click", () => {
      if (selectedParts.has(part)) selectedParts.delete(part);
      else selectedParts.add(part);
      applyPartsUi();
      scheduleSettings();
    });
    partsButtonsEl.appendChild(btn);
  });
}

function applyPartsUi() {
  Array.from(partsButtonsEl.children).forEach((btn) => {
    btn.classList.toggle("active", selectedParts.has(btn.dataset.part));
  });
  skeletonBtn.classList.toggle("active", showSkeleton);
}

skeletonBtn.addEventListener("click", () => {
  showSkeleton = !showSkeleton;
  applyPartsUi();
  applyPreviewMode();
  scheduleSettings();
});

// --- Preview -----------------------------------------------------------------

function setProcessedStream(enabled) {
  if (enabled) {
    // Switching between active modes doesn't need a new connection — the
    // server serves whichever image matches the current mode on the same
    // stream. Reconnecting on every click piles up concurrent
    // multipart/x-mixed-replace connections and eventually locks up the tab.
    if (!streamImg.getAttribute("src")) streamImg.src = `/api/stream?t=${Date.now()}`;
  } else {
    streamImg.removeAttribute("src");
  }
}

function applyPreviewMode() {
  previewButtons.forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.preview === previewMode);
  });
  document.body.classList.toggle("preview-off", previewMode === "off");
  // "Off" still streams the skeleton (drawn on black) when it's on.
  setProcessedStream(!probeEnabled && (previewMode !== "off" || showSkeleton));
}

previewButtons.forEach((btn) => btn.addEventListener("click", async () => {
  if (btn.dataset.preview === previewMode) return;
  previewMode = btn.dataset.preview;
  settingsDirty = true;
  applyPreviewMode();  // the stream starts loading while the settings post runs
  await pushSettings();
}));

// --- LED colour + invert -----------------------------------------------------

// "input" fires while dragging in the picker; "change" when it closes.
ledColorInput.addEventListener("input", () => {
  colorEditing = true;
  applyDisplayColor(ledColorInput.value);
  scheduleSettings();
});

ledColorInput.addEventListener("change", () => {
  colorEditing = false;
  applyDisplayColor(ledColorInput.value);
  scheduleSettings();
});

invertBtn.addEventListener("click", () => {
  invert = !invert;
  invertBtn.classList.toggle("active", invert);
  scheduleSettings();
});

// --- Boards: live / show id / off (all boards at once) -----------------------

function applyBoardMode() {
  boardModeButtons.forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.boardMode === boardMode);
  });
  const banner = BOARD_MODE_BANNERS[boardMode];
  boardModeBanner.hidden = !banner;
  boardModeBanner.textContent = banner ?? "";
}

boardModeButtons.forEach((btn) => btn.addEventListener("click", async () => {
  boardMode = btn.dataset.boardMode;
  applyBoardMode();
  try {
    await postSettings({ board_mode: boardMode });
  } catch (err) {
    console.error("Board mode change failed:", err);
  }
}));
