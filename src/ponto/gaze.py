"""Gaze regression: 20 face features per frame -> a point on the screen.

Ridge regression on standardised features, calibrated on 9 screen points.
The calibration file holds only the coefficients, the monitor size and the
date — never any image data.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

N_FEATURES = 20
CALIBRATION_VERSION = 1
RIDGE = 0.01


class GazeModel:
    def __init__(self) -> None:
        self.mean = np.zeros(N_FEATURES)
        self.std = np.ones(N_FEATURES)
        self.weights = np.zeros((N_FEATURES + 1, 2))

    def _design(self, x: np.ndarray) -> np.ndarray:
        z = (x - self.mean) / (self.std + 1e-9)
        return np.hstack([z, np.ones((z.shape[0], 1))])

    def fit(self, x: np.ndarray, y: np.ndarray) -> None:
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        self.mean = x.mean(axis=0)
        self.std = x.std(axis=0)
        a = self._design(x)
        n = a.shape[0]
        r = RIDGE * n * np.eye(a.shape[1])
        r[-1, -1] = 0.0  # the bias is not regularised
        self.weights = np.linalg.solve(a.T @ a + r, a.T @ y)

    def predict(self, features: Sequence[float]) -> tuple[float, float]:
        row = self._design(np.asarray(features, dtype=float).reshape(1, -1))
        px, py = (row @ self.weights)[0]
        return float(px), float(py)

    def to_dict(self) -> dict:
        return {
            "mean": self.mean.tolist(),
            "std": self.std.tolist(),
            "weights": self.weights.tolist(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> GazeModel:
        try:
            mean = np.asarray(d["mean"], dtype=float)
            std = np.asarray(d["std"], dtype=float)
            weights = np.asarray(d["weights"], dtype=float)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"bad gaze model: {exc}") from exc
        if (
            mean.shape != (N_FEATURES,)
            or std.shape != (N_FEATURES,)
            or weights.shape != (N_FEATURES + 1, 2)
        ):
            raise ValueError("gaze model has the wrong shape")
        if not (np.isfinite(mean).all() and np.isfinite(std).all() and np.isfinite(weights).all()):
            raise ValueError("gaze model has non-finite numbers")
        model = cls()
        model.mean, model.std, model.weights = mean, std, weights
        return model


def leave_one_point_out(x: np.ndarray, y: np.ndarray, groups: np.ndarray) -> float:
    """Mean distance (px) between each point and the prediction of a model fit without it."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    groups = np.asarray(groups)
    errors = []
    for g in np.unique(groups):
        held = groups == g
        model = GazeModel()
        model.fit(x[~held], y[~held])
        px, py = model.predict(x[held].mean(axis=0))
        tx, ty = y[held].mean(axis=0)
        errors.append(math.hypot(px - tx, py - ty))
    return float(np.mean(errors))


@dataclass
class Calibration:
    width: int
    height: int
    created: str
    error_px: float
    model: GazeModel


def save_calibration(path: Path, cal: Calibration) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version": CALIBRATION_VERSION,
        "width": int(cal.width),
        "height": int(cal.height),
        "created": cal.created,
        "error_px": float(cal.error_px),
        **cal.model.to_dict(),
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load_calibration(path: Path) -> Calibration | None:
    """The saved calibration, or None when missing, unreadable or from another version."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != CALIBRATION_VERSION:
            return None
        width, height = data["width"], data["height"]
        if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
            return None
        created = data["created"]
        if not isinstance(created, str):
            return None
        error_px = float(data["error_px"])
        model = GazeModel.from_dict(data)
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):
        return None
    return Calibration(width, height, created, error_px, model)
