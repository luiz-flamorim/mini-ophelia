"""Image processing pipeline: frame → person confidence → binary mask → grid.

The detector (person.py) gives a 0–1 "person" confidence per pixel. This module
handles everything around it: mirror, crop, confidence cut-off, clean-up, grid, previews.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

import config
import person


@dataclass
class ProcessingSettings:
    parts: tuple = field(default_factory=lambda: person.default_parts(config.PERSON_MODEL))
    show_skeleton: bool = config.SHOW_SKELETON
    confidence: float = config.PERSON_CONFIDENCE
    smoothing: float = config.PERSON_SMOOTHING
    invert: bool = config.INVERT_DETECTION
    mirror: bool = config.MIRROR_HORIZONTAL
    morphology: bool = config.MORPHOLOGY_ENABLED
    cell_coverage: float = config.GRID_CELL_COVERAGE


@dataclass
class FrameResult:
    grid: np.ndarray        # uint8 binary matrix (INSTALL_ROWS × INSTALL_COLS)
    coverage: np.ndarray    # float32 0–1 per cell: how much of it is person
    mask: np.ndarray        # uint8 0/255 at PROCESS size, before gridding
    confidence: np.ndarray  # float32 0–1 at PROCESS size (after smoothing)
    frame: np.ndarray       # BGR camera frame, mirrored + cropped (full res)
    detection: person.Detection  # landmarks for the debug skeleton


def mirror_frame(frame: np.ndarray) -> np.ndarray:
    return cv2.flip(frame, 1)


def center_crop_to_install_aspect(frame: np.ndarray) -> np.ndarray:
    """Center-crop to match debugger grid aspect (cell aspect from config)."""
    height, width = frame.shape[:2]
    if height == 0 or width == 0:
        return frame

    target_aspect = (
        config.INSTALL_COLS * config.CELL_ASPECT_W
    ) / (config.INSTALL_ROWS * config.CELL_ASPECT_H)
    source_aspect = width / height

    if abs(source_aspect - target_aspect) < 1e-6:
        return frame

    if source_aspect > target_aspect:
        new_width = max(1, int(round(height * target_aspect)))
        x0 = (width - new_width) // 2
        return frame[:, x0 : x0 + new_width]

    new_height = max(1, int(round(width / target_aspect)))
    y0 = (height - new_height) // 2
    return frame[y0 : y0 + new_height, :]


def prepare_frame(frame: np.ndarray, settings: ProcessingSettings) -> np.ndarray:
    """Mirror and crop to install aspect. Keeps full resolution (for the model + preview)."""
    working = mirror_frame(frame) if settings.mirror else frame
    return center_crop_to_install_aspect(working)


def to_process_size(image: np.ndarray) -> np.ndarray:
    return cv2.resize(
        image,
        (config.PROCESS_WIDTH, config.PROCESS_HEIGHT),
        interpolation=cv2.INTER_AREA,
    )


def smooth_confidence(
    current: np.ndarray, previous: Optional[np.ndarray], smoothing: float
) -> np.ndarray:
    """Exponential moving average between frames (0 = off)."""
    if previous is None or smoothing <= 0 or previous.shape != current.shape:
        return current
    s = min(max(smoothing, 0.0), 0.95)
    return (s * previous + (1.0 - s) * current).astype(np.float32)


def clean_mask(mask: np.ndarray, settings: ProcessingSettings) -> np.ndarray:
    if not settings.morphology:
        return mask

    k = config.MORPH_KERNEL_SIZE
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
    cleaned = mask

    if config.MORPH_OPEN:
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_OPEN, kernel)
    if config.MORPH_CLOSE:
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, kernel)

    if config.MIN_CONTOUR_AREA > 0:
        contours, _ = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        filtered = np.zeros_like(cleaned)
        for contour in contours:
            if cv2.contourArea(contour) >= config.MIN_CONTOUR_AREA:
                cv2.drawContours(filtered, [contour], -1, 255, cv2.FILLED)
        cleaned = filtered

    return cleaned


def grid_from_mask(
    mask: np.ndarray, coverage: float, invert: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """Light a cell when at least `coverage` of its area is person.

    Returns (grid, fraction) — fraction is each cell's covered share (0–1),
    shown in the debugger so the "cell fill" cut-off is easy to read.
    """
    fraction = cv2.resize(
        (mask > 0).astype(np.float32),
        (config.INSTALL_COLS, config.INSTALL_ROWS),
        interpolation=cv2.INTER_AREA,
    )
    grid = (fraction >= max(coverage, 1e-6)).astype(np.uint8)
    if invert:
        grid = 1 - grid
    return grid, fraction


def process_frame(
    frame: np.ndarray,
    settings: ProcessingSettings,
    detector,
    previous_confidence: Optional[np.ndarray] = None,
) -> FrameResult:
    """Run one camera frame through the person pipeline."""
    working = prepare_frame(frame, settings)
    detection = detector.detect(working, settings.parts, want_skeleton=settings.show_skeleton)
    confidence = smooth_confidence(
        to_process_size(detection.confidence), previous_confidence, settings.smoothing
    )

    mask = np.where(confidence >= settings.confidence, 255, 0).astype(np.uint8)
    mask = clean_mask(mask, settings)
    grid, coverage = grid_from_mask(mask, settings.cell_coverage, invert=settings.invert)
    return FrameResult(
        grid=grid,
        coverage=coverage,
        mask=mask,
        confidence=confidence,
        frame=working,
        detection=detection,
    )


def _hex_to_bgr(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return b, g, r


def _draw_cutoff(image: np.ndarray, mask: np.ndarray, color: tuple[int, int, int]) -> None:
    """Outline of the confidence cut-off (what becomes "person" after the slider)."""
    size = (image.shape[1], image.shape[0])
    resized = cv2.resize(mask, size, interpolation=cv2.INTER_LINEAR)
    contours, _ = cv2.findContours((resized > 127).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(image, contours, -1, color, 2, cv2.LINE_AA)


SKELETON_BODY_BGR = (255, 200, 0)   # cyan-ish
SKELETON_HAND_BGR = (0, 210, 255)   # amber


def draw_skeleton(image: np.ndarray, detection: person.Detection) -> None:
    """Pose + hand landmarks on the debugger image (never sent to the boards)."""
    h, w = image.shape[:2]

    def px(point):
        return int(round(point[0] * w)), int(round(point[1] * h))

    for body in detection.pose:
        for start, end in person.POSE_CONNECTIONS:
            if start < len(body) and end < len(body) and body[start] and body[end]:
                cv2.line(image, px(body[start]), px(body[end]), SKELETON_BODY_BGR, 2, cv2.LINE_AA)
        for point in body:
            if point:
                cv2.circle(image, px(point), 3, SKELETON_BODY_BGR, -1, cv2.LINE_AA)

    for hand in detection.hands:
        for start, end in person.HAND_CONNECTIONS:
            cv2.line(image, px(hand[start]), px(hand[end]), SKELETON_HAND_BGR, 1, cv2.LINE_AA)
        for point in hand:
            cv2.circle(image, px(point), 2, SKELETON_HAND_BGR, -1, cv2.LINE_AA)


def build_preview(
    result: FrameResult,
    mode: str,
    color: str = "#FFFFFF",
    show_skeleton: bool = False,
) -> np.ndarray:
    """BGR image for the debugger video stream.

    Modes
    -----
    overlay     Live camera, person mask tinted in the LED colour, outlined at
                the confidence cut-off. Default — shows what the model sees.
    mask        Binary person mask (white = person) used for the grid.
    confidence  Model confidence as a heatmap (dark = unsure/no, bright = sure),
                with the cut-off outline — moving the slider moves the line.
    off         No camera image: black, so only the skeleton shows (if on).
    """
    size = (config.DEBUG_PREVIEW_WIDTH, config.DEBUG_PREVIEW_HEIGHT)
    led = _hex_to_bgr(color)

    if mode == "off":
        image = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    elif mode == "mask":
        image = cv2.cvtColor(cv2.resize(result.mask, size, interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
    elif mode == "confidence":
        grey = (np.clip(result.confidence, 0, 1) * 255).astype(np.uint8)
        heat = cv2.applyColorMap(cv2.resize(grey, size, interpolation=cv2.INTER_LINEAR), cv2.COLORMAP_INFERNO)
        _draw_cutoff(heat, result.mask, (255, 255, 255))
        image = heat
    else:  # "overlay" (default)
        video = cv2.resize(result.frame, size, interpolation=cv2.INTER_AREA)
        mask = cv2.resize(result.mask, size, interpolation=cv2.INTER_LINEAR)
        tint = np.zeros_like(video)
        tint[:] = led
        alpha = (mask.astype(np.float32) / 255.0 * 0.45)[..., None]
        image = (video * (1 - alpha) + tint * alpha).astype(np.uint8)
        _draw_cutoff(image, result.mask, led)

    if show_skeleton:
        draw_skeleton(image, result.detection)
    return image
