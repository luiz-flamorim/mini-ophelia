"""Person detection via MediaPipe — what the camera "sees" of a person.

Main model (config.PERSON_MODEL) — gives a per-pixel confidence:
  "multiclass" — Selfie Multiclass: splits the person into parts (hair, face,
                 skin = hands/arms, clothes, other). Default. ≤ ~2 m.
  "selfie"     — Selfie Segmenter: whole person only. Fastest. ≤ ~2 m.
  "pose"       — Pose Landmarker (lite) mask: whole person, further away.

Landmark models (loaded only when needed):
  Hand Landmarker — 21 points per hand. Used for the "hands" part (a hand
                    shape drawn from the points) and for the debug skeleton.
  Pose Landmarker — 33 body points. Used for the debug skeleton.

All run in VIDEO mode (frame-by-frame, with tracking between frames).
Create and use a PersonDetector on one thread only.
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions

import config

BASE_DIR = Path(__file__).parent
MODELS = ("multiclass", "selfie", "pose")

# Parts from the multiclass segmenter → its output channel index.
# (0 = background.) "skin" is body skin: hands, arms, legs — not the face.
SEGMENT_PARTS = {"hair": 1, "skin": 2, "face": 3, "clothes": 4, "other": 5}
# Parts drawn from landmarks (any model).
LANDMARK_PARTS = ("hands",)
ALL_PARTS = tuple(SEGMENT_PARTS) + LANDMARK_PARTS

HAND_CONNECTIONS = [(c.start, c.end) for c in vision.HandLandmarksConnections.HAND_CONNECTIONS]
POSE_CONNECTIONS = [(c.start, c.end) for c in vision.PoseLandmarksConnections.POSE_LANDMARKS]
# Palm outline: wrist, thumb base, then the knuckles of index → pinky.
PALM_POINTS = (0, 1, 5, 9, 13, 17)
FINGER_TIPS = (4, 8, 12, 16, 20)

Point = tuple[float, float]  # normalised (x, y) in 0–1, relative to the frame


def available_parts(model: str) -> tuple[str, ...]:
    """Parts the debugger can toggle for this model."""
    if model == "multiclass":
        return ALL_PARTS
    # Single-mask models: "person" is the whole body; hands still work.
    return ("person",) + LANDMARK_PARTS


def default_parts(model: str) -> tuple[str, ...]:
    """config.PERSON_PARTS, limited to what this model offers."""
    offered = available_parts(model)
    if model != "multiclass":
        # Any segment part in the config means "whole person" for these models.
        wanted = {"person" if p in SEGMENT_PARTS else p for p in config.PERSON_PARTS}
    else:
        wanted = set(config.PERSON_PARTS)
    return tuple(p for p in offered if p in wanted)


@dataclass
class Detection:
    confidence: np.ndarray                                   # float32 0–1, frame size
    hands: list[list[Point]] = field(default_factory=list)   # 21 points per hand
    pose: list[list[Optional[Point]]] = field(default_factory=list)  # 33 per body (None = not visible)


@contextlib.contextmanager
def _quiet_native_logs():
    """Mute C++ log lines (LiteRT/XNNPACK INFO + WARNING spam) while a model loads.

    Python exceptions still propagate with their messages. Off with
    config.QUIET_MODEL_LOGS = False when debugging the models themselves.
    """
    if not config.QUIET_MODEL_LOGS:
        yield
        return
    sys.stderr.flush()
    saved = os.dup(2)
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull, 2)
        yield
    finally:
        os.dup2(saved, 2)
        os.close(saved)
        os.close(devnull)


def _model_path(key: str) -> str:
    path = BASE_DIR / config.PERSON_MODEL_PATHS[key]
    if not path.is_file():
        raise FileNotFoundError(
            f"Model file missing: {path}\n"
            "See README → Camera processor → Models to download it."
        )
    return str(path)


class PersonDetector:
    def __init__(self, model: str = config.PERSON_MODEL) -> None:
        if model not in MODELS:
            raise ValueError(f"Unknown PERSON_MODEL {model!r} (expected one of {MODELS})")
        self.model = model
        self._last_ts: dict[str, int] = {}
        self._hands_task = None
        self._pose_task = None

        with _quiet_native_logs():
            self._main_task = self._create_main_task()
            # First inference initialises the runtime (more log lines) — do it here.
            self._run_main(self._to_image(np.zeros((64, 64, 3), dtype=np.uint8)))

    # --- model creation -------------------------------------------------

    def _create_main_task(self):
        if self.model == "pose":
            return self._create_pose_task(with_masks=True)
        return vision.ImageSegmenter.create_from_options(
            vision.ImageSegmenterOptions(
                base_options=BaseOptions(model_asset_path=_model_path(self.model)),
                running_mode=vision.RunningMode.VIDEO,
                output_confidence_masks=True,
                output_category_mask=False,
            )
        )

    @staticmethod
    def _create_pose_task(with_masks: bool):
        return vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=_model_path("pose")),
                running_mode=vision.RunningMode.VIDEO,
                num_poses=config.PERSON_MAX_POSES,
                output_segmentation_masks=with_masks,
            )
        )

    def _hands(self):
        if self._hands_task is None:  # loaded on first use
            with _quiet_native_logs():
                self._hands_task = vision.HandLandmarker.create_from_options(
                    vision.HandLandmarkerOptions(
                        base_options=BaseOptions(model_asset_path=_model_path("hands")),
                        running_mode=vision.RunningMode.VIDEO,
                        num_hands=config.MAX_HANDS,
                    )
                )
        return self._hands_task

    def _pose(self):
        if self.model == "pose":
            return self._main_task  # already gives landmarks
        if self._pose_task is None:  # loaded on first use
            with _quiet_native_logs():
                self._pose_task = self._create_pose_task(with_masks=False)
        return self._pose_task

    # --- helpers --------------------------------------------------------

    def _ts(self, task: str) -> int:
        """Strictly increasing timestamp per task (VIDEO mode requirement)."""
        ts = int(time.monotonic() * 1000)
        last = self._last_ts.get(task, -1)
        if ts <= last:
            ts = last + 1
        self._last_ts[task] = ts
        return ts

    @staticmethod
    def _to_image(bgr: np.ndarray):
        rgb = np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        return mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

    def _run_main(self, image):
        if self.model == "pose":
            return self._main_task.detect_for_video(image, self._ts("main"))
        return self._main_task.segment_for_video(image, self._ts("main"))

    # --- detection ------------------------------------------------------

    def detect(self, frame_bgr: np.ndarray, parts, want_skeleton: bool = False) -> Detection:
        """Confidence of the selected parts (+ landmarks), at frame_bgr's size."""
        parts = set(parts)
        height, width = frame_bgr.shape[:2]

        # Shrink before inference — the models work at ~256 px anyway.
        if width > config.MODEL_INPUT_WIDTH:
            scale = config.MODEL_INPUT_WIDTH / width
            small = cv2.resize(
                frame_bgr,
                (config.MODEL_INPUT_WIDTH, max(1, round(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
        else:
            small = frame_bgr
        small_h, small_w = small.shape[:2]
        image = self._to_image(small)

        conf = np.zeros((small_h, small_w), dtype=np.float32)
        pose_points: list[list[Optional[Point]]] = []

        # 1. Segmentation parts
        segment_wanted = parts & (set(SEGMENT_PARTS) | {"person"})
        if segment_wanted or (self.model == "pose" and want_skeleton):
            result = self._run_main(image)
            conf = np.maximum(conf, self._segment_confidence(result, segment_wanted, (small_h, small_w)))
            if self.model == "pose" and want_skeleton:
                pose_points = _pose_points(result)

        # 2. Hands (landmarks → drawn shape)
        hand_points: list[list[Point]] = []
        if "hands" in parts or want_skeleton:
            hand_result = self._hands().detect_for_video(image, self._ts("hands"))
            hand_points = [[(lm.x, lm.y) for lm in hand] for hand in hand_result.hand_landmarks]
            if "hands" in parts:
                conf = np.maximum(conf, draw_hand_mask(hand_points, (small_h, small_w)))

        # 3. Body skeleton (debug only)
        if want_skeleton and self.model != "pose":
            pose_result = self._pose().detect_for_video(image, self._ts("pose"))
            pose_points = _pose_points(pose_result)

        if conf.shape != (height, width):
            conf = cv2.resize(conf, (width, height), interpolation=cv2.INTER_LINEAR)
        return Detection(confidence=np.clip(conf, 0.0, 1.0), hands=hand_points, pose=pose_points)

    def _segment_confidence(self, result, wanted: set, size: tuple[int, int]) -> np.ndarray:
        out = np.zeros(size, dtype=np.float32)
        if not wanted:
            return out

        if self.model == "pose":
            for mask in result.segmentation_masks or []:  # one per person → union
                out = np.maximum(out, _resized(mask.numpy_view(), size))
            return out

        masks = result.confidence_masks or []
        if not masks:
            return out
        if self.model == "selfie":
            return _resized(masks[-1].numpy_view(), size)

        # multiclass: the classes' confidences sum to 1 per pixel, so adding the
        # selected parts gives "probability this pixel is one of them".
        for part in wanted:
            index = SEGMENT_PARTS.get(part)
            if index is not None and index < len(masks):
                out += _resized(masks[index].numpy_view(), size)
        return out

    def close(self) -> None:
        for task in (self._main_task, self._hands_task, self._pose_task):
            if task is not None:
                task.close()


def _resized(view: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    # copy: views point into memory owned by the MediaPipe result
    arr = np.squeeze(np.array(view, dtype=np.float32, copy=True))
    if arr.shape != size:
        arr = cv2.resize(arr, (size[1], size[0]), interpolation=cv2.INTER_LINEAR)
    return arr


def _pose_points(result) -> list[list[Optional[Point]]]:
    bodies = []
    for body in result.pose_landmarks or []:
        bodies.append([
            (lm.x, lm.y) if (lm.visibility is None or lm.visibility >= config.SKELETON_MIN_VISIBILITY) else None
            for lm in body
        ])
    return bodies


def draw_hand_mask(hands: list[list[Point]], size: tuple[int, int]) -> np.ndarray:
    """Solid hand shapes from landmarks: filled palm + thick fingers."""
    height, width = size
    mask = np.zeros((height, width), dtype=np.uint8)
    for hand in hands:
        pts = np.array([(x * width, y * height) for x, y in hand], dtype=np.float32)
        # Finger thickness scales with hand size (wrist → middle knuckle).
        hand_size = float(np.linalg.norm(pts[9] - pts[0]))
        thickness = max(2, int(round(hand_size * config.HAND_FINGER_WIDTH)))
        ipts = np.round(pts).astype(np.int32)
        cv2.fillPoly(mask, [ipts[list(PALM_POINTS)]], 255, cv2.LINE_AA)
        for start, end in HAND_CONNECTIONS:
            cv2.line(mask, tuple(int(v) for v in ipts[start]), tuple(int(v) for v in ipts[end]), 255, thickness, cv2.LINE_AA)
        for tip in FINGER_TIPS:
            cv2.circle(mask, tuple(int(v) for v in ipts[tip]), thickness // 2, 255, -1, cv2.LINE_AA)
    return mask.astype(np.float32) / 255.0
