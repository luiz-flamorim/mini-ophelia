"""Wiring probe: light known cells (cell / row / column) or a painted grid,
so the LED wiring and orientation can be checked against the debugger."""

from __future__ import annotations

import time

import numpy as np

import config
import modules
import packer
from shared import PROBE_MODES, publish, publish_blank, state


def _tiles_per_module() -> int:
    return config.MODULE_CELLS // (config.TILE_ROWS * config.TILE_COLS)


def total_steps() -> int:
    """Number of positions the probe index can take in the current mode (lock held)."""
    if state.probe_mode == "row":
        return _tiles_per_module() * config.TILE_ROWS
    if state.probe_mode == "col":
        return _tiles_per_module() * config.TILE_COLS
    if state.probe_mode == "paint":
        return 1
    return config.MODULE_CELLS


def _probe_payload(index: int) -> tuple[bytes, int]:
    """Packed bits for one probe position, and the tile it falls in."""
    if state.probe_mode == "row":
        tile_index, row_in_tile = divmod(index, config.TILE_ROWS)
        return packer.pack_tile_row(tile_index, row_in_tile, config.MODULE_CELLS), tile_index
    if state.probe_mode == "col":
        tile_index, col_in_tile = divmod(index, config.TILE_COLS)
        return packer.pack_tile_col(tile_index, col_in_tile, config.MODULE_CELLS), tile_index
    tile_index = index // (config.TILE_ROWS * config.TILE_COLS)
    return packer.pack_single_stream_index(index, config.MODULE_CELLS), tile_index


def apply() -> None:
    """Publish the frame for the current probe position (lock held)."""
    state.jpeg = b""
    if state.probe_mode == "paint":
        grid = state.paint_grid.copy()
        publish(grid, modules.build_module_payloads(grid))
        return

    module_id = state.probe_module_id % max(config.MODULE_COUNT, 1)
    payload, tile_index = _probe_payload(state.probe_index)

    # Place the probed module's payload into the full-install debugger grid.
    grid = np.zeros((config.INSTALL_ROWS, config.INSTALL_COLS), dtype=np.uint8)
    row0, col0 = modules.module_origin(module_id)
    grid[row0 : row0 + config.MODULE_ROWS, col0 : col0 + config.MODULE_COLS] = packer.unpack_grid(
        payload, config.MODULE_ROWS, config.MODULE_COLS
    )
    payloads = {mid: payload if mid == module_id else packer.blank_payload() for mid in range(config.MODULE_COUNT)}

    publish(grid, payloads)
    state.probe_tile_index = tile_index


def probe_loop() -> None:
    """Auto mode: step the probe every state.probe_interval_s."""
    while state.running:
        time.sleep(config.IDLE_SLEEP_S)
        with state.lock:
            if not state.probe_enabled or not state.probe_auto or state.probe_mode == "paint":
                continue
            now = time.monotonic()
            if now - state.probe_last_advance < state.probe_interval_s:
                continue
            state.probe_index = (state.probe_index + 1) % total_steps()
            state.probe_last_advance = now
            apply()


def handle_request(data: dict) -> dict:
    """Apply a POST /api/probe body (already validated) and return the new probe state (lock held)."""
    if "enabled" in data:
        _set_enabled(bool(data["enabled"]))

    if "auto" in data:
        state.probe_auto = bool(data["auto"])
        state.probe_last_advance = time.monotonic()

    if data.get("mode") in PROBE_MODES and data["mode"] != state.probe_mode:
        state.probe_mode = data["mode"]
        state.probe_index = 0
        if state.probe_mode == "paint":
            state.probe_auto = False

    # Live paint: the debugger sends the whole grid (rows of 0/1).
    if data.get("clear"):
        state.paint_grid[:] = 0
    if isinstance(data.get("paint"), list):
        painted = np.array(data["paint"], dtype=np.uint8)
        if painted.shape == state.paint_grid.shape:
            state.paint_grid = (painted > 0).astype(np.uint8)

    if "module_id" in data:
        state.probe_module_id = int(data["module_id"]) % max(config.MODULE_COUNT, 1)

    if state.probe_enabled:
        _move(data)
        state.probe_last_advance = time.monotonic()
        apply()

    return snapshot()


def _set_enabled(enabled: bool) -> None:
    state.probe_enabled = enabled
    if enabled:
        state.preview_mode = "off"
        state.probe_last_advance = time.monotonic()
        apply()
    else:
        state.probe_auto = False
        publish_blank()


def _move(data: dict) -> None:
    steps = total_steps()
    if data.get("step") == "next":
        state.probe_index = (state.probe_index + 1) % steps
    elif data.get("step") == "prev":
        state.probe_index = (state.probe_index - 1) % steps
    elif "index" in data:
        state.probe_index = int(data["index"]) % steps


def snapshot() -> dict:
    """Probe fields for the API (lock held)."""
    return {
        "probe_enabled": state.probe_enabled,
        "probe_auto": state.probe_auto,
        "probe_mode": state.probe_mode,
        "probe_module_id": state.probe_module_id,
        "probe_index": state.probe_index,
        "probe_max": total_steps() - 1,
        "probe_tile": state.probe_tile_index,
    }
