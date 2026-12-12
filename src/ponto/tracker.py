"""Gaze tracker: camera on/off, calibration and gaze points for the extension.

One camera loop (an asyncio.Task) serves both tracking and calibration. The
face estimator runs off the event loop, one frame at a time. Nothing about
frames or gaze coordinates is logged.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from pathlib import Path
from typing import Protocol

import numpy as np

from .camera import CameraError
from .gaze import Calibration, GazeModel, leave_one_point_out, load_calibration, save_calibration
from .i18n import msg, to_wire

log = logging.getLogger(__name__)

SAMPLES_PER_POINT = 20
CALIBRATION_POINTS = 9
POINT_TIMEOUT_S = 6.0
NO_FACE_FRAMES = 8
MIN_GROUPS = 3

MODEL_MISSING = msg("camera.model_missing")
NO_FACE_REASON = msg("calibration.no_face")


class Source(Protocol):
    def frames(self) -> AsyncIterator[bytes]: ...
    async def stop(self) -> None: ...


class Estimator(Protocol):
    def features(self, frame: bytes) -> list[float] | None: ...
    def close(self) -> None: ...


class _Point:
    def __init__(self, index: int, x: float, y: float) -> None:
        self.index, self.x, self.y = index, x, y
        self.samples: list[list[float]] = []
        self.timer: asyncio.Task | None = None


class Tracker:
    def __init__(
        self,
        open_camera: Callable[[], Awaitable[Source]],
        estimator_factory: Callable[[], Estimator],
        calibration_path: Path,
        send: Callable[[dict], Awaitable[None]],
        on_change: Callable[[], Awaitable[None]],
        backoff: Sequence[float] = (1, 2, 4),
        point_timeout: float = POINT_TIMEOUT_S,
    ) -> None:
        self._open_camera = open_camera
        self._estimator_factory = estimator_factory
        self._path = Path(calibration_path)
        self._send = send
        self._on_change = on_change
        self._backoff = tuple(backoff) or (1,)
        self._point_timeout = point_timeout

        self._on = False
        self._width = 0
        self._height = 0
        self._cal: Calibration | None = None

        self._calibrating = False
        self._cal_size = (0, 0)
        self._samples_per_point = SAMPLES_PER_POINT
        self._xs: list[list[float]] = []
        self._ys: list[tuple[float, float]] = []
        self._groups: list[int] = []
        self._point: _Point | None = None
        self._finishing = False

        self._cam_task: asyncio.Task | None = None
        self._source: Source | None = None
        self._estimator: Estimator | None = None
        self._inflight: asyncio.Future | None = None
        self._cam_error: str | None = None
        self._opened = False
        self._no_face = 0
        self._closed = False

        self._reported: tuple[str, str | None] = ("off", None)

    # ---- state -------------------------------------------------------------

    def _valid(self) -> bool:
        cal = self._cal
        return cal is not None and (cal.width, cal.height) == (self._width, self._height)

    @property
    def status(self) -> str:
        if self._calibrating:
            return "calibrating"
        if not self._on:
            return "off"
        if not self._valid():
            return "uncalibrated"
        if self._cam_error is not None:
            return "no_camera"
        if self._no_face >= NO_FACE_FRAMES:
            return "no_face"
        return "tracking"

    @property
    def detail(self) -> str | None:
        return self._cam_error if self.status == "no_camera" else None

    async def _changed(self) -> None:
        now = (self.status, self.detail)
        if now != self._reported:
            self._reported = now
            await self._on_change()

    def _camera_wanted(self) -> bool:
        return not self._closed and (self._calibrating or (self._on and self._valid()))

    # ---- commands ----------------------------------------------------------

    async def set_on(self, on: bool, width: int = 0, height: int = 0) -> None:
        if self._closed:
            return
        if on:
            if not (self._on and (width, height) == (self._width, self._height)):
                self._on, self._width, self._height = True, int(width), int(height)
                if not self._calibrating:
                    self._cal = load_calibration(self._path)
        else:
            self._on = False
        await self._sync_camera()
        await self._changed()

    async def calibrate_start(self, width: int, height: int, samples: int | None = None) -> None:
        if self._closed:
            return
        self._cancel_point()
        self._calibrating = True
        self._cal_size = (int(width), int(height))
        if type(samples) is int and 1 <= samples <= 120:
            self._samples_per_point = samples
        else:
            self._samples_per_point = SAMPLES_PER_POINT
        self._xs, self._ys, self._groups = [], [], []
        await self._sync_camera()
        await self._changed()

    async def calibrate_point(self, index: int, x: float, y: float) -> None:
        if not self._calibrating or self._finishing:
            return
        self._cancel_point()
        point = _Point(int(index), float(x), float(y))
        point.timer = asyncio.create_task(self._point_deadline(point))
        self._point = point

    async def calibrate_cancel(self) -> None:
        if not self._calibrating:
            return
        await self._end_calibration()

    async def calibrate_clear(self) -> None:
        if self._closed:
            return
        with contextlib.suppress(OSError):
            self._path.unlink(missing_ok=True)
        self._cal = None
        if self._calibrating:
            await self._end_calibration()
        else:
            await self._sync_camera()
            await self._changed()
        await self._send({"type": "calibration", "event": "cleared"})

    async def set_camera_opener(self, open_camera: Callable[[], Awaitable[Source]]) -> None:
        self._open_camera = open_camera
        if self._cam_task is not None and not self._cam_task.done():
            await self._stop_camera()
            await self._sync_camera()
            await self._changed()

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cancel_point()
        self._calibrating = False
        await self._stop_camera()
        if self._inflight is not None:
            await asyncio.gather(self._inflight, return_exceptions=True)
        if self._estimator is not None:
            with contextlib.suppress(Exception):
                self._estimator.close()
            self._estimator = None

    # ---- calibration -------------------------------------------------------

    def _cancel_point(self) -> None:
        point, self._point = self._point, None
        if point is not None and point.timer is not None:
            if point.timer is not asyncio.current_task():
                point.timer.cancel()

    async def _point_deadline(self, point: _Point) -> None:
        timeout = self._point_timeout
        if self._samples_per_point > SAMPLES_PER_POINT:
            timeout = max(timeout, self._samples_per_point / 15.0 + 4.0)
        await asyncio.sleep(timeout)
        if self._point is point:
            await self._fail(NO_FACE_REASON)

    async def _fail(self, reason: str) -> None:
        log.info("calibration failed: %s", reason)
        await self._send({"type": "calibration", "event": "failed", **to_wire("reason", reason)})
        await self._end_calibration()

    async def _end_calibration(self) -> None:
        self._cancel_point()
        self._calibrating = False
        self._xs, self._ys, self._groups = [], [], []
        await self._sync_camera()
        await self._changed()

    async def _sample(self, feats: list[float]) -> None:
        point = self._point
        if point is None:
            return
        point.samples.append(feats)
        if len(point.samples) < self._samples_per_point:
            return
        self._cancel_point()
        self._xs.extend(point.samples)
        self._ys.extend([(point.x, point.y)] * len(point.samples))
        self._groups.extend([point.index] * len(point.samples))
        await self._send({"type": "calibration", "event": "point_done", "index": point.index})
        if point.index == CALIBRATION_POINTS - 1:
            await self._finish()

    async def _finish(self) -> None:
        if len(set(self._groups)) < MIN_GROUPS:
            await self._fail(msg("calibration.incomplete"))
            return
        self._finishing = True
        try:
            x = np.array(self._xs, dtype=float)
            y = np.array(self._ys, dtype=float)
            groups = np.array(self._groups)

            def fit() -> tuple[GazeModel, float]:
                model = GazeModel()
                model.fit(x, y)
                return model, leave_one_point_out(x, y, groups)

            try:
                model, error = await asyncio.to_thread(fit)
            except (np.linalg.LinAlgError, ValueError) as exc:
                log.warning("calibration fit failed: %s", exc)
                self._finishing = False
                await self._fail(msg("calibration.fit_failed"))
                return
            width, height = self._cal_size
            created = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            cal = Calibration(width, height, created, error, model)
            try:
                save_calibration(self._path, cal)
            except OSError as exc:
                log.warning("calibration not saved: %s", exc.strerror)
            self._cal = cal
            error_px = int(round(error)) if math.isfinite(error) else 9999
            log.info("calibration done (%dx%d)", width, height)
            await self._send({"type": "calibration", "event": "done", "error_px": error_px})
        finally:
            self._finishing = False
        await self._end_calibration()

    # ---- camera ------------------------------------------------------------

    async def _sync_camera(self) -> None:
        if self._camera_wanted():
            if self._cam_task is None or self._cam_task.done():
                self._cam_error = None
                self._opened = False
                self._no_face = 0
                self._cam_task = asyncio.create_task(self._camera_loop())
        else:
            await self._stop_camera()

    async def _stop_camera(self) -> None:
        task, self._cam_task = self._cam_task, None
        source = self._source
        if source is not None:
            with contextlib.suppress(Exception):
                await source.stop()
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._source = None
        self._cam_error = None
        self._no_face = 0

    async def _ensure_estimator(self) -> Estimator:
        if self._estimator is None:
            try:
                self._estimator = await asyncio.to_thread(self._estimator_factory)
            except FileNotFoundError as exc:
                raise CameraError(MODEL_MISSING) from exc
            except Exception as exc:  # MediaPipe failing to load the model
                raise CameraError(msg("camera.model_failed", detail=str(exc))) from exc
        return self._estimator

    async def _camera_loop(self) -> None:
        failures = 0
        me = asyncio.current_task()
        while self._camera_wanted() and self._cam_task is me:
            try:
                estimator = await self._ensure_estimator()
                source = await self._open_camera()
                self._source = source
                if not self._camera_wanted() or self._cam_task is not me:
                    await source.stop()
                    return
                async for frame in source.frames():
                    if self._cam_task is not me:
                        return
                    if not self._opened or self._cam_error is not None:
                        self._opened = True
                        self._cam_error = None
                        failures = 0
                        await self._changed()
                    feats = await self._estimate(estimator, frame)
                    if self._cam_task is not me:
                        return
                    await self._on_features(feats)
            except CameraError as exc:
                if self._cam_task is not me:
                    return
                log.warning("camera: %s", exc.detail)
                self._source = None
                self._opened = False
                if self._calibrating:
                    await self._fail(exc.detail)
                    if not self._camera_wanted():
                        return
                self._cam_error = exc.detail
                await self._changed()
            if self._cam_task is not me or not self._camera_wanted():
                return
            delay = self._backoff[min(failures, len(self._backoff) - 1)]
            failures += 1
            await asyncio.sleep(delay)

    async def _estimate(self, estimator: Estimator, frame: bytes) -> list[float] | None:
        loop = asyncio.get_running_loop()
        self._inflight = loop.run_in_executor(None, estimator.features, frame)
        try:
            return await asyncio.shield(self._inflight)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("face estimator failed: %s", type(exc).__name__)
            return None

    async def _on_features(self, feats: list[float] | None) -> None:
        if feats is None:
            self._no_face += 1
            await self._changed()
            return
        self._no_face = 0
        await self._changed()
        if self._calibrating:
            await self._sample(feats)
            return
        if self.status != "tracking" or self._cal is None:
            return
        x, y = self._cal.model.predict(feats)
        if not (math.isfinite(x) and math.isfinite(y)):
            return
        x = min(max(x, 0.0), self._width - 1.0)
        y = min(max(y, 0.0), self._height - 1.0)
        await self._send({"type": "gaze_point", "x": round(x, 1), "y": round(y, 1)})
