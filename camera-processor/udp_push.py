"""UDP push: send each frame to the boards the moment it is ready.

Protocol (all integers big-endian) — keep in sync with display-controller/udp_client.cpp

  HELLO  board → processor (UDP port config.SERVER_UDP_PORT), every ~2 s
    0  4  magic "DOHL"
    4  1  protocol version (2)
    5  1  module id

  FRAME  processor → board (to the address/port the HELLO came from)
    0  4  magic "DOFR"
    4  1  protocol version (2)
    5  1  module id
    6  2  frame sequence number (wraps at 65535) — lets the board count drops
    8  3  LED colour R, G, B
   11  1  brightness 0–255 (slider 0–100%: the board maps it MIN_BRIGHTNESS → MAX_BRIGHTNESS on a log curve)
   12  1  board mode: 0 live, 1 show its id, 2 LEDs off (see BOARD_MODES)
   13  N  packed module bits (N = config.BYTES_PER_MODULE, MSB-first)

A board is registered by its HELLO and forgotten after config.BOARD_TIMEOUT_S
without one. Frames are sent as soon as a new one is published, and the latest
frame is re-sent every config.UDP_RESEND_S so a lost packet is replaced quickly
and a still scene doesn't look like "no data" to the board.
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import config

MAGIC_HELLO = b"DOHL"
MAGIC_FRAME = b"DOFR"
VERSION = 2
HEADER = struct.Struct(">4sBBH3BBB")  # magic, version, module, seq, r, g, b, brightness, mode

# What the boards show (all at once), set from the debugger.
BOARD_MODES = {"live": 0, "id": 1, "off": 2}


@dataclass
class Board:
    module_id: int
    address: tuple[str, int]
    last_seen: float
    frames_sent: int = 0


@dataclass
class Frame:
    version: int                  # bumps on every new frame (any module)
    payloads: dict[int, bytes]    # module id → packed bits
    color: str                    # "#RRGGBB"
    brightness: float             # 0.0–1.0
    board_mode: str = "live"      # key of BOARD_MODES


class UdpPusher:
    def __init__(self, get_frame: Callable[[], Optional[Frame]], port: int = config.SERVER_UDP_PORT) -> None:
        self._get_frame = get_frame
        self._port = port
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("0.0.0.0", port))
        self._sock.settimeout(0.5)
        self._lock = threading.Lock()
        self._boards: dict[int, Board] = {}
        self._wake = threading.Event()
        self._running = True
        self._seq = 0
        self._warned: set[tuple] = set()  # (address, reason) already logged once

    # --- public ---------------------------------------------------------

    def start(self) -> None:
        threading.Thread(target=self._receive_loop, daemon=True).start()
        threading.Thread(target=self._send_loop, daemon=True).start()

    def notify(self) -> None:
        """Call when a new frame is published — sends it right away."""
        self._wake.set()

    def stop(self) -> None:
        self._running = False
        self._wake.set()
        self._sock.close()

    def boards(self) -> list[dict]:
        now = time.monotonic()
        with self._lock:
            return [
                {
                    "module_id": b.module_id,
                    "ip": b.address[0],
                    "seen_s_ago": round(now - b.last_seen, 1),
                    "frames_sent": b.frames_sent,
                }
                for b in sorted(self._boards.values(), key=lambda b: b.module_id)
            ]

    # --- threads --------------------------------------------------------

    def _receive_loop(self) -> None:
        while self._running:
            try:
                data, address = self._sock.recvfrom(64)
            except socket.timeout:
                continue
            except OSError:
                return
            module_id = self._parse_hello(data, address)
            if module_id is not None:
                self._register_board(module_id, address)

    def _send_loop(self) -> None:
        last_version = -1
        while self._running:
            self._wake.wait(timeout=config.UDP_RESEND_S)
            self._wake.clear()
            if not self._running:
                return

            self._forget_silent_boards()
            frame = self._get_frame()
            if frame is None:
                continue
            if frame.version != last_version:
                self._seq = (self._seq + 1) & 0xFFFF
                last_version = frame.version
            self._send(frame)

    # --- helpers --------------------------------------------------------

    def _parse_hello(self, data: bytes, address: tuple[str, int]) -> Optional[int]:
        """Module id from a valid HELLO; None (logged once per board) otherwise."""
        if len(data) < 6 or data[:4] != MAGIC_HELLO:
            return None
        if data[4] != VERSION:
            self._warn_once(address, f"protocol v{data[4]}, expected v{VERSION} — reflash the board")
            return None
        module_id = data[5]
        if module_id >= config.MODULE_COUNT:
            self._warn_once(address, f"MODULE_ID {module_id} out of range (install has {config.MODULE_COUNT})")
            return None
        return module_id

    def _register_board(self, module_id: int, address: tuple[str, int]) -> None:
        """Add or refresh a board. A second board with the same id takes over (warned)."""
        with self._lock:
            board = self._boards.get(module_id)
            if board is not None and board.address == address:
                board.last_seen = time.monotonic()
                return
            self._boards[module_id] = Board(module_id, address, time.monotonic())
        if board is not None and board.address[0] != address[0]:
            self._warn_once(address, f"MODULE_ID {module_id} also used by {board.address[0]} — ids must be unique")
        else:
            print(f"[udp] board for module {module_id} at {address[0]}:{address[1]}")
        self._wake.set()  # send it the current frame straight away

    def _warn_once(self, address: tuple[str, int], reason: str) -> None:
        key = (address[0], reason)
        if key not in self._warned:
            self._warned.add(key)
            print(f"[udp] board at {address[0]}: {reason}")

    def _forget_silent_boards(self) -> None:
        now = time.monotonic()
        with self._lock:
            for module_id, board in list(self._boards.items()):
                if now - board.last_seen > config.BOARD_TIMEOUT_S:
                    print(f"[udp] board for module {module_id} went quiet — forgotten")
                    del self._boards[module_id]

    def _send(self, frame: Frame) -> None:
        value = frame.color.lstrip("#")
        r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
        level = max(0, min(255, round(frame.brightness * 255)))
        mode = BOARD_MODES.get(frame.board_mode, 0)
        with self._lock:
            boards = list(self._boards.values())
        for board in boards:
            payload = frame.payloads.get(board.module_id)
            if payload is None:
                continue
            packet = HEADER.pack(MAGIC_FRAME, VERSION, board.module_id, self._seq, r, g, b, level, mode) + payload
            try:
                self._sock.sendto(packet, board.address)
                board.frames_sent += 1
            except OSError:
                pass  # network hiccup — the next frame will try again
