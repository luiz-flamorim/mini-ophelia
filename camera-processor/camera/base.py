"""The interface every camera source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional, Union

import numpy as np

import config

# A camera number (0, 1…) or a device path (/dev/video0). Sources that don't
# need one ignore it.
CameraIndex = Union[int, str]


def parse_index(value: CameraIndex) -> CameraIndex:
    """CLI gives strings: "1" → 1 (camera number), "/dev/video0" stays a path."""
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return value


class CameraSource(ABC):
    @abstractmethod
    def read(self) -> Optional[np.ndarray]:
        """One BGR frame (height × width × 3, uint8), or None on failure."""

    @abstractmethod
    def release(self) -> None:
        """Free the camera."""

    def warmup(self, frames: int = config.CAMERA_WARMUP_FRAMES) -> None:
        """Discard the first frames while exposure settles."""
        for _ in range(frames):
            self.read()

    @staticmethod
    def print_device_hint() -> None:
        """Help text when the camera fails to open (override per source)."""
