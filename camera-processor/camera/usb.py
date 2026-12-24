"""USB webcam or the Mac's built-in camera, through OpenCV
(V4L2 on Linux / Raspberry Pi, AVFoundation on macOS)."""

from __future__ import annotations

import glob
import platform
import sys
from typing import Optional

import cv2
import numpy as np

import config

from .base import CameraIndex, CameraSource


class Camera(CameraSource):
    def __init__(self, index: CameraIndex, width: int, height: int) -> None:
        self._cap = _create_capture(index)
        if not self._cap.isOpened():
            raise RuntimeError(f"Could not open camera {index!r}.")

        if platform.system() == "Linux":
            # MJPEG reduces USB bandwidth vs raw YUYV — helps sustain 20+ FPS.
            self._cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))

        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self._cap.set(cv2.CAP_PROP_FPS, config.CAMERA_FPS_REQUEST)
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        if not config.CAMERA_AUTO_EXPOSURE:
            self._lock_exposure()

    def read(self) -> Optional[np.ndarray]:
        ok, frame = self._cap.read()
        return frame if ok else None

    def release(self) -> None:
        self._cap.release()

    def _lock_exposure(self) -> None:
        """Disable AGC and set a fixed exposure (V4L2 / Linux only)."""
        if platform.system() != "Linux":
            return
        # 1 = manual, 3 = aperture-priority (auto) on most V4L2 drivers
        self._cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1)
        self._cap.set(cv2.CAP_PROP_EXPOSURE, config.CAMERA_EXPOSURE)
        print(f"[camera] auto-exposure disabled, exposure={config.CAMERA_EXPOSURE}")

    @staticmethod
    def print_device_hint() -> None:
        if platform.system() == "Darwin":
            print(
                "macOS: check System Settings → Privacy & Security → Camera, and allow\n"
                "the app running Python (Terminal or VS Code). Other cameras: --index 1, 2…",
                file=sys.stderr,
            )
            return
        devices = sorted(glob.glob("/dev/video*"))
        if devices:
            print("Available video devices (use --index /dev/videoN):")
            for path in devices:
                print(f"  {path}")
        else:
            print("No /dev/video* devices found. Is the USB camera plugged in?", file=sys.stderr)


def _create_capture(index: CameraIndex) -> cv2.VideoCapture:
    system = platform.system()
    if system == "Linux":
        cap = cv2.VideoCapture(index, cv2.CAP_V4L2)
        if cap.isOpened():
            return cap
    elif system == "Darwin" and isinstance(index, int):
        cap = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
        if cap.isOpened():
            return cap
    return cv2.VideoCapture(index)
