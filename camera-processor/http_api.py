"""HTTP: the debugger page and its API, plus the boards' HTTP fallback.

GET  /                      debugger page        /static/*  its files
GET  /api/config            layout + model (once, on page load)
GET  /api/state             live state (polled by the debugger)
GET  /api/stream            debugger video (MJPEG)
GET  /api/health            quick status
GET  /api/module/{id}       packed bits for one board (HTTP fallback; UDP is the default)
POST /api/settings          detection / LED / preview / board-mode settings
POST /api/probe             wiring probe and paint
"""

from __future__ import annotations

import json
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import config
import person
import probe
import udp_push
from shared import PREVIEW_MODES, connected_boards, frame_is_stale, normalise_color, notify_boards, state, unit

STATIC_DIR = Path(__file__).parent / "debugger_static"
BOUNDARY = b"--frame"
MODULE_PATH = re.compile(r"^/api/module/(\d+)$")
STREAM_WAIT_S = 0.5  # the video stream re-checks state.running at least this often
# LED colour, brightness and board mode travel in headers so the module payload
# stays pure bits (same byte contract as the original project).
COLOR_HEADER = "X-Display-Color"
BRIGHTNESS_HEADER = "X-Display-Brightness"  # 0–255 (slider 0–100%: the board maps it MIN_BRIGHTNESS → MAX_BRIGHTNESS on a log curve)
MODE_HEADER = "X-Display-Mode"  # live | id | off (udp_push.BOARD_MODES)


class BadRequest(ValueError):
    """A POST body value that can't be used → 400."""


def _is_int(value) -> bool:
    try:
        int(value)
    except (TypeError, ValueError):
        return False
    return True


def _unit_float(data: dict, key: str) -> float:
    """data[key] as a 0–1 float; BadRequest if it isn't a number."""
    try:
        return unit(data[key])
    except (TypeError, ValueError) as exc:
        raise BadRequest(key) from exc


def apply_settings(data: dict) -> None:
    """Apply a POST /api/settings body (lock held). Only the keys present change."""
    for key in ("confidence", "cell_coverage", "smoothing"):
        if key in data:
            setattr(state.settings, key, _unit_float(data, key))
    if "brightness" in data:
        state.display_brightness = _unit_float(data, "brightness")
    if isinstance(data.get("parts"), list):
        offered = person.available_parts(state.model_name)
        state.settings.parts = tuple(p for p in offered if p in data["parts"])
    if "show_skeleton" in data:
        state.settings.show_skeleton = bool(data["show_skeleton"])
    if "invert" in data:
        state.settings.invert = bool(data["invert"])
    if "display_color" in data:
        state.display_color = normalise_color(data["display_color"]) or state.display_color
    if "board_mode" in data:
        if not isinstance(data["board_mode"], str) or data["board_mode"] not in udp_push.BOARD_MODES:
            raise BadRequest("board_mode")
        state.board_mode = data["board_mode"]
    if data.get("preview_mode") in PREVIEW_MODES:
        state.preview_mode = data["preview_mode"]
        if state.preview_mode == "off" and not state.settings.show_skeleton:
            state.jpeg = b""


def config_payload() -> dict:
    return {
        "matrix_rows": config.INSTALL_ROWS,
        "matrix_cols": config.INSTALL_COLS,
        "tile_rows": config.TILE_ROWS,
        "tile_cols": config.TILE_COLS,
        "module_tiles_x": config.MODULE_TILES_X,
        "module_tiles_y": config.MODULE_TILES_Y,
        "tile_mirror_x": config.TILE_MIRROR_X,
        "module_rows": config.MODULE_ROWS,
        "module_cols": config.MODULE_COLS,
        "install_modules_x": config.INSTALL_MODULES_X,
        "install_modules_y": config.INSTALL_MODULES_Y,
        "module_count": config.MODULE_COUNT,
        "bytes_per_module": config.BYTES_PER_MODULE,
        "process_width": config.PROCESS_WIDTH,
        "process_height": config.PROCESS_HEIGHT,
        "cell_aspect_w": config.CELL_ASPECT_W,
        "cell_aspect_h": config.CELL_ASPECT_H,
        "module_cells": config.MODULE_CELLS,
        "display_color": state.display_color,
        "model": state.model_name,
        "parts_available": list(person.available_parts(state.model_name)),
    }


def state_payload() -> dict:
    """Live state for the debugger (lock held)."""
    return {
        "grid": state.grid.astype(int).tolist(),
        "fps": state.fps,
        "confidence": state.settings.confidence,
        "cell_coverage": state.settings.cell_coverage,
        "smoothing": state.settings.smoothing,
        "parts": list(state.settings.parts),
        "show_skeleton": state.settings.show_skeleton,
        "invert": state.settings.invert,
        "preview_mode": state.preview_mode,
        "model": state.model_name,
        "model_ready": state.model_ready,
        **probe.snapshot(),
        "probe_module": state.probe_module_id,
        "module_count": config.MODULE_COUNT,
        "display_color": state.display_color,
        "brightness": state.display_brightness,
        "board_mode": state.board_mode,
    }


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        pass

    # --- responses ---------------------------------------------------------

    def _path(self) -> str:
        return urlparse(self.path).path

    def _send_bytes(self, data: bytes, content_type: str, extra_headers: Optional[dict[str, str]] = None) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, payload: dict) -> None:
        self._send_bytes(json.dumps(payload).encode("utf-8"), "application/json")

    def _serve_file(self, path: Path) -> None:
        if not path.is_file():
            return self.send_error(HTTPStatus.NOT_FOUND)
        content_type, _ = mimetypes.guess_type(str(path))
        self._send_bytes(path.read_bytes(), content_type or "application/octet-stream")

    def _read_json(self) -> Optional[dict]:
        """The request's JSON object ({} if empty), or None if it's malformed."""
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length > 0 else b""
            data = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    # --- GET ---------------------------------------------------------------

    def do_GET(self) -> None:
        path = self._path()
        if path == "/":
            return self._serve_file(STATIC_DIR / "index.html")
        if path.startswith("/static/"):
            return self._serve_file(STATIC_DIR / path[len("/static/") :])
        if path == "/api/config":
            with state.lock:
                return self._send_json(config_payload())
        if path == "/api/state":
            with state.lock:
                payload = state_payload()
            payload["boards"] = connected_boards()
            return self._send_json(payload)
        if path == "/api/stream":
            return self._stream_mjpeg()
        if path == "/api/health":
            return self._send_health()
        match = MODULE_PATH.match(path)
        if match:
            return self._send_module(int(match.group(1)))
        self.send_error(HTTPStatus.NOT_FOUND)

    def _send_health(self) -> None:
        with state.lock:
            payload = {
                "ok": True,
                "fps": round(state.fps, 2),
                "frame_seq": state.frame_seq,
                "module_count": config.MODULE_COUNT,
                "bytes_per_module": config.BYTES_PER_MODULE,
                "model": state.model_name,
                "model_ready": state.model_ready,
            }
        payload["boards"] = connected_boards()
        self._send_json(payload)

    def _send_module(self, module_id: int) -> None:
        """HTTP fallback for boards with USE_UDP = false."""
        if module_id < 0 or module_id >= config.MODULE_COUNT:
            return self.send_error(HTTPStatus.NOT_FOUND)
        with state.lock:
            payload = None if frame_is_stale() else state.module_payloads.get(module_id)
            headers = {
                COLOR_HEADER: state.display_color.lstrip("#"),
                BRIGHTNESS_HEADER: str(round(state.display_brightness * 255)),
                MODE_HEADER: state.board_mode,
            }
        if payload is None:
            return self.send_error(HTTPStatus.SERVICE_UNAVAILABLE)
        self._send_bytes(payload, "application/octet-stream", headers)

    def _stream_mjpeg(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY.decode()}")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        last_seq = -1
        try:
            while state.running:
                # Sleep until the capture loop stores a new preview frame.
                with state.frame_ready:
                    state.frame_ready.wait_for(
                        lambda: state.frame_seq != last_seq or not state.running, timeout=STREAM_WAIT_S
                    )
                    jpeg, seq = state.jpeg, state.frame_seq
                if not jpeg or seq == last_seq:
                    continue
                last_seq = seq
                self.wfile.write(BOUNDARY + b"\r\n")
                self.wfile.write(b"Content-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(jpeg)}\r\n\r\n".encode())
                self.wfile.write(jpeg + b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # --- POST --------------------------------------------------------------

    def do_POST(self) -> None:
        path = self._path()
        data = self._read_json()
        if data is None:
            return self.send_error(HTTPStatus.BAD_REQUEST)

        if path == "/api/settings":
            try:
                with state.lock:
                    apply_settings(data)
            except BadRequest:
                return self.send_error(HTTPStatus.BAD_REQUEST)
            notify_boards()  # colour / brightness / mode reach the boards immediately
            return self._send_json({"ok": True})

        if path == "/api/probe":
            if not all(_is_int(data[key]) for key in ("module_id", "index") if key in data):
                return self.send_error(HTTPStatus.BAD_REQUEST)
            with state.lock:
                payload = probe.handle_request(data)
            return self._send_json({"ok": True, **payload})

        self.send_error(HTTPStatus.NOT_FOUND)
