"""Camera sources — swappable. Pick one with CAMERA_SOURCE in config.py (or --camera).

Every source implements the same small interface (base.CameraSource: read,
warmup, release), so the rest of the pipeline never knows which camera is
plugged in.

Sources
  usb   USB webcam, or the Mac's built-in camera (OpenCV: V4L2 / AVFoundation)

Adding one (e.g. a Raspberry Pi Camera Module via picamera2):
  1. camera/<name>.py with a class `Camera(CameraSource)`; its __init__ takes
     (index, width, height) and raises RuntimeError if the camera won't open.
  2. Add <name> to SOURCES below.
  3. Set CAMERA_SOURCE = "<name>" in config.py.
Sources are imported only when chosen, so a Pi-only library never breaks the Mac.
"""

from __future__ import annotations

import importlib

import config

from .base import CameraIndex, CameraSource, parse_index

SOURCES = ("usb",)

__all__ = ["SOURCES", "CameraIndex", "CameraSource", "open_camera", "parse_index", "print_device_hint"]


def _source_class(source: str) -> type[CameraSource]:
    if source not in SOURCES:
        raise RuntimeError(f"Unknown camera source {source!r} (choose from {', '.join(SOURCES)}).")
    return importlib.import_module(f".{source}", __package__).Camera


def open_camera(
    source: str = config.CAMERA_SOURCE,
    index: CameraIndex = config.CAMERA_INDEX,
    width: int = config.CAMERA_WIDTH,
    height: int = config.CAMERA_HEIGHT,
) -> CameraSource:
    """Open the chosen camera. Raises RuntimeError if it can't be opened."""
    return _source_class(source)(parse_index(index), width, height)


def print_device_hint(source: str = config.CAMERA_SOURCE) -> None:
    """Help text after a camera fails to open."""
    _source_class(source).print_device_hint()
