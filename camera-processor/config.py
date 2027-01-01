"""Shared configuration for the Mini Dig Ophelia camera processor.

This is the one file to edit when adjusting the system. Keep the tile/module
knobs in sync with display-controller/config.h.
"""

# --- Tile (fixed hardware unit — keep in sync with ESP32 TILE_ROWS / TILE_COLS) ---
# Mini tile = the board's 8×8 RGB matrix.
TILE_ROWS = 8
TILE_COLS = 8

# --- Tiles per module (one ESP32) — set to match physical wiring ---
MODULE_TILES_X = 1
MODULE_TILES_Y = 1

# --- Module layout in the install ---
# Phase 1 (mini): one module, one tile. Scale by adding modules (more boards).
INSTALL_MODULES_X = 1
INSTALL_MODULES_Y = 1

# --- Daisy chain (keep in sync with ESP32 TILE_CHAIN_BLOCK_ORDER) ---
# True: stream bytes tile-by-tile (tile 0 rows 0–7, then tile 1, …).
TILE_CHAIN_BLOCK_ORDER = True

# --- Tile order vs camera/debugger grid (keep in sync with ESP32 TILE_MIRROR_X) ---
# True: chain tile 0 is the rightmost column of tiles. No effect with one tile.
TILE_MIRROR_X = False

# Cell shape. Mini matrix LEDs are square (the original 7-segment digits were 1:2).
# Keep in sync with debugger_static (it reads this from /api/config).
CELL_ASPECT_W = 1
CELL_ASPECT_H = 1

# --- Derived layout (recomputed by recompute_layout()) ---
MODULE_ROWS = 0
MODULE_COLS = 0
MODULE_CELLS = 0
BYTES_PER_MODULE = 0
INSTALL_ROWS = 0
INSTALL_COLS = 0
MODULE_COUNT = 0

# Debugger / API aliases (full install grid)
MATRIX_ROWS = 0
MATRIX_COLS = 0

# Processing resolution (recomputed — aspect matches debugger cells)
PROCESS_BASE_WIDTH = 160
PROCESS_WIDTH = 0
PROCESS_HEIGHT = 0
# Debugger video is larger than the processing size so the camera image is readable.
DEBUG_PREVIEW_BASE_WIDTH = 480
DEBUG_PREVIEW_WIDTH = 0
DEBUG_PREVIEW_HEIGHT = 0


def recompute_layout() -> None:
    """Recompute derived constants after changing tile/module/install knobs."""
    global MODULE_ROWS, MODULE_COLS, MODULE_CELLS, BYTES_PER_MODULE
    global INSTALL_ROWS, INSTALL_COLS, MODULE_COUNT
    global MATRIX_ROWS, MATRIX_COLS
    global PROCESS_WIDTH, PROCESS_HEIGHT, DEBUG_PREVIEW_WIDTH, DEBUG_PREVIEW_HEIGHT

    MODULE_ROWS = TILE_ROWS * MODULE_TILES_Y
    MODULE_COLS = TILE_COLS * MODULE_TILES_X
    MODULE_CELLS = MODULE_ROWS * MODULE_COLS
    BYTES_PER_MODULE = (MODULE_CELLS + 7) // 8

    INSTALL_ROWS = MODULE_ROWS * INSTALL_MODULES_Y
    INSTALL_COLS = MODULE_COLS * INSTALL_MODULES_X
    MODULE_COUNT = INSTALL_MODULES_X * INSTALL_MODULES_Y

    MATRIX_ROWS = INSTALL_ROWS
    MATRIX_COLS = INSTALL_COLS

    PROCESS_WIDTH = PROCESS_BASE_WIDTH
    PROCESS_HEIGHT = max(
        1,
        round(
            PROCESS_BASE_WIDTH
            * INSTALL_ROWS
            * CELL_ASPECT_H
            / (INSTALL_COLS * CELL_ASPECT_W)
        ),
    )
    DEBUG_PREVIEW_WIDTH = DEBUG_PREVIEW_BASE_WIDTH
    DEBUG_PREVIEW_HEIGHT = max(
        1, round(DEBUG_PREVIEW_BASE_WIDTH * PROCESS_HEIGHT / PROCESS_WIDTH)
    )


recompute_layout()

# --- Camera ---
# Which camera source (camera/ package, swappable):
#   "usb" = USB webcam, or the Mac's built-in camera (OpenCV)
# Future sources (e.g. a Pi Camera Module) are added in camera/ — see its __init__.py.
CAMERA_SOURCE = "usb"
# usb: camera number — 0 = Mac built-in; try 1, 2… for others. On Linux / Raspberry
# Pi a /dev/video* path also works (e.g. "/dev/video0").
CAMERA_INDEX = 0
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
CAMERA_FPS_REQUEST = 30
CAMERA_WARMUP_FRAMES = 10

# Auto-exposure (AGC) — set False to lock exposure (steadier image under changing light).
# Only applied on Linux (V4L2); macOS cameras ignore it.
CAMERA_AUTO_EXPOSURE = True   # True = let camera manage; False = lock to CAMERA_EXPOSURE
CAMERA_EXPOSURE = -6          # V4L2 exposure value used when CAMERA_AUTO_EXPOSURE is False

TARGET_FPS = 25

# Camera trouble (e.g. the USB camera unplugged): after this many failed reads
# in a row the camera is closed and opened again.
CAMERA_REOPEN_AFTER_FAILS = 25   # ≈1.25 s
CAMERA_REOPEN_RETRY_S = 1.0      # wait after a failed reopen before trying again
# No new camera frame for this long → stop sending frames, so the boards fade
# out (their signal-loss fade) instead of freezing on the last picture.
CAMERA_STALE_S = 1.0
# How long the server waits for the models to load at start.
MODEL_LOAD_TIMEOUT_S = 30

# Wiring probe on Auto: time per step.
PROBE_STEP_S = 0.15
# Background loops (capture while probing, probe auto-step, start-up wait)
# check again after this long when there is nothing to do.
IDLE_SLEEP_S = 0.05

# --- Person detection (MediaPipe — same model family as ml5) ---
# Main model, picked by viewer distance (all live-switchable parts need "multiclass"):
#   "multiclass" — Selfie Multiclass. Splits the person into parts. ≤ ~2 m. Default.
#   "selfie"     — Selfie Segmenter. Whole person only, fastest. ≤ ~2 m.
#   "pose"       — Pose Landmarker (lite). Whole person, works further away.
PERSON_MODEL = "multiclass"
PERSON_MODEL_PATHS = {  # relative to camera-processor/
    "multiclass": "models/selfie_multiclass_256x256.tflite",
    "selfie": "models/selfie_segmenter.tflite",
    "pose": "models/pose_landmarker_lite.task",
    "hands": "models/hand_landmarker.task",
}

# Which parts to draw (the "features"). Toggle live in the debugger.
#   multiclass parts: "hair", "face", "skin" (hands/arms/legs), "clothes", "other"
#   any model:        "hands" — hand shapes drawn from Hand Landmarker points
# All five multiclass parts = the whole person. ["hands"] alone = hands only.
# (With "selfie"/"pose", any multiclass part just means "whole person".)
PERSON_PARTS = ["hair", "face", "skin", "clothes", "hands"]

# A pixel counts as "person" when the model's confidence ≥ this (0.0–1.0).
# Mostly moves the edges of uncertain areas — the model is usually very sure.
PERSON_CONFIDENCE = 0.5
# Blend each new confidence map with the previous one to reduce flicker.
# 0.0 = off (raw model), closer to 1.0 = smoother but laggier.
PERSON_SMOOTHING = 0.15
# Model input width in px (frame is resized before inference — smaller = faster).
# The segmenters work at 256 internally.
MODEL_INPUT_WIDTH = 256
# Pose model / skeleton: how many people to track at once.
PERSON_MAX_POSES = 3

# --- Hands (Hand Landmarker) ---
MAX_HANDS = 2
# Finger thickness of the drawn hand shape, as a fraction of hand size
# (wrist → middle knuckle). Bigger = chunkier fingers on the grid.
HAND_FINGER_WIDTH = 0.35

# --- Debug skeleton (debugger only — never sent to the boards) ---
# Draws Pose Landmarker body points + hand points on the debugger video.
# Toggle live in the debugger. Adds a model run per frame while on.
SHOW_SKELETON = True

# Debugger preview at start: "off" (default) = no camera image, lit cells
# filled in the LED colour (what the matrix shows) + the skeleton if on.
# Also "overlay" (camera + mask), "mask", "confidence". Buttons switch it live.
DEBUG_PREVIEW_MODE = "off"
SKELETON_MIN_VISIBILITY = 0.5  # hide body points the model isn't sure about

# Hide MediaPipe's native INFO/WARNING lines while models load (False to debug).
QUIET_MODEL_LOGS = True

# --- Mask → grid ---
INVERT_DETECTION = False
MIRROR_HORIZONTAL = True
# Fraction of a cell that must be covered by the person mask to light it (0.0–1.0).
# Lower = fatter silhouette, higher = thinner.
GRID_CELL_COVERAGE = 0.35

MORPHOLOGY_ENABLED = True
MORPH_KERNEL_SIZE = 3
MORPH_OPEN = False
MORPH_CLOSE = True
MIN_CONTOUR_AREA = 50

# --- Display colour (mini only — RGB matrix) ---
# Hex RGB sent to the boards in every UDP frame (and X-Display-Color over HTTP).
# Changeable live from the debugger. Brightness is capped on the board (config.h).
DISPLAY_COLOR = "#FFFFFF"
# LED brightness 0.0–1.0 (the debugger slider). The board maps it from its
# MIN_BRIGHTNESS to MAX_BRIGHTNESS (config.h) on a log curve.
# The board's cap always wins, so this can't overheat it. Live slider in the debugger.
DISPLAY_BRIGHTNESS = 0.02

# --- Server (ESP32 API + debugger in one process) ---
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 8080

# --- UDP push to the boards (see udp_push.py / README "How frames reach the board") ---
# Boards say hello on this port; frames go back to them the moment they're ready.
# Keep in sync with PROCESSOR_UDP_PORT in display-controller/config.h.
SERVER_UDP_PORT = 4210
# Re-send the latest frame this often even if nothing changed, so a lost packet is
# replaced quickly and a still scene never looks like "no data" to the board.
UDP_RESEND_S = 0.1
# Forget a board that hasn't said hello for this long.
BOARD_TIMEOUT_S = 10

DEBUG_JPEG_QUALITY = 60  # debugger video quality (higher = sharper, more bandwidth)
