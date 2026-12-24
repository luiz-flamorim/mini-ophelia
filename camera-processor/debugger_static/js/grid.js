// The matrix view: building the cells, sizing, LED colour, drawing each poll.

// gridCells[row][col] → cell element (built once; no DOM lookups per poll).
let gridCells = [];

function buildGrid() {
  gridDisplay.innerHTML = "";
  gridCells = [];
  // Every tile is the same fixed hardware size (tileRows x tileCols), tiled
  // uniformly across the whole install, so tile boundaries fall on simple
  // row/col modulo lines — no need to walk tile/module structure separately.
  // Small grids show each cell's stream index while probing (wiring checks).
  const showIndices = matrixCols <= 16;
  const fragment = document.createDocumentFragment();

  for (let row = 0; row < matrixRows; row++) {
    const atTileBottom = (row + 1) % tileRows === 0 && row !== matrixRows - 1;
    gridCells.push([]);

    for (let col = 0; col < matrixCols; col++) {
      const atTileRight = (col + 1) % tileCols === 0 && col !== matrixCols - 1;
      const cell = document.createElement("div");
      cell.className = "grid-cell";
      if (atTileRight) cell.classList.add("tile-edge-right");
      if (atTileBottom) cell.classList.add("tile-edge-bottom");
      cell.dataset.row = row;
      cell.dataset.col = col;
      cell.dataset.index = row * matrixCols + col;
      cell.dataset.showText = showIndices ? "1" : "";
      gridCells[row].push(cell);
      fragment.appendChild(cell);
    }
  }
  gridDisplay.appendChild(fragment);
}

// The CSS sizes the matrix to fit its panel (container query units);
// it only needs the grid shape and aspect ratio from here.
function setMatrixLayout(rows, cols) {
  const root = document.documentElement.style;
  root.setProperty("--matrix-rows", String(rows));
  root.setProperty("--matrix-cols", String(cols));
  root.setProperty("--cell-aspect-w", String(cellAspectW));
  root.setProperty("--cell-aspect-h", String(cellAspectH));
  root.setProperty("--matrix-ratio", String((cols * cellAspectW) / (rows * cellAspectH)));
}

// The matrix is RGB, so lit cells in the grid show the chosen LED colour.
function applyDisplayColor(color) {
  displayColor = color.toUpperCase();
  const root = document.documentElement.style;
  root.setProperty("--led-color", displayColor);
  // Keep cell index numbers readable on light or dark LED colours.
  const r = parseInt(displayColor.slice(1, 3), 16);
  const g = parseInt(displayColor.slice(3, 5), 16);
  const b = parseInt(displayColor.slice(5, 7), 16);
  const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  root.setProperty("--led-text", luminance > 0.55 ? "#111111" : "#e0e0e0");
  ledColorValue.textContent = displayColor;
  if (ledColorInput.value.toUpperCase() !== displayColor) {
    ledColorInput.value = displayColor.toLowerCase();
  }
}

function renderGrid(grid) {
  for (let row = 0; row < matrixRows; row++) {
    for (let col = 0; col < matrixCols; col++) {
      const cell = gridCells[row]?.[col];
      if (!cell) continue;
      const active = !!grid[row][col];
      cell.classList.toggle("active", active && !probeEnabled);
      cell.classList.toggle("probe-active", active && probeEnabled);
      if (cell.dataset.showText) {
        const text = probeEnabled && probeMode !== "paint" ? cell.dataset.index : "";
        if (cell.textContent !== text) cell.textContent = text;
      }
    }
  }
}
