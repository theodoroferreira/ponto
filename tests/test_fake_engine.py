import asyncio
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "fake_engine", Path(__file__).parent.parent / "scripts" / "fake_engine.py"
)
fake_engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fake_engine)


def sweep(monkeypatch, calibrated):
    if calibrated:
        monkeypatch.setenv("PONTO_FAKE_CALIBRATED", "1")
    else:
        monkeypatch.delenv("PONTO_FAKE_CALIBRATED", raising=False)
    sent = []

    async def send(m):
        sent.append(m)

    async def on_change():
        pass

    return fake_engine.SweepTracker(send, on_change, rate=200, dwell=0.05, point_delay=0.001), sent


async def test_sweep_starts_uncalibrated(monkeypatch):
    t, sent = sweep(monkeypatch, calibrated=False)
    await t.set_on(True, 1920, 1080)
    assert t.status == "uncalibrated"
    await t.close()


async def test_sweep_sends_points_near_targets(monkeypatch):
    t, sent = sweep(monkeypatch, calibrated=True)
    await t.set_on(True, 1920, 1080)
    assert t.status == "tracking"
    await asyncio.sleep(0.03)
    await t.set_on(False)
    pts = [m for m in sent if m["type"] == "gaze_point"]
    assert pts and all(abs(p["x"] - 960) <= 40 and abs(p["y"] - 162) <= 40 for p in pts[:3])
    assert t.status == "off"
    await t.close()


async def test_sweep_calibration_then_tracking(monkeypatch):
    t, sent = sweep(monkeypatch, calibrated=False)
    await t.set_on(True, 1920, 1080)
    await t.calibrate_start(1920, 1080)
    assert t.status == "calibrating"
    for i in range(9):
        await t.calibrate_point(i, 10, 10)
        await asyncio.sleep(0.01)
    done = [m for m in sent if m.get("event") == "done"]
    assert done == [{"type": "calibration", "event": "done", "error_px": 120}]
    assert len([m for m in sent if m.get("event") == "point_done"]) == 9
    assert t.status == "tracking"
    await t.close()


async def test_read_aloud_sends_growing_speech():
    sent = []

    async def send(m):
        sent.append(m)

    await fake_engine.read_aloud(send, "um dois três quatro", words_per_second=200, every=0.01)
    assert [m["text"] for m in sent] == ["um dois", "um dois três quatro"]
    assert {m["type"] for m in sent} == {"speech"}


async def test_fake_engine_reads_automatic_answers_until_listening_stops(monkeypatch):
    monkeypatch.setattr(fake_engine, "READ_DELAY", 0.01)
    sent = []

    async def send(m):
        sent.append(m)

    eng = fake_engine.KeepingEngine(
        fake_engine.Config(), None, fake_engine.FakeTranscriber({}), lambda d: None, send
    )
    eng._listening = True
    await eng._send({"type": "answer_start", "id": 1, "kind": "auto"})
    await eng._send({"type": "answer_delta", "id": 1, "text": "palavra " * 50})
    await eng._send({"type": "answer_end", "id": 1})
    await asyncio.sleep(0.7)
    assert any(m["type"] == "speech" for m in sent)
    await eng.handle({"type": "listen", "on": False})
    count = len(sent)
    await asyncio.sleep(0.6)
    assert [m for m in sent[count:] if m["type"] == "speech"] == []
    await eng.close()
