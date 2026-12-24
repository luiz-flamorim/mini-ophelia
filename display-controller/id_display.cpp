#include "id_display.h"

#include "config.h"

namespace {

constexpr uint8_t DIGIT_W = 3;
constexpr uint8_t DIGIT_H = 5;
constexpr uint8_t DIGIT_GAP = 1;

static_assert(MODULE_COLS >= 2 * DIGIT_W + DIGIT_GAP && MODULE_ROWS >= DIGIT_H,
              "Module grid too small for two 3x5 digits");

// 3×5 font. One byte per row, bits 2..0 = left..right.
constexpr uint8_t FONT[10][DIGIT_H] = {
    {0b111, 0b101, 0b101, 0b101, 0b111},  // 0
    {0b010, 0b110, 0b010, 0b010, 0b111},  // 1
    {0b111, 0b001, 0b111, 0b100, 0b111},  // 2
    {0b111, 0b001, 0b111, 0b001, 0b111},  // 3
    {0b101, 0b101, 0b111, 0b001, 0b001},  // 4
    {0b111, 0b100, 0b111, 0b001, 0b111},  // 5
    {0b111, 0b100, 0b111, 0b101, 0b111},  // 6
    {0b111, 0b001, 0b010, 0b010, 0b010},  // 7
    {0b111, 0b101, 0b111, 0b101, 0b111},  // 8
    {0b111, 0b101, 0b111, 0b001, 0b111},  // 9
};

bool digitPixelOn(uint8_t digit, uint8_t row, uint8_t col) {
  return (FONT[digit][row] >> (DIGIT_W - 1 - col)) & 1;
}

}  // namespace

bool idPixelOn(uint8_t id, uint8_t row, uint8_t col) {
  id %= 100;
  const bool twoDigits = id >= 10;
  const uint8_t width = twoDigits ? 2 * DIGIT_W + DIGIT_GAP : DIGIT_W;
  const uint8_t left = (MODULE_COLS - width) / 2;
  const uint8_t top = (MODULE_ROWS - DIGIT_H) / 2;

  if (row < top || row >= top + DIGIT_H || col < left || col >= left + width) {
    return false;
  }
  const uint8_t r = row - top;
  const uint8_t c = col - left;

  if (!twoDigits) {
    return digitPixelOn(id, r, c);
  }
  if (c < DIGIT_W) {
    return digitPixelOn(id / 10, r, c);
  }
  if (c < DIGIT_W + DIGIT_GAP) {
    return false;
  }
  return digitPixelOn(id % 10, r, c - DIGIT_W - DIGIT_GAP);
}
