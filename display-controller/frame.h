#pragma once

#include <Arduino.h>

#include "config.h"

// What the board shows, set from the debugger (all boards at once).
enum BoardMode : uint8_t {
  BOARD_LIVE = 0,     // the camera frame
  BOARD_SHOW_ID = 1,  // its own MODULE_ID as digits
  BOARD_OFF = 2,      // LEDs off; board stays connected
};

// One frame for this module, however it arrived (UDP push or HTTP poll).
struct Frame {
  uint8_t bits[BYTES_PER_MODULE];  // packed cells, MSB-first (same as the processor)
  uint32_t color;                  // 0xRRGGBB
  uint8_t level;                   // brightness 0–255 = the slider (log curve to MAX_BRIGHTNESS)
  uint8_t mode;                    // BoardMode
  uint16_t seq;                    // frame number (UDP only) — repeats on resends
  bool hasSeq;                     // false for HTTP frames
};
