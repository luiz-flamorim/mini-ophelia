"""Capture loop: camera → person detection → grid → boards, plus the debugger preview.

Runs on its own thread; MediaPipe tasks are created and used on this thread only.
If the camera stops giving frames it is reopened, and meanwhile no frames go out
(see shared.frame_is_stale), so the boards fade out instead of freezing.
"""

from __future__ import annotations

import sys
import time
from collections import deque
from typing import Optional

import cv2
import numpy as np

import camera
import config
import modules
import person
from process import FrameResult, ProcessingSettings, build_preview, process_frame
from shared import copy_settings, publish, state


class FpsMeter:
    """Frames per second over the last `window` frames."""

    def __init__(self, window: int = 30) -> None:
        self._durations: deque[float] = deque(maxlen=window)

    def add(self, seconds: float) -> float:
        self._durations.append(seconds)
        return len(self._durations) / sum(self._durations)


class CameraReader:
    """Reads frames; reopens the camera after CAMERA_REOPEN_AFTER_FAILS failed reads."""

    def __init__(self, source: str, index) -> None:
        self._source = source
        self._index = index
        self._failed_reads = 0
        self.cam = camera.open_camera(source, index)  # RuntimeError if it can't open
        self.cam.warmup()

    def read(self) -> Optional[np.ndarray]:
        frame = self.cam.read()
        if frame is not None:
            self._failed_reads = 0
            return frame
        self._failed_reads += 1
        if self._failed_reads >= config.CAMERA_REOPEN_AFTER_FAILS:
            self._failed_reads = 0
            self._reopen()
        return None

    def _reopen(self) -> None:
        """Close and reopen (e.g. USB camera unplugged). Keeps the old one if it still fails."""
        print("[camera] no frames — reopening the camera", file=sys.stderr)
        self.cam.release()
        try:
            self.cam = camera.open_camera(self._source, self._index)
        except RuntimeError as exc:
            print(f"[camera] reopen failed: {exc}", file=sys.stderr)
            time.sleep(config.CAMERA_REOPEN_RETRY_S)
            return
        print("[camera] reopened")

    def release(self) -> None:
        self.cam.release()


def _start(model_name: str, source: str, index) -> Optional[tuple[person.PersonDetector, CameraReader]]:
    """Load the models and open the camera; None (and state.running = False) on failure."""
    try:
        detector = person.PersonDetector(model_name)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Person detector failed to start: {exc}", file=sys.stderr)
        state.running = False
        return None
    try:
        reader = CameraReader(source, index)
    except RuntimeError as exc:
        print(f"Camera failed to start: {exc}", file=sys.stderr)
        camera.print_device_hint(source)
        detector.close()
        state.running = False
        return None

    with state.lock:
        state.model_name = model_name
        # Keep only parts this model offers (fall back to the config defaults).
        if not set(state.settings.parts) <= set(person.available_parts(model_name)):
            state.settings.parts = person.default_parts(model_name)
        state.model_ready = True
    print(f"Person detection running ({model_name}).")
    return detector, reader


def _encode_preview(result: FrameResult, mode: str, color: str, settings: ProcessingSettings) -> bytes:
    """Debugger video frame as JPEG ("off" still shows the skeleton, on black)."""
    image = build_preview(result, mode=mode, color=color, show_skeleton=settings.show_skeleton)
    ok, encoded = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), config.DEBUG_JPEG_QUALITY])
    return encoded.tobytes() if ok else b""


def _store_preview(jpeg: bytes, streaming: bool, fps: float) -> None:
    with state.lock:
        state.fps = fps
        if streaming and jpeg:
            state.jpeg = jpeg
            state.frame_seq += 1
            state.frame_ready.notify_all()
        elif not streaming:
            state.jpeg = b""


def capture_loop(index, fps: float, model_name: str, source: str = config.CAMERA_SOURCE) -> None:
    started = _start(model_name, source, index)
    if started is None:
        return
    detector, reader = started

    frame_interval = 1.0 / max(fps, 1)
    fps_meter = FpsMeter()
    previous_confidence: Optional[np.ndarray] = None
    process_errors = 0

    while state.running:
        loop_start = time.perf_counter()

        with state.lock:
            probe_active = state.probe_enabled
            settings = copy_settings()
            preview_mode = state.preview_mode
            color = state.display_color

        if probe_active:
            time.sleep(config.IDLE_SLEEP_S)
            continue

        frame = reader.read()
        if frame is None:
            time.sleep(config.IDLE_SLEEP_S)
            continue

        try:
            result = process_frame(frame, settings, detector, previous_confidence)
        except Exception as exc:  # one bad frame must not kill the capture thread
            process_errors += 1
            if process_errors == 1 or process_errors % 100 == 0:
                print(f"[capture] frame processing failed ({process_errors}×): {exc!r}", file=sys.stderr)
            time.sleep(config.IDLE_SLEEP_S)
            continue
        previous_confidence = result.confidence

        # Publish to the boards right away — before the debugger preview and the
        # frame-rate wait — so the LEDs get the freshest frame possible.
        payloads = modules.build_module_payloads(result.grid)
        with state.lock:
            if not state.probe_enabled:
                publish(result.grid, payloads)

        streaming = preview_mode != "off" or settings.show_skeleton
        jpeg = _encode_preview(result, preview_mode, color, settings) if streaming else b""

        time.sleep(max(0.0, frame_interval - (time.perf_counter() - loop_start)))
        _store_preview(jpeg, streaming, fps_meter.add(time.perf_counter() - loop_start))

    reader.release()
    detector.close()
