"""State shared by the capture loop, the wiring probe, the HTTP API and the UDP pusher.

Everything in `state` is guarded by `state.lock`. Functions marked "lock held"
must be called inside `with state.lock:`.
"""

from __future__ import annotations

import dataclasses
import re
import threading
import time
from typing import Optional

import numpy as np

import config
import packer
import udp_push
from process import ProcessingSettings

PREVIEW_MODES = ("off", "overlay", "mask", "confidence")
PROBE_MODES = ("cell", "row", "col", "paint")
HEX_COLOR = re.compile(r"^#?([0-9a-fA-F]{6})$")


def normalise_color(value: str) -> Optional[str]:
    """"#ffaa00" / "ffaa00" → "#FFAA00"; None if not a 6-digit hex colour."""
    match = HEX_COLOR.match(str(value).strip())
    return f"#{match.group(1).upper()}" if match else None


def unit(value: float) -> float:
    """Clamp to 0.0–1.0."""
    return min(max(float(value), 0.0), 1.0)


class SharedState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        # Wakes the debugger video stream when a new preview JPEG is ready.
        self.frame_ready = threading.Condition(self.lock)
        self.settings = ProcessingSettings()
        self.model_name = config.PERSON_MODEL
        self.model_ready = False
        self.grid = np.zeros((config.MATRIX_ROWS, config.MATRIX_COLS), dtype=np.uint8)
        self.module_payloads: dict[int, bytes] = {}
        # Bumps whenever module_payloads change — the UDP pusher sends on change.
        self.payload_version: int = 0
        self.published_at: float = 0.0  # time.monotonic() of the last publish()
        self.jpeg: bytes = b""
        self.frame_seq: int = 0
        self.fps: float = 0.0
        # One of PREVIEW_MODES — "off" = LED view (no camera), the default.
        self.preview_mode: str = (
            config.DEBUG_PREVIEW_MODE if config.DEBUG_PREVIEW_MODE in PREVIEW_MODES else "off"
        )
        self.running = True
        self.probe_enabled = False
        self.probe_auto = False
        self.probe_index = 0
        self.probe_interval_s = config.PROBE_STEP_S
        self.probe_last_advance = 0.0
        # One of PROBE_MODES — row/col light a whole row/column within one tile;
        # paint shows whatever is drawn on the debugger grid.
        self.probe_mode = "cell"
        self.probe_module_id = 0
        self.probe_tile_index = 0
        self.paint_grid = np.zeros((config.INSTALL_ROWS, config.INSTALL_COLS), dtype=np.uint8)
        self.display_color = normalise_color(config.DISPLAY_COLOR) or "#FFFFFF"
        self.display_brightness = unit(config.DISPLAY_BRIGHTNESS)
        # live = camera frames; id = each board shows its own id; off = LEDs off.
        self.board_mode: str = "live"


state = SharedState()
pusher: Optional[udp_push.UdpPusher] = None


def set_pusher(new_pusher: Optional[udp_push.UdpPusher]) -> None:
    global pusher
    pusher = new_pusher


def notify_boards() -> None:
    """Send the current frame now (e.g. after a colour or mode change)."""
    if pusher is not None:
        pusher.notify()


def connected_boards() -> list[dict]:
    return pusher.boards() if pusher is not None else []


def publish(grid: np.ndarray, payloads: dict[int, bytes]) -> None:
    """Make a new frame current and push it to the boards (lock held)."""
    state.grid = grid
    state.module_payloads = payloads
    state.payload_version += 1
    state.published_at = time.monotonic()
    notify_boards()


def publish_blank() -> None:
    """All cells off on every module (lock held)."""
    grid = np.zeros((config.INSTALL_ROWS, config.INSTALL_COLS), dtype=np.uint8)
    publish(grid, {module_id: packer.blank_payload() for module_id in range(config.MODULE_COUNT)})


def frame_is_stale() -> bool:
    """Live frames stopped (camera dead/stuck)? (lock held)

    Show ID / Off and the wiring probe don't need the camera, so they never go stale.
    """
    return (
        state.board_mode == "live"
        and not state.probe_enabled
        and time.monotonic() - state.published_at > config.CAMERA_STALE_S
    )


def current_frame() -> Optional[udp_push.Frame]:
    """Snapshot for the UDP pusher. None = send nothing (boards then fade out)."""
    with state.lock:
        if not state.module_payloads or frame_is_stale():
            return None
        return udp_push.Frame(
            version=state.payload_version,
            payloads=dict(state.module_payloads),
            color=state.display_color,
            brightness=state.display_brightness,
            board_mode=state.board_mode,
        )


def copy_settings() -> ProcessingSettings:
    """A private copy of the processing settings (lock held)."""
    return dataclasses.replace(state.settings)
