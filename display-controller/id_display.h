#pragma once

#include <Arduino.h>

// The board's id drawn as digits on the module grid (MODULE_ROWS × MODULE_COLS).
// 0–9: one 3×5 digit, centred. 10–99: two digits with a 1-pixel gap.
// True if the cell at (row, col) is part of the number.
bool idPixelOn(uint8_t id, uint8_t row, uint8_t col);
