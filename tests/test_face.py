import math

import pytest

from ponto.camera import FRAME_BYTES
from ponto.face import FaceEstimator, eye_features, model_path, resolve_model_path


def approx(t):
    return pytest.approx(t, abs=1e-6)


def test_eye_features_centred():
    out = eye_features((0, 0), (1, 0), (0.5, -0.1), (0.5, 0.1), (0.5, 0))
    assert out == approx((0.0, 0.0, 0.2))


def test_eye_features_looking_inward():
    h, _, _ = eye_features((0, 0), (1, 0), (0.5, -0.1), (0.5, 0.1), (0.7, 0))
    assert h == approx(0.2)


def test_eye_features_follow_head_roll():
    h, v, _ = eye_features((0, 0), (0, 1), (0.1, 0.5), (-0.1, 0.5), (0, 0.7))
    assert (h, v) == approx((0.2, 0.0))


def test_eye_features_degenerate_eye():
    out = eye_features((0.3, 0.3), (0.3, 0.3), (0.3, 0.3), (0.3, 0.3), (0.4, 0.2))
    assert all(math.isfinite(v) for v in out)


def test_model_path_uses_xdg_data_home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert model_path() == tmp_path / "ponto" / "face_landmarker.task"


def test_resolve_model_path_prefers_env_then_user_then_system(monkeypatch, tmp_path):
    import ponto.face as face_mod

    user_dir = tmp_path / "xdg"
    sys_file = tmp_path / "sys" / "face_landmarker.task"
    env_file = tmp_path / "override.task"
    monkeypatch.setenv("XDG_DATA_HOME", str(user_dir))
    monkeypatch.delenv("PONTO_FACE_MODEL", raising=False)
    monkeypatch.setattr(face_mod, "SYSTEM_MODEL_PATH", sys_file)

    # Neither exists -> falls back to user path
    assert resolve_model_path() == user_dir / "ponto" / "face_landmarker.task"

    # System file exists (from .deb) -> uses system file
    sys_file.parent.mkdir(parents=True)
    sys_file.write_bytes(b"model")
    assert resolve_model_path() == sys_file

    # User file takes precedence over system file
    user_file = user_dir / "ponto" / "face_landmarker.task"
    user_file.parent.mkdir(parents=True)
    user_file.write_bytes(b"user-model")
    assert resolve_model_path() == user_file

    # Explicit env override wins over both
    monkeypatch.setenv("PONTO_FACE_MODEL", str(env_file))
    assert resolve_model_path() == env_file


def test_missing_model_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        FaceEstimator(tmp_path / "x.task")


@pytest.mark.skipif(not model_path().exists(), reason="modelo não instalado")
def test_blank_frame_has_no_face():
    est = FaceEstimator(model_path())
    try:
        assert est.features(bytes(FRAME_BYTES)) is None
    finally:
        est.close()
