import json
import math

import numpy as np
import pytest

from ponto.gaze import (
    CALIBRATION_VERSION,
    N_FEATURES,
    Calibration,
    GazeModel,
    leave_one_point_out,
    load_calibration,
    save_calibration,
)


def synthetic(noise=0.002, seed=0):
    """9 pontos × 20 amostras; features são função linear do ponto + ruído."""
    rng = np.random.default_rng(seed)
    points = [(x, y) for x in (153, 960, 1766) for y in (86, 540, 993)]
    basis = rng.normal(size=(2, N_FEATURES))
    xs, ys, groups = [], [], []
    for i, (px, py) in enumerate(points):
        for _ in range(20):
            xs.append(
                px / 1920 * basis[0]
                + py / 1080 * basis[1]
                + rng.normal(size=N_FEATURES) * noise
            )
            ys.append((px, py))
            groups.append(i)
    return np.array(xs), np.array(ys, dtype=float), np.array(groups)


def fitted():
    x, y, _ = synthetic()
    model = GazeModel()
    model.fit(x, y)
    return model, x, y


def test_fit_recovers_points():
    model, x, y = fitted()
    px, py = model.predict(x[0])
    assert math.hypot(px - y[0][0], py - y[0][1]) < 15


def test_leave_one_point_out_is_small():
    x, y, g = synthetic()
    assert leave_one_point_out(x, y, g) < 40


def test_leave_one_point_out_grows_with_noise():
    x1, y1, g1 = synthetic(noise=0.002)
    x2, y2, g2 = synthetic(noise=0.2)
    assert leave_one_point_out(x2, y2, g2) > leave_one_point_out(x1, y1, g1)


def test_constant_feature_does_not_break_fit():
    x, y, _ = synthetic()
    x[:, 3] = 0.5
    model = GazeModel()
    model.fit(x, y)
    px, py = model.predict(x[0])
    assert math.isfinite(px) and math.isfinite(py)


def calibration():
    model, _, _ = fitted()
    return Calibration(1920, 1080, "2026-11-12T10:00:00", 42.5, model)


def test_roundtrip(tmp_path):
    path = tmp_path / "gaze.json"
    cal = calibration()
    save_calibration(path, cal)
    back = load_calibration(path)
    assert back is not None
    assert (back.width, back.height, back.error_px) == (1920, 1080, 42.5)
    assert back.created == cal.created
    _, x, _ = fitted()
    assert back.model.predict(x[5]) == pytest.approx(cal.model.predict(x[5]), abs=1e-6)


def test_saved_file_is_private(tmp_path):
    path = tmp_path / "gaze.json"
    save_calibration(path, calibration())
    assert path.stat().st_mode & 0o777 == 0o600


def test_load_missing_returns_none(tmp_path):
    assert load_calibration(tmp_path / "nope.json") is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "[]",
        '{"version": 99}',
        '{"version": 1, "width": 1920, "height": 1080, "created": "x", "error_px": 1, '
        '"mean": [0], "std": [1], "weights": [[0, 0]]}',
    ],
)
def test_load_bad_file_returns_none(tmp_path, text):
    path = tmp_path / "gaze.json"
    path.write_text(text)
    assert load_calibration(path) is None


def test_load_non_numeric_returns_none(tmp_path):
    path = tmp_path / "gaze.json"
    save_calibration(path, calibration())
    data = json.loads(path.read_text())
    data["mean"][0] = "x"
    path.write_text(json.dumps(data))
    assert load_calibration(path) is None


def test_saved_file_has_only_numbers_and_metadata(tmp_path):
    path = tmp_path / "gaze.json"
    save_calibration(path, calibration())
    data = json.loads(path.read_text())
    assert set(data) == {
        "version", "width", "height", "created", "error_px", "mean", "std", "weights",
    }
    assert data["version"] == CALIBRATION_VERSION


def test_from_dict_rejects_wrong_shapes():
    with pytest.raises(ValueError):
        GazeModel.from_dict({"mean": [0], "std": [1], "weights": [[0, 0]]})
