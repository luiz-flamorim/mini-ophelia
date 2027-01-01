# Mini Dig Ophelia

A miniature version of [Dig Ophelia](https://github.com/luiz-flamorim/dig-ophelia): a computational mirror that reduces the viewer to a fragmented binary silhouette and renders it on LED tiles.

The original runs on a Raspberry Pi, with ESP32 modules driving seven-segment LED tiles. This version keeps the same architecture, code layout and data contract. Each tile becomes the **8×8 RGB matrix** of a tiny ESP32-S3 board.

```text
 camera ──► camera-processor (Python/MediaPipe) ──UDP/WiFi──► display-controller (ESP32-S3)
            person segmentation → 8×8 grid                   says hello, receives its slice
            → 8 packed bits + colour + brightness           renders bits on the RGB matrix
```

Each board asks for its own slice of the frame, so the display is a distributed system, just like the original. Frames travel by **UDP push** (lowest lag); HTTP polling is kept as a fallback. See [How frames reach the board](#5-how-frames-reach-the-board).

---

## Vocabulary

| Term | Original | Mini |
|------|----------|------|
| **Tile** | 8×16 seven-segment digits (16 bytes) | **8×8 RGB matrix** (64 cells, **8 bytes**) |
| **Module** | 2 tiles, one ESP32 | **1 tile, one ESP32-S3 Matrix board** |
| **Install** | 12 modules in 2×6 | **1 module** (Phase 1), scaled later by adding boards |
| **Cell aspect** | 1:2 (portrait digits) | **1:1** (square LEDs) |

```text
┌─────┐
│ t0  │   ← 1 tile per module, 8 bytes
└─────┘
| Module #0 |
```

---

## Project structure

Each part has its own folder, as in the original.

```text
Mini Dig Ophelia/
├── platformio.ini            ← pioarduino project (points at display-controller/)
├── camera-processor/         ← Python: camera, processing, HTTP API, debugger
│   ├── config.py             ← THE config file: tile/module/install, camera, model, colour
│   ├── camera/               ← swappable camera sources (usb = webcam / Mac camera)
│   ├── person.py             ← person detector (MediaPipe: body parts, hands, skeleton)
│   ├── process.py            ← frame → person mask → binary grid, debugger previews
│   ├── models/               ← MediaPipe model files (.tflite / .task)
│   ├── packer.py             ← grid → bytes (MSB-first, tile-block order)
│   ├── modules.py            ← split install grid into per-module payloads
│   ├── frame_output.py       ← fixed-size payload check
│   ├── server.py             ← one process: start-up, flags, threads
│   ├── shared.py             ← state shared by the parts below (publish, current frame)
│   ├── capture.py            ← capture loop: camera → grid → boards, debugger preview
│   ├── probe.py              ← wiring probe and paint
│   ├── http_api.py           ← debugger page + API, HTTP fallback for boards
│   ├── netinfo.py            ← LAN address detection (skips VPNs)
│   ├── udp_push.py           ← UDP push: board registry + frame sender
│   ├── main.py               ← entry point (runs server.main)
│   ├── requirements.txt
│   └── debugger_static/      ← browser debugger (HTML/CSS, js/ = plain scripts, no build)
└── display-controller/       ← ESP32-S3 firmware (Arduino)
    ├── config.example.h      ← template, safe to commit
    ├── config.h              ← YOUR local copy with WiFi secrets (gitignored)
    ├── display-controller.ino ← main loop: UDP or HTTP, then the renderer
    ├── frame.h               ← one frame: bits, colour, brightness, seq
    ├── wifi_link.cpp/.h      ← WiFi connect + background reconnect
    ├── udp_client.cpp/.h     ← UDP push (default)
    ├── api_client.cpp/.h     ← HTTP polling (fallback)
    ├── stats.cpp/.h          ← link stats on the serial monitor
    ├── id_display.cpp/.h     ← board id as 3×5 digits (boot + "Show ID")
    └── display_renderer.cpp/.h ← bits → NeoPixel matrix, fade-out on signal loss
```

**Keep in sync:** `TILE_ROWS/COLS`, `MODULE_TILES_X/Y`, `TILE_MIRROR_X` and `TILE_CHAIN_BLOCK_ORDER` must match between `camera-processor/config.py` and `display-controller/config.h`.

---

## Phases

<details>
<summary>Phase 1: One tile, one board <b>(in progress)</b></summary>

- The Mac's own camera stands in for the Pi + USB webcam.
- ~~Background subtraction + threshold (as in the original)~~: replaced by **person segmentation** (MediaPipe, the same model family as ml5 `bodySegmentation`). It draws the person, not shadows, and needs no clean background. The old detector has been removed.
- Mask clean-up, then downsample to **8×8**.
- One ESP32-S3 Matrix board receives module 0 over WiFi (UDP push).
- The debugger is ported, with an **LED colour** picker. Lit cells are white by default.

</details>

<details>
<summary>Next</summary>

- Run on the Raspberry Pi 5 with the USB camera; a Pi Camera Module can be added later as a new camera source.
- More tiles: add boards and raise `INSTALL_MODULES_X/Y` in `config.py`. Give each board a unique `MODULE_ID` in its `config.h`.

</details>

---

## The board: ESP32-S3 Matrix

A mini ESP32-S3 board with an 8×8 RGB LED matrix on the front. It's a Waveshare ESP32-S3-Matrix style board, bought from AliExpress ("ESP32-S3 Matrix WIFI BT BLE 5 Mini Development Board").

| Spec | Value |
|------|-------|
| Chip | ESP32-S3FH4R2, dual-core Xtensa LX7 @ 240 MHz |
| Flash / PSRAM | **4 MB** flash, **2 MB** quad-SPI PSRAM |
| Wireless | 2.4 GHz WiFi (802.11 b/g/n) + Bluetooth LE 5. **No 5 GHz.** |
| USB | USB-C, wired to the S3's **native USB** (no USB-serial chip) |
| LED matrix | 8×8 **WS2812** RGB LEDs, data on **GPIO 14** |
| Colour order | RGB (`NEO_RGB`). Swap to `NEO_GRB` in `config.h` if red shows as green |

**Brightness warning:** the matrix sits right on the board and overheats at high brightness. The hard cap `MAX_BRIGHTNESS` (30) is in `config.h`. The debugger's Brightness slider (0–100%) goes from `MIN_BRIGHTNESS` (0.25 of an LED step) to that cap on a perceptual (log) curve, so equal moves look like equal changes. It starts at **2%** (`DISPLAY_BRIGHTNESS` in `config.py`). `BRIGHTNESS` (1 step) is the boot-test level; `DEFAULT_LEVEL` (≈2%) is used until the processor sends one.

**Below one LED step the board dithers:** the LEDs' lowest steady value is 1 of 255 per colour channel. To look dimmer, each LED switches between its two nearest values at 250 Hz and the eye sees the average (each LED is offset, so the total light stays steady). This also makes the signal-loss fade smooth down to dark. If it flickers, raise `MIN_BRIGHTNESS` to 1.0 or set `DITHER = false`. Mixed colours (e.g. `#406080`) keep their tint better at higher levels. The build fails if `BRIGHTNESS` exceeds the cap.

**pioarduino settings** (in `platformio.ini`):
- `board = esp32-s3-devkitc-1` is the generic S3 entry, adjusted to 4 MB flash with `default.csv` partitions.
- `board_build.arduino.memory_type = qio_qspi` with `-DBOARD_HAS_PSRAM` turns on the quad PSRAM.
- `-DARDUINO_USB_MODE=1 -DARDUINO_USB_CDC_ON_BOOT=1` sends `Serial` over native USB.

**Upload trouble?** Put the board into download mode: hold **BOOT**, tap **RESET**, release **BOOT**, then upload again.

---

# Camera processor (Mac or Raspberry Pi 5)

| Step | Command / check |
|------|-----------------|
| Setup | Python 3.11 venv in `.venv`, then `pip install -r camera-processor/requirements.txt` (see Install) |
| Run | `.venv/bin/python camera-processor/main.py` |
| Debugger | `http://<mac-ip>:8080` on any device on the same WiFi |
| Other camera | `--index 1` (or 2, …; `/dev/video0` on Linux) |
| Camera type | `--camera usb` (default; see [Camera sources](#camera-sources)) |
| Adjust | edit `camera-processor/config.py` |

<details>
<summary>Instructions</summary>

## 1. Install

The processor runs on **Python 3.11** (the Raspberry Pi OS Bookworm default). The versions in `requirements.txt` are pinned, so the Mac and the Pi run exactly the same packages (the pins also have builds for Python 3.12–3.13).

**Mac** (macOS ships Python 3.9, so use [uv](https://docs.astral.sh/uv/) to get 3.11; it keeps Python inside the project in `.python/`, gitignored). From the project root:

```bash
export UV_PYTHON_INSTALL_DIR="$PWD/.python"
uv venv --python 3.11 --python-preference only-managed .venv
uv pip install --python .venv/bin/python -r camera-processor/requirements.txt
```

**Raspberry Pi** (Python 3.11 built in):

```bash
python3 -m venv .venv
.venv/bin/pip install -r camera-processor/requirements.txt
```

### On a Raspberry Pi 5

The same code and packages run on a Pi 5 (tested target: 4 GB).

- **64-bit Raspberry Pi OS** (Bookworm recommended). MediaPipe has no 32-bit build.
- Install as above (Pi commands). Bookworm has Python 3.11; newer Pi OS (3.13) also works with these pins.
- **Camera:** a USB webcam works as-is (V4L2, MJPEG). Find it with `ls /dev/video*`, then `--index /dev/video0` if index 0 isn't it.
- **Cooling:** fit the Active Cooler; the models run the CPU continuously.
- **Memory:** the processor uses about 1–1.5 GB.
- **Speed:** slower than the Mac; measure the fps in the debugger. If it's low: turn the skeleton off (it's debugger-only), use `--model selfie`, or lower `MODEL_INPUT_WIDTH`.
- Set `PROCESSOR_HOST` in the board's `config.h` to the Pi's IP (`hostname -I`).
- If `import cv2` fails with `libGL.so.1` (Pi OS Lite): `sudo apt install libgl1`.

## 2. Run

```bash
.venv/bin/python camera-processor/main.py
```

- No background capture is needed. The model looks for people directly.
- The first run on macOS asks for **camera permission** for the app running Python (Terminal or VS Code). If it fails, go to System Settings → Privacy & Security → Camera.
- If macOS asks to **accept incoming connections** for Python, allow it. Otherwise the board can't reach the server (UDP 4210 and HTTP 8080).

Useful flags (defaults come from `config.py`):

```bash
.venv/bin/python camera-processor/main.py --index 1            # another camera
.venv/bin/python camera-processor/main.py --model pose        # people further than ~2 m
.venv/bin/python camera-processor/main.py --parts hands        # hands only
.venv/bin/python camera-processor/main.py --no-skeleton        # start with the skeleton off (on by default)
.venv/bin/python camera-processor/main.py --confidence 0.7     # stricter person mask
.venv/bin/python camera-processor/main.py --invert             # flip silhouette
.venv/bin/python camera-processor/main.py --no-morphology      # skip mask clean-up
.venv/bin/python camera-processor/main.py --color "#FF0000"    # starting LED colour
.venv/bin/python camera-processor/main.py --brightness 0.2     # starting LED level (0–1 = the slider)
```

## Person detection

`person.py` runs MediaPipe models on every frame. Together they give each pixel a 0–1 confidence that it belongs to the selected **parts**. Then `process.py` cuts that off at the confidence setting, cleans it up, and turns it into the grid.

### Parts (the "features")

Toggle these live in the debugger's **Detect** row, or set the default with `PERSON_PARTS` in `config.py`:

| Part | Source | Covers |
|---|---|---|
| Hair, Face, Skin, Clothes, Other | Selfie Multiclass segmenter | Skin = body skin: hands, arms, legs (not the face) |
| Hands | Hand Landmarker (21 points per hand) | A hand shape drawn from the points: filled palm and thick fingers, cut at the wrist |

- **Whole person:** all five segmenter parts (the default).
- **Hands only:** just Hands. Works even when the rest of you is out of frame. It needs to see a palm to start tracking.
- Mix freely, e.g. Face + Hands.

### Settings (`config.py`)

| Setting | What it does |
|---|---|
| `PERSON_MODEL` | `"multiclass"` (default): body parts, within **~2 m**. `"selfie"`: whole person only, fastest. `"pose"`: whole person, further away. With selfie or pose, the parts collapse to Person + Hands. |
| `PERSON_PARTS` | Default parts (see above). |
| `PERSON_CONFIDENCE` | Confidence cut-off (0–1). Only moves the edges of **uncertain** areas. A clearly visible person barely changes, because the model is almost always 0% or 100% sure. Use the confidence preview to see it. |
| `GRID_CELL_COVERAGE` | **Cell fill**: how much of a cell must be covered to light it. This changes the 8×8 picture the most (lower = fatter silhouette). |
| `PERSON_SMOOTHING` | Blends frames to calm flicker (0 = off, higher = steadier but laggier). Default 0.15: low lag. |
| `HAND_FINGER_WIDTH`, `MAX_HANDS` | Thickness of the drawn fingers; how many hands to track. |
| `SHOW_SKELETON` | Debug skeleton on at start (default `True`; also a debugger toggle). |
| `DEBUG_PREVIEW_MODE` | Debugger view at start: `"off"` (default: LED view, no camera), `"overlay"`, `"mask"`, `"confidence"`. |
| `MODEL_INPUT_WIDTH` | Frame width fed to the models (smaller = faster). |
| `CAMERA_REOPEN_AFTER_FAILS` | Failed camera reads in a row before the camera is closed and reopened (25 ≈ 1.25 s), e.g. after the USB camera is unplugged and plugged back. |
| `CAMERA_REOPEN_RETRY_S` | Wait after a failed reopen before trying again (1.0 s). |
| `CAMERA_STALE_S` | No new camera frame for this long (1 s) → frames stop going out, so the boards fade out instead of freezing on the last picture. Show ID, Off and the wiring probe keep working. |
| `MODEL_LOAD_TIMEOUT_S` | How long start-up waits for the models (30 s). |
| `PROBE_STEP_S` | Wiring probe on Auto: time per step (0.15 s). |
| `IDLE_SLEEP_S` | How often idle background loops check again (0.05 s). |

Confidence, Cell fill and Smoothing are also sliders in the debugger.

**Speed on the Mac:** whole person about 18 ms/frame. With the skeleton on (the default), about 43 ms/frame, so the processor runs at ~20–23 fps. Turn the skeleton off for full speed.

### Models

The model files live in `camera-processor/models/`. To download them again:

```bash
cd camera-processor/models
curl -LO https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite
curl -LO https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite
curl -LO https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task
curl -LO https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
```

**Note:** MediaPipe needs `opencv-contrib-python`. Don't also install `opencv-python`, because the two clash.

### Camera sources

The camera is a swappable module (`camera-processor/camera/`). Every source has the same small interface (`read`, `warmup`, `release`), so nothing else changes when the camera does.

| Source | Camera |
|---|---|
| `usb` (default) | USB webcam, or the Mac's built-in camera (OpenCV) |

Choose it with `CAMERA_SOURCE` in `config.py` or `--camera`. To add another (e.g. a Raspberry Pi Camera Module): write `camera/<name>.py` with a `Camera` class, add the name to `SOURCES` in `camera/__init__.py`, and set `CAMERA_SOURCE`. The steps are in `camera/__init__.py`.

## 3. Debugger

Open the address the server prints, e.g. `http://<processor-ip>:8080`. You can:

- see the **8×8 grid as the LEDs show it** (default "Off" view): no camera image, lit cells filled in the LED colour, the skeleton on top
- choose which **parts** to detect: Hair, Face, Skin, Clothes, Other, Hands
- toggle the **skeleton** (on by default): body points in blue, hand points in amber (debugger only, never sent to the board)
- pick a **preview**: Off (default, above), Overlay (live camera with the person mask, outlined at the confidence cut-off), Mask (black and white), Confidence (heatmap with the cut-off line)
- tune **Confidence**, **Cell fill** and **Smoothing**, and invert the mask
- set the **Brightness** (0–100%, up to `MAX_BRIGHTNESS`, log curve); it stays usable during the probe
- pick the **LED colour**; colour and brightness reach the boards within ~0.1 s
- see which **boards** are connected (status bar)
- control the **boards** (all at once): **Live** (camera frames), **Show ID** (each board shows its own `MODULE_ID` as digits), **Off** (LEDs off; boards stay connected and awake). A label over the grid shows when the boards aren't live
- run the **wiring probe**: cell, row or column, step by step or on auto
- **Paint** (in the wiring probe): draw on the grid with the mouse, or a finger on a phone. Press on a dark cell to paint, on a lit cell to erase, and drag. The drawing goes live to the board. **Clear** wipes it.

## 4. API

| Endpoint | Returns |
|----------|---------|
| `GET /api/module/{id}` | `BYTES_PER_MODULE` raw bytes (8), MSB-first. Headers `X-Display-Color: RRGGBB`, `X-Display-Brightness: 0–255`, `X-Display-Mode: live\|id\|off` (HTTP fallback) |
| `GET /api/health` | JSON: fps, model, payload size, connected boards |
| `GET /api/config` / `GET /api/state` | JSON for the debugger |
| `GET /api/stream` | debugger video (MJPEG) |
| `GET /` , `/static/*` | the debugger page and its files |
| `POST /api/settings` | `parts` (list), `confidence`, `cell_coverage`, `smoothing` (0–1), `show_skeleton`, `invert`, `preview_mode`, `display_color`, `brightness` (0–1), `board_mode` (`live`/`id`/`off`) |
| `POST /api/probe` | wiring probe: `enabled`, `auto`, `mode` (`cell`/`row`/`col`/`paint`), `step`, `index`, `module_id`, `paint` (grid of 0/1 rows), `clear` |
| UDP 4210 | frame push to boards, see below |

Unlike the original, colour and brightness travel outside the payload, so the payload stays exactly the same bits.

## 5. How frames reach the board

### The problem with polling

The first version polled over HTTP. Each poll opened a new TCP connection (the Python server speaks HTTP/1.0). On WiFi that took ~140 ms, so the board got ~5 frames/s, and the picture was ~250–300 ms behind. Frames also waited for the capture loop's sleep before they were published.

### UDP push (default)

1. **Hello.** The board sends a tiny `HELLO` packet to the Mac (UDP port **4210**) on boot and every 2 s.
2. **Register.** The processor remembers the board's address for its module id. It forgets a board after 10 s without a hello (e.g. it was unplugged).
3. **Push.** The moment a new frame is ready, the processor sends it to every registered board (to board port **4211**). No request, no connection: one 21-byte packet.
4. **Resend.** The latest frame is sent again every 0.1 s, even if it didn't change. A lost packet is fixed within 0.1 s, and the board's fade-out never starts while the server is alive.
5. **Newest wins.** The board checks for packets ~1000×/s, keeps only the newest, and hands it to the LED task.

```text
 board                                     Mac (camera-processor)
   │ ── HELLO "DOHL" v2 module ─────────────► :4210   (every 2 s)
   │ ◄──────────── FRAME "DOFR" … ─────────── on every new frame + every 0.1 s
```

The board sends hellos first, so the Mac never needs to know the board's IP. Since it replies to the hello's source address, this also works when the IP changes.

**HELLO** (board → Mac, 6 bytes)

| Byte | Field |
|---|---|
| 0–3 | `DOHL` |
| 4 | protocol version (2) |
| 5 | module id |

**FRAME** (Mac → board, 13 + `BYTES_PER_MODULE` bytes = 21)

| Byte | Field |
|---|---|
| 0–3 | `DOFR` |
| 4 | protocol version (2) |
| 5 | module id |
| 6–7 | frame number (big-endian, wraps). Same number = resend |
| 8–10 | LED colour R, G, B |
| 11 | brightness 0–255 (the slider; the board maps it to `MIN_BRIGHTNESS`–`MAX_BRIGHTNESS`) |
| 12 | board mode: 0 live, 1 show id, 2 LEDs off |
| 13… | payload: the same packed bits as `GET /api/module/{id}` |

The board drops anything with the wrong magic, version, module id or length.

**Settings:** `SERVER_UDP_PORT`, `UDP_RESEND_S`, `BOARD_TIMEOUT_S` in `config.py`. `USE_UDP`, `PROCESSOR_UDP_PORT`, `BOARD_UDP_PORT`, `HELLO_INTERVAL_MS` in `config.h`. Keep the two `4210`s in sync.

### HTTP polling (fallback)

Set `USE_UDP = false` in `config.h`. The board polls `GET /api/module/{MODULE_ID}` every `POLL_INTERVAL_MS` (20 ms) plus the request time. It's slower, but it's plain HTTP, so it's easy to inspect with `curl`. The HTTP API stays on either way.

### Checking the link

The serial monitor prints a line every 5 s (`STATS_INTERVAL_MS`):

```text
[stats] udp 24.8 fps | max gap 61 ms | dropped 0 | resends 2 | RSSI -54 dBm
```

- **fps:** new frames per second. It should be close to the processor's fps.
- **max gap:** the longest wait between new frames.
- **dropped:** frames lost on the way (missed frame numbers).
- **resends:** repeats of a frame already shown. These are normal when the picture is still.
- **RSSI:** WiFi signal. Above −67 dBm is good.

The debugger's status bar shows the boards the processor is pushing to.

**No frames over UDP?**
- The board's first line says `UDP: hello → <ip>:4210`. Check it's the Mac's LAN IP.
- The server prints `[udp] board for module 0 at …` when a hello arrives. If it never does, allow Python in the macOS firewall.
- A VPN on the Mac can block LAN traffic. Pause it or allow local network access.
- As a last resort, set `USE_UDP = false` (HTTP).

</details>

---

# Display controller (ESP32-S3)

| Step | Command / check |
|------|-----------------|
| Config | Copy `display-controller/config.example.h` → `config.h` |
| Network | `WIFI_SSID`, `WIFI_PASS`, `PROCESSOR_HOST` (Mac IP, same WiFi) |
| Layout | `MODULE_TILES_X/Y` match `config.py`; set `MODULE_ID` per board |
| Matrix | `PIN_MATRIX`, `MATRIX_COLOR_ORDER`, `MATRIX_SERPENTINE`, `MATRIX_FLIP_X/Y` |
| Signal loss | `NO_DATA_GRACE_MS`, `FADE_OUT_MS` (fade to dark when frames stop) |
| Build / Flash | pioarduino toolbar (open the project root in VS Code) |
| Verify | Serial monitor @ 115200: boot test, board id, WiFi connect, `[stats]` lines |

<details>
<summary>Instructions</summary>

## 1. Create config.h

```bash
cp display-controller/config.example.h display-controller/config.h
```

Edit `config.h`:

- **WiFi:** `WIFI_SSID`, `WIFI_PASS` (2.4 GHz network)
- **Processor address:** `PROCESSOR_HOST` is the Mac's IP (`ipconfig getifaddr en0`). UDP uses `PROCESSOR_UDP_PORT` (4210), HTTP uses `PROCESSOR_PORT` (8080).
- **Transport:** `USE_UDP = true` (push, default) or `false` (HTTP polling)
- **Module identity:** `MODULE_ID` must be unique per board once there are several modules
- **Matrix:** colour order, zig-zag wiring and flips (see the boot test below)
- **Brightness:** `MAX_BRIGHTNESS` is the hard cap, `MIN_BRIGHTNESS` the lowest lit level (below 1 step = dithered), `DITHER` on/off. `BRIGHTNESS` is the boot-test level, `DEFAULT_LEVEL` the level until the processor sends one
- **Boot test:** `RUN_BOOT_TEST` (on/off), `BOOT_WAVE_MS` (0.6 s per wave), `BOOT_WAVE_ROUNDS` (2), `ID_SHOW_MS` (5 s)

`config.h` is gitignored, so credentials stay local.

## 2. Build and flash

Open the project root in VS Code with pioarduino: **Build**, then **Upload**, then **Monitor** (115200).

## 3. Boot test

On boot each colour **floods the board as a circle growing from the centre**, over the previous colour, until the whole matrix has it: red, green, blue, then white (all three together). The whole sequence runs twice (about 5 s). Every LED and every colour channel lights up.

- The circle looks broken or jumps around → set `MATRIX_SERPENTINE = true`.
- The first wave is green, not red → swap `NEO_RGB` ↔ `NEO_GRB`.
- An LED stays dark in one colour → that channel of the LED is faulty.
- Orientation: the waves are round, so use the debugger's **wiring probe** (Cell mode, cell 0 = top-left). If it lights elsewhere → `MATRIX_FLIP_X` / `MATRIX_FLIP_Y`.

**Signal loss:** if no frame arrives for `NO_DATA_GRACE_MS` (1 s), the matrix fades to dark over `FADE_OUT_MS` (10 s). This happens when the server stops, WiFi drops, you stop serving, or the camera stops giving frames (the server then stops sending; see `CAMERA_STALE_S`). It lights up again as soon as frames return. The LEDs run on their own task, so the fade keeps going even while the network code is stuck.

**Board id:** after the test, the board shows its own `MODULE_ID` for `ID_SHOW_MS` (5 s) while WiFi connects: one centred digit for 0–9, two digits for 10–99 (3×5 pixel font). Check it matches the board's label. The debugger's **Show ID** button shows it again at any time.

Then the board says hello to the processor and shows frames as they arrive (see [How frames reach the board](#5-how-frames-reach-the-board)). If WiFi drops, it reconnects in the background; the LEDs fade meanwhile.

## 4. Sync check

```bash
curl -s "http://<processor-ip>:8080/api/health"
curl -s -D - "http://<processor-ip>:8080/api/module/0" -o /dev/null   # shows X-Display-Color
curl -s "http://<processor-ip>:8080/api/module/0" | xxd
```

Replace `<processor-ip>` with the Mac's (or Pi's) IP. The byte count must match `BYTES_PER_MODULE` in both `config.h` and `config.py` (8 for one tile). The UDP frame carries the same bytes. Watch the `[stats]` lines on the serial monitor for link quality.

**WiFi keeps failing?** Some mini S3 boards connect better at lower TX power. Set `WIFI_TX_POWER = WIFI_POWER_8_5dBm` in `config.h`.

</details>

---

# Usage

1. Start the camera processor on the Mac: `.venv/bin/python camera-processor/main.py`
2. Power the board (USB). It connects to WiFi and says hello; frames start within ~2 s.
3. Open the debugger at `http://<mac-ip>:8080` to tune it live.
