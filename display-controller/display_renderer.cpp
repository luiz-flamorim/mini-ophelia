#include "display_renderer.h"

#include <Adafruit_NeoPixel.h>
#include <math.h>
#include <string.h>

#include "config.h"
#include "frame.h"
#include "id_display.h"

namespace {

constexpr uint16_t CELLS_PER_TILE = TILE_ROWS * TILE_COLS;
constexpr uint8_t TILES_PER_MODULE = MODULE_TILES_X * MODULE_TILES_Y;
// Tiles are chained on one data pin: tile 0's LEDs, then tile 1's, …
constexpr uint16_t NUM_LEDS = MODULE_CELLS;

static_assert(BRIGHTNESS <= MAX_BRIGHTNESS, "BRIGHTNESS exceeds MAX_BRIGHTNESS — the board overheats");
static_assert(NUM_LEDS == TILES_PER_MODULE * CELLS_PER_TILE, "LED count must match tile count × cells per tile");

Adafruit_NeoPixel matrix(NUM_LEDS, PIN_MATRIX, MATRIX_COLOR_ORDER + NEO_KHZ800);

// Physical LED index of one cell inside one tile (handles flips + zig-zag wiring).
uint16_t ledInTile(uint8_t rowInTile, uint8_t colInTile) {
  uint8_t row = MATRIX_FLIP_Y ? (TILE_ROWS - 1 - rowInTile) : rowInTile;
  uint8_t col = MATRIX_FLIP_X ? (TILE_COLS - 1 - colInTile) : colInTile;
  if (MATRIX_SERPENTINE && (row % 2 == 1)) {
    col = TILE_COLS - 1 - col;
  }
  return static_cast<uint16_t>(row) * TILE_COLS + col;
}

// LED index of a cell on the module grid (row, col as in the debugger),
// using the same tile order as the processor's packer.
uint16_t ledAt(uint8_t row, uint8_t col) {
  uint8_t tileX = col / TILE_COLS;
  if (TILE_MIRROR_X) {
    tileX = MODULE_TILES_X - 1 - tileX;
  }
  const uint8_t tileIndex = (row / TILE_ROWS) * MODULE_TILES_X + tileX;
  return static_cast<uint16_t>(tileIndex) * CELLS_PER_TILE + ledInTile(row % TILE_ROWS, col % TILE_COLS);
}

// Map stream index (wire bit order, same as the processor's packer) to an LED index.
uint16_t streamIndexToLed(uint16_t streamIndex) {
  if (!TILE_CHAIN_BLOCK_ORDER) {
    // Row-major across the whole module = the module grid itself.
    return ledAt(streamIndex / MODULE_COLS, streamIndex % MODULE_COLS);
  }
  // Each tile is a contiguous block on the chain.
  const uint8_t tileIndex = streamIndex / CELLS_PER_TILE;
  const uint16_t inTile = streamIndex % CELLS_PER_TILE;
  return static_cast<uint16_t>(tileIndex) * CELLS_PER_TILE + ledInTile(inTile / TILE_COLS, inTile % TILE_COLS);
}

uint32_t scaledColor(uint32_t color, float level) {
  const uint8_t r = static_cast<uint8_t>(((color >> 16) & 0xFF) * level + 0.5f);
  const uint8_t g = static_cast<uint8_t>(((color >> 8) & 0xFF) * level + 0.5f);
  const uint8_t b = static_cast<uint8_t>((color & 0xFF) * level + 0.5f);
  return matrix.Color(r, g, b);
}

// Boot test: each colour floods out from the centre of the module as a growing
// disc, over the previous colour, until the whole board has it — red, green,
// blue, then white — repeated BOOT_WAVE_ROUNDS times.
// Shows that every LED and every colour channel works.
constexpr float WAVE_EDGE = 1.2f;  // soft edge of the disc, in cells
constexpr uint32_t WAVE_FRAME_MS = 20;

uint8_t mixChannel(uint32_t from, uint32_t to, uint8_t shift, float t) {
  const float a = (from >> shift) & 0xFF;
  const float b = (to >> shift) & 0xFF;
  return static_cast<uint8_t>(a + (b - a) * t + 0.5f);
}

// t = 0 → from, t = 1 → to.
uint32_t mixColor(uint32_t from, uint32_t to, float t) {
  return matrix.Color(mixChannel(from, to, 16, t), mixChannel(from, to, 8, t), mixChannel(from, to, 0, t));
}

void showWaveDisc(uint32_t color, uint32_t behind, float radius) {
  const float centreRow = (MODULE_ROWS - 1) / 2.0f;
  const float centreCol = (MODULE_COLS - 1) / 2.0f;
  for (uint8_t row = 0; row < MODULE_ROWS; row++) {
    for (uint8_t col = 0; col < MODULE_COLS; col++) {
      const float distance = hypotf(row - centreRow, col - centreCol);
      const float inside = constrain((radius - distance) / WAVE_EDGE + 0.5f, 0.0f, 1.0f);
      matrix.setPixelColor(ledAt(row, col), mixColor(behind, color, inside));
    }
  }
  matrix.show();
}

void bootWaveTest() {
  const uint32_t colors[] = {0xFF0000, 0x00FF00, 0x0000FF, 0xFFFFFF};
  const float centreToCorner = hypotf((MODULE_ROWS - 1) / 2.0f, (MODULE_COLS - 1) / 2.0f);
  // The disc starts at the centre and ends past the corners (board fully filled).
  const float travel = centreToCorner + WAVE_EDGE;
  uint32_t behind = 0;  // starts dark

  for (uint8_t round = 0; round < BOOT_WAVE_ROUNDS; round++) {
    for (const uint32_t color : colors) {
      for (uint32_t t = 0; t <= BOOT_WAVE_MS; t += WAVE_FRAME_MS) {
        showWaveDisc(color, behind, travel * t / BOOT_WAVE_MS);
        delay(WAVE_FRAME_MS);
      }
      behind = color;
    }
  }
  matrix.clear();
  matrix.show();
}

// --- Shared between the network loop (writer) and the display task (reader) ---
portMUX_TYPE frameMux = portMUX_INITIALIZER_UNLOCKED;
uint8_t sharedFrame[BYTES_PER_MODULE] = {0};
uint32_t sharedColor = DEFAULT_COLOR;
uint8_t sharedLevel = DEFAULT_LEVEL;  // 0–255 fraction of MAX_BRIGHTNESS
uint8_t sharedMode = BOARD_LIVE;
uint32_t sharedFrameMs = 0;     // millis() of the last frame received
uint32_t sharedVersion = 0;     // bumps on every new frame
bool sharedHasFrame = false;

constexpr uint32_t DISPLAY_TICK_MS = 20;  // 50 Hz — smooth fade
uint32_t bootIdUntilMs = 0;  // the id shows on boot until this time

// 1.0 while data is fresh; then fades to 0 over FADE_OUT_MS. Quadratic curve
// so the dimming looks even to the eye (LED brightness is perceived non-linearly).
float fadeLevel(uint32_t sinceLastFrameMs) {
  if (sinceLastFrameMs <= NO_DATA_GRACE_MS) {
    return 1.0f;
  }
  const uint32_t fading = sinceLastFrameMs - NO_DATA_GRACE_MS;
  if (fading >= FADE_OUT_MS) {
    return 0.0f;
  }
  const float remaining = 1.0f - static_cast<float>(fading) / FADE_OUT_MS;
  return remaining * remaining;
}

// Processor level (0–255) → NeoPixel brightness, never above MAX_BRIGHTNESS.
uint8_t ledBrightness(uint8_t level) {
  return static_cast<uint8_t>((static_cast<uint16_t>(MAX_BRIGHTNESS) * level + 127) / 255);
}

void renderId(uint32_t color, float level) {
  const uint32_t on = scaledColor(color, level);
  for (uint8_t row = 0; row < MODULE_ROWS; row++) {
    for (uint8_t col = 0; col < MODULE_COLS; col++) {
      matrix.setPixelColor(ledAt(row, col), idPixelOn(MODULE_ID, row, col) ? on : 0);
    }
  }
  matrix.show();
}

void renderFrame(const uint8_t* bytes, uint32_t color, float level) {
  const uint32_t on = scaledColor(color, level);

  for (uint16_t streamIndex = 0; streamIndex < MODULE_CELLS; streamIndex++) {
    const uint16_t byteIndex = streamIndex / 8;
    const uint8_t bit = 7 - (streamIndex % 8);
    const bool isActive = (bytes[byteIndex] >> bit) & 1;
    matrix.setPixelColor(streamIndexToLed(streamIndex), isActive ? on : 0);
  }
  matrix.show();
}

// Owns the LEDs. Runs independently of WiFi/HTTP, so the matrix keeps
// updating (and fades out) even while the network code is blocked.
void displayTask(void*) {
  uint8_t frame[BYTES_PER_MODULE];
  uint32_t renderedVersion = UINT32_MAX;
  float renderedLevel = -1.0f;
  uint8_t renderedBrightness = 0xFF;
  uint8_t renderedMode = 0xFF;
  bool wasFading = false;

  for (;;) {
    uint32_t color;
    uint8_t brightnessLevel;
    uint8_t mode;
    uint32_t frameMs;
    uint32_t version;
    bool hasFrame;

    portENTER_CRITICAL(&frameMux);
    memcpy(frame, sharedFrame, sizeof(frame));
    color = sharedColor;
    brightnessLevel = sharedLevel;
    mode = sharedMode;
    frameMs = sharedFrameMs;
    version = sharedVersion;
    hasFrame = sharedHasFrame;
    portEXIT_CRITICAL(&frameMux);

    float level = hasFrame ? fadeLevel(millis() - frameMs) : 0.0f;
    // Boot: show the id (full level) until bootIdUntilMs, whatever arrives.
    if (static_cast<int32_t>(bootIdUntilMs - millis()) > 0) {
      mode = BOARD_SHOW_ID;
      level = 1.0f;
    }

    const bool fading = hasFrame && level < 1.0f;
    if (fading != wasFading) {
      Serial.println(fading ? "No data — fading out" : "Data restored");
      wasFading = fading;
    }

    const uint8_t brightness = ledBrightness(brightnessLevel);
    if (brightness != renderedBrightness) {
      matrix.setBrightness(brightness);
    }

    if (mode != renderedMode) {
      Serial.println(mode == BOARD_SHOW_ID ? "Board: showing id" : mode == BOARD_OFF ? "Board: LEDs off" : "Board: live");
    }

    // Only push to the LEDs when something visible changed.
    if (version != renderedVersion || level != renderedLevel || brightness != renderedBrightness ||
        mode != renderedMode) {
      if (mode == BOARD_SHOW_ID) {
        renderId(color, level);
      } else if (mode == BOARD_OFF) {
        matrix.clear();
        matrix.show();
      } else {
        renderFrame(frame, color, level);
      }
      renderedVersion = version;
      renderedLevel = level;
      renderedBrightness = brightness;
      renderedMode = mode;
    }

    vTaskDelay(pdMS_TO_TICKS(DISPLAY_TICK_MS));
  }
}

}  // namespace

void displayBegin() {
  matrix.begin();
  matrix.setBrightness(BRIGHTNESS);
  matrix.clear();
  matrix.show();

  if (RUN_BOOT_TEST) {
    bootWaveTest();
  }
  // The id shows while WiFi connects (the task draws it).
  bootIdUntilMs = millis() + ID_SHOW_MS;

  // Same core as loop(); WiFi runs on the other core.
  xTaskCreatePinnedToCore(displayTask, "display", 4096, nullptr, 2, nullptr, 1);
}

void displaySubmitFrame(const uint8_t* bytes, uint32_t color, uint8_t level, uint8_t mode) {
  portENTER_CRITICAL(&frameMux);
  memcpy(sharedFrame, bytes, BYTES_PER_MODULE);
  sharedColor = color;
  sharedLevel = level;
  sharedMode = mode <= BOARD_OFF ? mode : BOARD_LIVE;
  sharedFrameMs = millis();
  sharedVersion++;
  sharedHasFrame = true;
  portEXIT_CRITICAL(&frameMux);
}
