#pragma once

#include <Arduino.h>

// Starts the LEDs: boot test, then the board's id for ID_SHOW_MS, then a
// background display task.
void displayBegin();
// Hand a new frame to the display task. If none arrives for NO_DATA_GRACE_MS,
// the matrix fades to dark over FADE_OUT_MS.
// level = brightness 0–255 as a fraction of MAX_BRIGHTNESS (sent by the processor).
// mode = BoardMode (live frame, show id, or LEDs off).
void displaySubmitFrame(const uint8_t* bytes, uint32_t color, uint8_t level, uint8_t mode);
