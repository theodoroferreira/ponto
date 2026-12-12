"""MediaPipe Face Landmarker: one camera frame -> 20 gaze features.

Runs blocking; the tracker calls it through asyncio.to_thread, one frame
at a time. Frames are only held in memory for the duration of the call.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np

from .camera import FRAME_H, FRAME_W

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/1/face_landmarker.task"
)
MODEL_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"

BLENDSHAPES = (
    "eyeLookDownLeft", "eyeLookDownRight", "eyeLookInLeft", "eyeLookInRight",
    "eyeLookOutLeft", "eyeLookOutRight", "eyeLookUpLeft", "eyeLookUpRight",
)
# (outer, inner, up, down, iris) landmark indices of each eye.
EYES = ((33, 133, 159, 145, 468), (263, 362, 386, 374, 473))
NOSE = 1
FRAME_MS = 66

Point = tuple[float, float]


SYSTEM_MODEL_PATH = Path("/usr/share/ponto/face_landmarker.task")


def model_path() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "ponto" / "face_landmarker.task"


def resolve_model_path() -> Path:
    """Locate face_landmarker.task: env override, user data dir, or system package path."""
    if env_path := os.environ.get("PONTO_FACE_MODEL"):
        return Path(env_path)
    user = model_path()
    if user.is_file():
        return user
    if SYSTEM_MODEL_PATH.is_file():
        return SYSTEM_MODEL_PATH
    return user


def eye_features(outer: Point, inner: Point, up: Point, down: Point, iris: Point) -> tuple[float, float, float]:
    """Iris position along and across the eye axis, and lid opening, in eye widths."""
    ax, ay = inner[0] - outer[0], inner[1] - outer[1]
    length = math.hypot(ax, ay)
    if length > 0:
        ax, ay = ax / length, ay / length
    else:
        ax, ay = 1.0, 0.0
    nx, ny = -ay, ax
    width = length + 1e-9
    cx, cy = (outer[0] + inner[0]) / 2, (outer[1] + inner[1]) / 2
    dx, dy = iris[0] - cx, iris[1] - cy
    horizontal = (dx * ax + dy * ay) / width
    vertical = (dx * nx + dy * ny) / width
    opening = abs(up[1] - down[1]) / width
    return horizontal, vertical, opening


class FaceEstimator:
    def __init__(self, model: Path) -> None:
        model = Path(model)
        if not model.is_file():
            raise FileNotFoundError(str(model))
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)
        self._count = 0

    def features(self, frame: bytes) -> list[float] | None:
        bgr = np.frombuffer(frame, dtype=np.uint8).reshape(FRAME_H, FRAME_W, 3)
        rgb = np.ascontiguousarray(bgr[:, :, ::-1])
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        self._count += 1
        result = self._landmarker.detect_for_video(image, self._count * FRAME_MS)
        if not result.face_landmarks or not result.face_blendshapes:
            return None
        if not result.facial_transformation_matrixes:
            return None
        marks = result.face_landmarks[0]
        scores = {c.category_name: c.score for c in result.face_blendshapes[0]}
        out = [float(scores.get(name, 0.0)) for name in BLENDSHAPES]

        def pt(i: int) -> Point:
            return (marks[i].x, marks[i].y)

        for idx in EYES:
            out.extend(eye_features(*(pt(i) for i in idx)))

        m = np.asarray(result.facial_transformation_matrixes[0], dtype=float)
        out.append(math.atan2(-m[2][0], math.hypot(m[0][0], m[1][0])))  # yaw
        out.append(math.atan2(m[2][1], m[2][2]))  # pitch
        out.append(math.atan2(m[1][0], m[0][0]))  # roll

        nx, ny = pt(NOSE)
        lx, ly = pt(33)
        rx, ry = pt(263)
        out.extend((nx, ny, math.hypot(rx - lx, ry - ly)))
        return [float(v) for v in out]

    def close(self) -> None:
        self._landmarker.close()
