#pragma once

#include <Arduino.h>
#include <WiFi.h>

// Copy this file to config.h and fill in your WiFi credentials + processor IP.
// config.h is gitignored — secrets stay local. Never put real credentials here.
// Keep TILE_* / MODULE_TILES_* / TILE_MIRROR_X / TILE_CHAIN_BLOCK_ORDER and
// PROCESSOR_UDP_PORT (= SERVER_UDP_PORT) in sync with camera-processor/config.py.

// --- Tile (fixed — matches camera-processor TILE_ROWS / TILE_COLS) ---
// Mini tile = the board's 8×8 RGB matrix.
constexpr uint8_t TILE_ROWS = 8;
constexpr uint8_t TILE_COLS = 8;

// --- Tiles per module (Phase 1 mini: 1×1) ---
constexpr uint8_t MODULE_TILES_X = 1;
constexpr uint8_t MODULE_TILES_Y = 1;

// --- Derived module grid (this ESP32 drives one module) ---
constexpr uint8_t MODULE_ROWS = TILE_ROWS * MODULE_TILES_Y;
constexpr uint8_t MODULE_COLS = TILE_COLS * MODULE_TILES_X;
constexpr uint16_t MODULE_CELLS = MODULE_ROWS * MODULE_COLS;
constexpr uint16_t BYTES_PER_MODULE = (MODULE_CELLS + 7) / 8;

// --- This board's module (its slice of the install; layout is config.py INSTALL_MODULES_*) ---
// Unique per board. Shown as digits on boot and by the debugger's "Show ID".
constexpr uint8_t MODULE_ID = 0;

// --- Network ---
// ESP32-S3 only supports 2.4 GHz WiFi.
constexpr const char* WIFI_SSID = "YOUR_WIFI_SSID";
constexpr const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
// IP of the machine running camera-processor (for now the Mac; later maybe a Pi).
constexpr const char* PROCESSOR_HOST = "192.168.1.100";
constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;

// --- How frames arrive (see README "How frames reach the board") ---
// true  = UDP push (default): the board says hello, the processor sends every
//         frame the moment it's ready. Lowest latency.
// false = HTTP polling (fallback): the board asks GET /api/module/{MODULE_ID}.
constexpr bool USE_UDP = true;
// UDP — keep PROCESSOR_UDP_PORT in sync with SERVER_UDP_PORT in config.py.
constexpr uint16_t PROCESSOR_UDP_PORT = 4210;
constexpr uint16_t BOARD_UDP_PORT = 4211;
constexpr uint32_t HELLO_INTERVAL_MS = 2000;  // processor forgets boards silent for 10 s
// HTTP fallback
constexpr uint16_t PROCESSOR_PORT = 8080;
constexpr uint32_t POLL_INTERVAL_MS = 20;     // pause between polls
constexpr uint16_t HTTP_TIMEOUT_MS = 500;

// Link stats on the serial monitor (fps, biggest gap, dropped frames, RSSI).
constexpr uint32_t STATS_INTERVAL_MS = 5000;
// Max TX power, as in the original. Some mini S3 boards with chip antennas connect
// more reliably at lower power — try WIFI_POWER_8_5dBm if WiFi keeps failing.
constexpr wifi_power_t WIFI_TX_POWER = WIFI_POWER_19_5dBm;

// --- LED matrix hardware (WS2812 8×8 on the ESP32-S3 Matrix board) ---
constexpr uint8_t PIN_MATRIX = 14;
// Colour order of the LEDs. If red shows as green, swap NEO_RGB ↔ NEO_GRB.
#define MATRIX_COLOR_ORDER NEO_RGB
// true = rows zig-zag (odd rows run right→left). Check with the boot test.
constexpr bool MATRIX_SERPENTINE = false;
// Flip the picture if the board is mounted rotated/mirrored.
constexpr bool MATRIX_FLIP_X = false;
constexpr bool MATRIX_FLIP_Y = false;

// --- Brightness ---
// In LED steps: 1 step = the LEDs' own lowest value, 255 = full.
// The board overheats at high brightness. MAX_BRIGHTNESS is a hard cap: the
// debugger's Brightness slider (0–100%) goes from MIN_BRIGHTNESS to it, on a
// perceptual (log) curve, so equal slider moves look like equal changes.
constexpr uint8_t MAX_BRIGHTNESS = 30;
// Lowest lit level. Below 1 step the board dithers: each LED switches between
// its two nearest values fast, and the eye sees the average (dimmer than the
// LEDs can show steadily). If it flickers, raise this to 1.0 or set DITHER false.
constexpr float MIN_BRIGHTNESS = 0.25f;
constexpr bool DITHER = true;
// Boot test level, in LED steps.
constexpr uint8_t BRIGHTNESS = 1;
// Level (0–255 = slider 0–100%) used until the processor sends one; ≈2%, the debugger default.
constexpr uint8_t DEFAULT_LEVEL = 5;

// --- Signal loss ---
// No frame for NO_DATA_GRACE_MS (server down, WiFi lost, stopped serving) →
// the matrix fades to dark over FADE_OUT_MS instead of freezing on the last frame.
constexpr uint32_t NO_DATA_GRACE_MS = 1000;
constexpr uint32_t FADE_OUT_MS = 10000;

// --- Colour used until the processor sends one (X-Display-Color header) ---
constexpr uint32_t DEFAULT_COLOR = 0xFFFFFF;  // white

// --- Daisy chain: true = each tile is a contiguous block (tile 0 rows 0–7, then tile 1, …) ---
constexpr bool TILE_CHAIN_BLOCK_ORDER = true;

// --- Tile order: true = chain tile 0 is the rightmost tile (match config.py TILE_MIRROR_X) ---
constexpr bool TILE_MIRROR_X = false;

// --- Startup ---
// Boot test on/off (waves below, then the board id).
constexpr bool RUN_BOOT_TEST = true;
// Boot test: each colour floods the board as a disc growing from the centre —
// red, green, blue, then white (RGB) — the whole sequence BOOT_WAVE_ROUNDS times.
constexpr uint32_t BOOT_WAVE_MS = 600;   // one wave, centre → corners
constexpr uint8_t BOOT_WAVE_ROUNDS = 2;
// After the boot test the board shows its MODULE_ID as digits (0–99) for this long.
// The debugger's "Show ID" button shows it again at any time.
constexpr uint32_t ID_SHOW_MS = 5000;
