#!/usr/bin/env python3
"""Camera processor — one process: capture loop, board push (UDP + HTTP), debugger UI.

The parts live in their own modules:
  shared.py    state shared by everything (+ publish / current_frame)
  capture.py   camera → detection → grid → boards, debugger preview
  probe.py     wiring probe and paint
  http_api.py  debugger page + API, HTTP fallback for boards
  udp_push.py  UDP push to the boards
  netinfo.py   LAN address detection
This file parses the command line, starts the threads and serves.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from typing import Optional

import camera
import config
import person
import shared
import udp_push
from capture import capture_loop
from http_api import COLOR_HEADER, AppHandler
from netinfo import lan_ips, local_ip
from probe import probe_loop
from process import ProcessingSettings
from shared import current_frame, normalise_color, state, unit

# Re-exported for the tests in .temp/ (they drive these directly).
__all__ = ["AppHandler", "ThreadingHTTPServer", "camera", "capture_loop", "current_frame", "probe_loop", "shared", "state"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mini Dig Ophelia camera processor")
    parser.add_argument("--host", default=config.SERVER_HOST)
    parser.add_argument("--port", type=int, default=config.SERVER_PORT)
    parser.add_argument("--camera", choices=camera.SOURCES, default=config.CAMERA_SOURCE,
                        help="Camera source (default: config.CAMERA_SOURCE)")
    parser.add_argument("--index", type=camera.parse_index, default=config.CAMERA_INDEX,
                        help="Camera number (0 = Mac built-in) or a /dev/video* path on Linux")
    parser.add_argument("--color", default=config.DISPLAY_COLOR, help="LED colour, e.g. '#FFFFFF'")
    parser.add_argument("--brightness", type=float, default=config.DISPLAY_BRIGHTNESS,
                        help="LED brightness 0.0–1.0 (fraction of the board's MAX_BRIGHTNESS)")
    parser.add_argument("--fps", type=float, default=config.TARGET_FPS)
    parser.add_argument("--model", choices=person.MODELS, default=config.PERSON_MODEL,
                        help="multiclass = body parts, ≤ ~2 m (default) · selfie = fastest, ≤ ~2 m · pose = further away")
    parser.add_argument("--confidence", type=float, default=config.PERSON_CONFIDENCE,
                        help="Person confidence cut-off, 0.0–1.0")
    parser.add_argument("--parts",
                        help="Comma list of parts to draw, e.g. 'hands' or 'skin,hands' (default: config.PERSON_PARTS)")
    parser.add_argument("--skeleton", action=argparse.BooleanOptionalAction, default=config.SHOW_SKELETON,
                        help="Draw the pose/hand skeleton in the debugger video")
    parser.add_argument("--invert", action="store_true", default=config.INVERT_DETECTION)
    parser.add_argument("--morphology", action=argparse.BooleanOptionalAction, default=config.MORPHOLOGY_ENABLED,
                        help="Mask clean-up (default from config.MORPHOLOGY_ENABLED)")
    return parser.parse_args()


def _parts_from_args(args: argparse.Namespace) -> Optional[tuple[str, ...]]:
    """The --parts list in model order; None (after an error message) if one is unknown."""
    offered = person.available_parts(args.model)
    if not args.parts:
        return person.default_parts(args.model)
    wanted = [p.strip() for p in args.parts.split(",") if p.strip()]
    unknown = [p for p in wanted if p not in offered]
    if unknown:
        print(f"Unknown part(s) {unknown} for model {args.model!r}. Offered: {list(offered)}", file=sys.stderr)
        return None
    return tuple(p for p in offered if p in wanted)


def _apply_args(args: argparse.Namespace) -> bool:
    """Set the starting state from the command line; False on a bad value."""
    parts = _parts_from_args(args)
    color = normalise_color(args.color)
    if color is None:
        print(f"Invalid --color {args.color!r} (expected e.g. '#FFFFFF')", file=sys.stderr)
    if parts is None or color is None:
        return False
    state.settings = ProcessingSettings(
        parts=parts,
        show_skeleton=args.skeleton,
        confidence=unit(args.confidence),
        invert=args.invert,
        morphology=args.morphology,
    )
    state.model_name = args.model
    state.display_color = color
    state.display_brightness = unit(args.brightness)
    return True


def _wait_for_models() -> bool:
    """Wait for the capture thread to load the models (it stops the server on failure)."""
    deadline = time.monotonic() + config.MODEL_LOAD_TIMEOUT_S
    while state.running and not state.model_ready and time.monotonic() < deadline:
        time.sleep(config.IDLE_SLEEP_S)
    if state.running and not state.model_ready:
        print(f"Models didn't load within {config.MODEL_LOAD_TIMEOUT_S} s.", file=sys.stderr)
    return state.running and state.model_ready


def _start_pusher() -> None:
    """UDP push to the boards (they register with a HELLO on SERVER_UDP_PORT)."""
    try:
        pusher = udp_push.UdpPusher(current_frame)
        pusher.start()
    except OSError as exc:
        print(f"UDP port {config.SERVER_UDP_PORT} unavailable ({exc}) — boards must use HTTP.", file=sys.stderr)
        pusher = None
    shared.set_pusher(pusher)


def _print_banner(args: argparse.Namespace) -> None:
    ips = lan_ips()
    print(f"Running on port {args.port}")
    print(f"Target FPS: {args.fps}")
    print(f"Debugger UI: http://localhost:{args.port}/  (this machine)")
    for ip in ips:
        print(f"             http://{ip}:{args.port}/  (local network — use this as PROCESSOR_HOST)")
    if not ips:
        print("             (no local network address found — is WiFi connected?)")
    route_ip = local_ip()
    if route_ip not in ips and route_ip != "127.0.0.1":
        print(f"Note: internet traffic goes via {route_ip} (VPN?). If boards can't connect,")
        print("      allow LAN access in the VPN settings or pause the VPN.")
    print(f"Install grid: {config.INSTALL_COLS}×{config.INSTALL_ROWS}  "
          f"({config.MODULE_COUNT} module(s), {config.BYTES_PER_MODULE} bytes each)")
    print(f"Process crop: {config.PROCESS_WIDTH}×{config.PROCESS_HEIGHT}  "
          f"(cells {config.CELL_ASPECT_W}:{config.CELL_ASPECT_H})")
    print(f"Camera:      {args.camera} {args.index!r}")
    print(f"Detector:    MediaPipe {state.model_name}  (confidence ≥ {state.settings.confidence:.2f})")
    print(f"Parts:       {', '.join(state.settings.parts) or '(none)'}")
    print(f"LED colour:  {state.display_color}  (header {COLOR_HEADER})")
    print(f"Boards:      UDP push on port {config.SERVER_UDP_PORT} (HELLO → frames)"
          f"{'' if shared.pusher else '  [UNAVAILABLE]'}")
    print(f"             HTTP fallback GET /api/module/{{id}}  (0–{config.MODULE_COUNT - 1})")
    print(f"LED level:   {state.display_brightness:.2f} of the board's MAX_BRIGHTNESS")
    print("Press Ctrl+C to stop.")


def main() -> int:
    args = parse_args()
    if not _apply_args(args):
        return 1

    try:
        camera.open_camera(args.camera, args.index).release()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        camera.print_device_hint(args.camera)
        return 1

    capture_thread = threading.Thread(
        target=capture_loop, args=(args.index, args.fps, args.model, args.camera), daemon=True
    )
    capture_thread.start()
    if not _wait_for_models():
        return 1

    _start_pusher()
    probe_thread = threading.Thread(target=probe_loop, daemon=True)
    probe_thread.start()

    server = ThreadingHTTPServer((args.host, args.port), AppHandler)
    stopping = False

    def handle_signal(_signum, _frame) -> None:
        nonlocal stopping
        if stopping:
            print("\nForce exit.")
            os._exit(1)
        stopping = True
        print("\nStopping...")
        state.running = False
        # shutdown() must run off the main thread — serve_forever() blocks there.
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    _print_banner(args)

    try:
        server.serve_forever()
    finally:
        state.running = False
        if shared.pusher is not None:
            shared.pusher.stop()
        server.shutdown()
        server.server_close()
        capture_thread.join(timeout=3)
        probe_thread.join(timeout=1)
        print("Stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
