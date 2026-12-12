import asyncio
import struct

import numpy as np
import pytest

from ponto.camera import CameraError
from ponto.gaze import N_FEATURES, Calibration, GazeModel, save_calibration
from ponto.tracker import CALIBRATION_POINTS, NO_FACE_FRAMES, SAMPLES_PER_POINT, Tracker

W, H = 1920, 1080
POINTS = [(960, 540), (153, 86), (1766, 86), (1766, 993), (153, 993),
          (960, 86), (1766, 540), (960, 993), (153, 540)]
BASIS = np.random.default_rng(7).normal(size=(2, N_FEATURES))
RNG = np.random.default_rng(1)


def features(point, noise=0.002):
    px, py = point
    return px / W * BASIS[0] + py / H * BASIS[1] + RNG.normal(size=N_FEATURES) * noise


def frame(point, noise=0.002):
    return struct.pack(f"{N_FEATURES}d", *features(point, noise))


NO_FACE = b""


class Scene:
    """What the fake camera is looking at; tests change it over time."""

    def __init__(self, point=None):
        self.point = point

    def frame(self):
        return NO_FACE if self.point is None else frame(self.point)


class FakeCamera:
    def __init__(self, frames=(), fail=None, hold=True, scene=None):
        self.items, self.fail, self.hold, self.scene = list(frames), fail, hold, scene
        self.stopped = False
        self.started = False

    async def frames_iter(self):
        self.started = True
        for f in self.items:
            if self.stopped:
                return
            await asyncio.sleep(0.001)
            yield f
        if not self.hold:
            raise CameraError("camera stopped sending video")
        while not self.stopped:
            await asyncio.sleep(0.001)
            if self.scene is not None and not self.stopped:
                yield self.scene.frame()

    def frames(self):
        return self.frames_iter()

    async def stop(self):
        self.stopped = True


class FakeEstimator:
    def __init__(self):
        self.closed = False

    def features(self, f):
        if not f:
            return None
        return list(struct.unpack(f"{N_FEATURES}d", f))

    def close(self):
        self.closed = True


class Harness:
    def __init__(self, tmp_path, cameras, calibrated=None, point_timeout=2.0, backoff=(0,),
                 estimator_factory=None):
        self.path = tmp_path / "gaze.json"
        if calibrated:
            save_calibration(self.path, make_calibration(*calibrated))
        self.cameras = list(cameras)
        self.opened = []
        self.sent = []
        self.changes = []
        self.estimators = []

        async def open_camera():
            cam = self.cameras.pop(0) if len(self.cameras) > 1 else self.cameras[0]
            if cam.fail:
                raise CameraError(cam.fail)
            self.opened.append(cam)
            return cam

        def factory():
            est = FakeEstimator()
            self.estimators.append(est)
            return est

        async def send(msg):
            self.sent.append(msg)

        async def on_change():
            self.changes.append((self.tracker.status, self.tracker.detail))

        self.tracker = Tracker(
            open_camera, estimator_factory or factory, self.path, send, on_change,
            backoff=backoff, point_timeout=point_timeout,
        )

    def of(self, kind, event=None):
        return [m for m in self.sent
                if m["type"] == kind and (event is None or m.get("event") == event)]


def make_calibration(width, height):
    xs, ys = [], []
    for p in POINTS:
        for _ in range(20):
            xs.append(features(p))
            ys.append(p)
    model = GazeModel()
    model.fit(np.array(xs), np.array(ys, dtype=float))
    return Calibration(width, height, "2026-11-12T10:00:00", 30.0, model)


async def until(cond, timeout=3.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.002)


@pytest.fixture
async def mk(tmp_path):
    made = []

    def build(*args, **kwargs):
        h = Harness(tmp_path, *args, **kwargs)
        made.append(h)
        return h

    yield build
    for h in made:
        await h.tracker.close()


async def test_starts_off(mk):
    h = mk([FakeCamera()])
    assert (h.tracker.status, h.tracker.detail) == ("off", None)


async def test_on_without_calibration_is_uncalibrated_and_camera_stays_closed(mk):
    h = mk([FakeCamera()])
    await h.tracker.set_on(True, W, H)
    await asyncio.sleep(0.02)
    assert h.tracker.status == "uncalibrated"
    assert h.opened == []
    assert h.changes[-1] == ("uncalibrated", None)


async def test_on_with_other_monitor_size_is_uncalibrated(mk):
    h = mk([FakeCamera()], calibrated=(W, H))
    await h.tracker.set_on(True, 2560, 1440)
    await asyncio.sleep(0.02)
    assert h.tracker.status == "uncalibrated"
    assert h.opened == []


async def test_corrupt_calibration_is_uncalibrated(mk, tmp_path):
    h = mk([FakeCamera()])
    h.path.write_text("{garbage")
    await h.tracker.set_on(True, W, H)
    assert h.tracker.status == "uncalibrated"


async def test_tracking_emits_points_inside_the_screen(mk):
    h = mk([FakeCamera([frame((-500, 5000))] * 3)], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: len(h.of("gaze_point")) >= 3)
    assert h.tracker.status == "tracking"
    p = h.of("gaze_point")[0]
    assert (p["x"], p["y"]) == (0, H - 1)


async def test_tracking_points_follow_the_face(mk):
    h = mk([FakeCamera([frame((1766, 86))] * 3)], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: len(h.of("gaze_point")) >= 3)
    p = h.of("gaze_point")[-1]
    assert abs(p["x"] - 1766) < 30 and abs(p["y"] - 86) < 30


async def test_no_face_after_eight_frames_then_recovers(mk):
    scene = Scene()
    cam = FakeCamera([frame((960, 540))] + [NO_FACE] * (NO_FACE_FRAMES - 1), scene=None)
    h = mk([cam], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await asyncio.sleep(0.05)
    assert h.tracker.status == "tracking"
    cam.scene = scene  # keeps yielding "no face"
    await until(lambda: h.tracker.status == "no_face")
    scene.point = (960, 540)
    await until(lambda: h.tracker.status == "tracking")


async def test_no_points_while_no_face(mk):
    h = mk([FakeCamera([NO_FACE] * 20)], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: h.tracker.status == "no_face")
    await asyncio.sleep(0.02)
    assert h.of("gaze_point") == []


async def test_off_closes_camera(mk):
    cam = FakeCamera([frame((960, 540))])
    h = mk([cam], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: len(h.of("gaze_point")) >= 1)
    await h.tracker.set_on(False)
    assert cam.stopped
    assert h.tracker.status == "off"
    n = len(h.of("gaze_point"))
    await asyncio.sleep(0.02)
    assert len(h.of("gaze_point")) == n


async def test_on_twice_opens_camera_once(mk):
    h = mk([FakeCamera([frame((960, 540))])], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await h.tracker.set_on(True, W, H)
    await until(lambda: len(h.of("gaze_point")) >= 1)
    await asyncio.sleep(0.02)
    assert len(h.opened) == 1


async def test_camera_error_sets_detail_and_retries(mk):
    h = mk([FakeCamera(fail="camera not found in PipeWire"),
            FakeCamera([frame((960, 540))])], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: len(h.of("gaze_point")) >= 1)
    assert ("no_camera", "camera not found in PipeWire") in h.changes
    assert (h.tracker.status, h.tracker.detail) == ("tracking", None)


async def test_camera_dies_midway_then_returns(mk):
    first = FakeCamera([frame((960, 540))] * 2, hold=False)
    second = FakeCamera([frame((960, 540))] * 2)
    h = mk([first, second], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: second.started and len(h.of("gaze_point")) >= 4)
    assert ("no_camera", "camera stopped sending video") in h.changes
    assert (h.tracker.status, h.tracker.detail) == ("tracking", None)


async def test_no_points_while_camera_is_down(mk):
    h = mk([FakeCamera(fail="camera not found in PipeWire")], calibrated=(W, H),
           backoff=(0.01,))
    await h.tracker.set_on(True, W, H)
    await until(lambda: h.tracker.status == "no_camera")
    await asyncio.sleep(0.05)
    assert h.of("gaze_point") == []
    assert h.tracker.status == "no_camera"


async def test_missing_model_reports_detail(mk):
    def factory():
        raise FileNotFoundError("face_landmarker.task")

    h = mk([FakeCamera([frame((960, 540))])], calibrated=(W, H), estimator_factory=factory,
           backoff=(0.01,))
    await h.tracker.set_on(True, W, H)
    await until(lambda: h.tracker.status == "no_camera")
    assert h.tracker.detail == "face model missing: run ./install.sh"


async def calibrate(h, scene, points=POINTS, start=True):
    if start:
        await h.tracker.calibrate_start(W, H)
    for i, p in enumerate(points):
        scene.point = p
        before = len(h.of("calibration", "point_done"))
        await h.tracker.calibrate_point(i, *p)
        await until(lambda: len(h.of("calibration", "point_done")) > before
                    or h.of("calibration", "failed"))
        if h.of("calibration", "failed"):
            return


async def test_full_calibration_saves_and_reports_error(mk):
    scene = Scene()
    h = mk([FakeCamera(scene=scene)])
    await h.tracker.set_on(True, W, H)
    assert h.tracker.status == "uncalibrated"
    await calibrate(h, scene)
    await until(lambda: h.of("calibration", "done"))
    assert [m["index"] for m in h.of("calibration", "point_done")] == list(range(9))
    done = h.of("calibration", "done")[0]
    assert isinstance(done["error_px"], int) and done["error_px"] < 60
    assert h.path.exists()
    assert ("calibrating", None) in h.changes
    await until(lambda: h.tracker.status == "tracking")


async def test_calibration_while_off_ends_off(mk):
    scene = Scene()
    cam = FakeCamera(scene=scene)
    h = mk([cam])
    await calibrate(h, scene)
    await until(lambda: h.of("calibration", "done"))
    await until(lambda: h.tracker.status == "off")
    assert cam.stopped
    assert h.of("gaze_point") == []


async def test_point_times_out_without_face(mk):
    h = mk([FakeCamera(scene=Scene())], point_timeout=0.05)
    await h.tracker.calibrate_start(W, H)
    await h.tracker.calibrate_point(0, 960, 540)
    await until(lambda: h.of("calibration", "failed"))
    failed = h.of("calibration", "failed")[0]
    assert failed["reason"] == "face not found"
    assert (failed["reason_code"], failed["reason_params"]) == ("calibration.no_face", {})
    assert not h.path.exists()
    await until(lambda: h.tracker.status == "off")


async def test_camera_error_during_calibration_fails_it(mk):
    h = mk([FakeCamera(fail="camera not found in PipeWire")])
    await h.tracker.calibrate_start(W, H)
    await until(lambda: h.of("calibration", "failed"))
    assert h.of("calibration", "failed")[0]["reason"] == "camera not found in PipeWire"
    assert h.tracker.status == "off"


async def test_cancel_saves_nothing_and_restores_status(mk):
    scene = Scene()
    h = mk([FakeCamera(scene=scene)])
    await h.tracker.set_on(True, W, H)
    await h.tracker.calibrate_start(W, H)
    await calibrate(h, scene, POINTS[:4], start=False)
    await h.tracker.calibrate_cancel()
    assert h.tracker.status == "uncalibrated"
    assert not h.path.exists()
    assert h.of("calibration", "done") == []


async def test_cancel_with_valid_calibration_returns_to_tracking(mk):
    scene = Scene((960, 540))
    h = mk([FakeCamera(scene=scene)], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await h.tracker.calibrate_start(W, H)
    assert h.tracker.status == "calibrating"
    await h.tracker.calibrate_cancel()
    await until(lambda: h.tracker.status == "tracking")


async def test_no_gaze_points_while_calibrating(mk):
    scene = Scene((960, 540))
    h = mk([FakeCamera(scene=scene)], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: h.of("gaze_point"))
    await h.tracker.calibrate_start(W, H)
    await asyncio.sleep(0.01)
    n = len(h.of("gaze_point"))
    await asyncio.sleep(0.03)
    assert len(h.of("gaze_point")) == n


async def test_point_without_start_is_ignored(mk):
    h = mk([FakeCamera(scene=Scene((960, 540)))])
    await h.tracker.calibrate_point(0, 960, 540)
    await asyncio.sleep(0.03)
    assert h.sent == []
    assert h.tracker.status == "off"
    assert h.opened == []


async def test_cancel_without_start_is_ignored(mk):
    h = mk([FakeCamera()])
    await h.tracker.calibrate_cancel()
    assert h.sent == [] and h.tracker.status == "off"


async def test_start_during_calibration_restarts(mk):
    scene = Scene()
    h = mk([FakeCamera(scene=scene)])
    await h.tracker.calibrate_start(W, H)
    # Wrong samples: the face looks at a corner while the point is the centre.
    scene.point = (1766, 993)
    await h.tracker.calibrate_point(0, 960, 540)
    await until(lambda: h.of("calibration", "point_done"))
    h.sent.clear()
    await calibrate(h, scene)
    await until(lambda: h.of("calibration", "done"))
    assert h.of("calibration", "done")[0]["error_px"] < 60
    from ponto.gaze import load_calibration
    cal = load_calibration(h.path)
    x, y = cal.model.predict(features((960, 540)))
    assert abs(x - 960) < 40 and abs(y - 540) < 40


async def test_samples_per_point_constant():
    assert SAMPLES_PER_POINT == 20 and CALIBRATION_POINTS == 9


async def test_close_stops_everything(mk):
    cam = FakeCamera(scene=Scene((960, 540)))
    h = mk([cam], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: h.of("gaze_point"))
    await h.tracker.close()
    assert cam.stopped
    assert all(e.closed for e in h.estimators) and h.estimators
    n = len(h.sent)
    await asyncio.sleep(0.02)
    assert len(h.sent) == n


async def test_calibrate_clear_deletes_file_and_stops_tracking(mk):
    cam = FakeCamera(scene=Scene((960, 540)))
    h = mk([cam], calibrated=(W, H))
    await h.tracker.set_on(True, W, H)
    await until(lambda: len(h.of("gaze_point")) >= 1)
    assert h.path.exists()
    await h.tracker.calibrate_clear()
    assert not h.path.exists()
    assert h.tracker.status == "uncalibrated"
    assert cam.stopped
    assert h.of("calibration", "cleared")


async def test_calibrate_start_custom_samples(mk):
    scene = Scene((960, 540))
    h = mk([FakeCamera(scene=scene)])
    await h.tracker.calibrate_start(W, H, samples=5)
    await h.tracker.calibrate_point(0, 960, 540)
    await until(lambda: h.of("calibration", "point_done"))
    assert len(h.tracker._xs) == 5


async def test_set_camera_opener_reopens_only_when_active(mk):
    cam1 = FakeCamera(scene=Scene((960, 540)))
    cam2 = FakeCamera(scene=Scene((960, 540)))
    h = mk([cam1], calibrated=(W, H))
    opened2 = []

    async def open2():
        opened2.append(True)
        return cam2

    # When off, changing camera opener does not open the camera.
    await h.tracker.set_camera_opener(open2)
    await asyncio.sleep(0.02)
    assert opened2 == []

    # Turn on with cam1-replaced-by-cam2, then swap again while active.
    await h.tracker.set_on(True, W, H)
    await until(lambda: len(opened2) == 1 and len(h.of("gaze_point")) >= 1)

    cam3 = FakeCamera(scene=Scene((960, 540)))
    opened3 = []

    async def open3():
        opened3.append(True)
        return cam3

    await h.tracker.set_camera_opener(open3)
    await until(lambda: len(opened3) == 1 and cam2.stopped)
