"""Engine stand-in for testing the GNOME extension without network or API key.

Run: uv run python scripts/fake_engine.py
- ask: streams a fixed Markdown answer (80 ms per piece); keeps a copy of the
  screenshot as <name>.kept.png so you can check the panel is not in it.
- listen on: after ~2 s "the interviewer" asks one question, which gets an
  automatic answer. Then "you" read that answer aloud (3 words/s), so the
  panel has a voice to follow.
- gaze on: a fake gaze that rests 6 s at the top centre, bottom left and bottom
  right of the screen in turn, with ±40 px of noise. Starts uncalibrated
  unless PONTO_FAKE_CALIBRATED=1; the fake calibration always reports 120 px.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import shutil

from ponto.__main__ import config_path, serve
from ponto.app import SPEECH_WORDS, Engine, LoadedConfig
from ponto.config import Config, load_config, load_resume, resume_file
from ponto.store import builtin_assistants, load_assistants
from ponto.transcribe import FakeTranscriber

ANSWER = """\
**Approach:** hash map from value to index, one pass.

```python
def two_sum(nums, target):
    seen = {}
    for i, n in enumerate(nums):
        if target - n in seen:
            return [seen[target - n], i]
        seen[n] = i
```

- Each lookup is O(1), so one pass is enough.
- Storing *after* the check avoids pairing an element with itself.

Time: O(n)
Space: O(n)

- Edge cases: duplicates, negatives, no solution → `[]` & `<empty>`.
"""

AUTO = """\
Boa pergunta. Quando o orçamento já está comprometido, a prefeitura precisa escolher entre
remanejar verbas, pedir crédito suplementar ou adiar parte das obras previstas.

O remanejamento é o caminho mais rápido, porque depende apenas de decreto, mas costuma tirar
dinheiro de áreas menores, como cultura e esporte. O crédito suplementar passa pela câmara e
exige indicar de onde virá a receita, o que leva algumas semanas de negociação.

Já o adiamento parece indolor no começo, só que encarece os contratos: o reajuste anual dos
materiais continua correndo mesmo com a obra parada. No ano passado, duas escolas ficaram
vinte por cento mais caras exatamente por esse motivo.

O que eu perguntaria ao secretário é simples. Quais obras serão adiadas, quanto cada mês de
atraso custa aos cofres públicos e quem assinou essa decisão. Se ele responder apenas com o
valor total, vale insistir na lista detalhada, porque ela é pública e deveria estar no portal
da transparência desde março.

Por fim, eu mostraria um exemplo concreto do bairro, com nome de rua e data prometida. Assim
a conversa sai dos números e volta para quem espera a entrega.
"""

READ_DELAY = 1.0  # s between the end of an automatic answer and reading it


class CannedLLM:
    async def stream(self, model, system, text, image_png=None):
        if system.startswith("Summarize"):
            yield "Earlier: two-sum discussion."
            return
        body = AUTO if "latest line" in text else ANSWER
        for i in range(0, len(body), 12):
            await asyncio.sleep(0.08)
            yield body[i : i + 12]


class TickSource:
    def __init__(self) -> None:
        self._stop = asyncio.Event()

    async def chunks(self):
        while not self._stop.is_set():
            await asyncio.sleep(2.0)
            yield b"\x00" * 3200

    async def stop(self) -> None:
        self._stop.set()


async def read_aloud(send, text, words_per_second=3.0, every=0.5):
    """Sends what a microphone would hear from someone reading text, as it grows."""
    words = text.split()
    step = max(1, round(words_per_second * every))
    for end in range(step, len(words) + step, step):
        await asyncio.sleep(every)
        await send({"type": "speech", "text": " ".join(words[:end][-SPEECH_WORDS:])})


SWEEP = ((0.5, 0.15), (0.15, 0.8), (0.85, 0.8))


class SweepTracker:
    """Tracker stand-in: no camera, a gaze that moves between three spots."""

    def __init__(self, send, on_change, rate=15, dwell=6.0, point_delay=0.3):
        self._send, self._on_change = send, on_change
        self._rate, self._dwell, self._point_delay = rate, dwell, point_delay
        self._calibrated = os.environ.get("PONTO_FAKE_CALIBRATED") == "1"
        self._on = False
        self._calibrating = False
        self._size = (0, 0)
        self._task: asyncio.Task | None = None
        self._pending: set[asyncio.Task] = set()
        self.detail = None

    @property
    def status(self) -> str:
        if self._calibrating:
            return "calibrating"
        if not self._on:
            return "off"
        return "tracking" if self._calibrated else "uncalibrated"

    async def _update(self) -> None:
        running = self.status == "tracking"
        if running and self._task is None:
            self._task = asyncio.create_task(self._sweep())
        elif not running and self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        await self._on_change()

    async def _sweep(self) -> None:
        w, h = self._size
        per_spot = max(1, int(self._dwell * self._rate))
        while True:
            for fx, fy in SWEEP:
                for _ in range(per_spot):
                    x = min(max(fx * w + random.uniform(-40, 40), 0), w - 1)
                    y = min(max(fy * h + random.uniform(-40, 40), 0), h - 1)
                    await self._send({"type": "gaze_point", "x": round(x, 1), "y": round(y, 1)})
                    await asyncio.sleep(1 / self._rate)

    async def set_on(self, on, width=0, height=0):
        self._on = bool(on)
        if on:
            self._size = (width, height)
        await self._update()

    async def calibrate_start(self, width, height, samples=None):
        self._calibrating = True
        await self._update()

    async def calibrate_point(self, index, x, y):
        if not self._calibrating:
            return

        async def reply():
            await asyncio.sleep(self._point_delay)
            if not self._calibrating:
                return
            await self._send({"type": "calibration", "event": "point_done", "index": index})
            if index == 8:
                self._calibrated = True
                self._calibrating = False
                await self._send({"type": "calibration", "event": "done", "error_px": 120})
                await self._update()

        task = asyncio.create_task(reply())
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def calibrate_cancel(self):
        if self._calibrating:
            self._calibrating = False
            await self._update()

    async def calibrate_clear(self):
        self._calibrated = False
        self._calibrating = False
        await self._send({"type": "calibration", "event": "cleared"})
        await self._update()

    async def set_camera_opener(self, open_camera):
        pass

    async def close(self):
        self._on = self._calibrating = False
        for task in list(self._pending):
            task.cancel()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


class KeepingEngine(Engine):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._panel_send, self._send = self._send, self._send_and_read
        self._auto: dict[int, str] = {}  # automatic answers being written
        self._reading: asyncio.Task | None = None

    async def _send_and_read(self, msg: dict) -> None:
        await self._panel_send(msg)
        if msg["type"] == "answer_start" and msg["kind"] == "auto":
            self._auto[msg["id"]] = ""
        elif msg["type"] == "answer_delta" and msg["id"] in self._auto:
            self._auto[msg["id"]] += msg["text"]
        elif msg["type"] == "answer_end" and msg["id"] in self._auto:
            text = self._auto.pop(msg["id"])
            if self._listening and self._mic:
                self._stop_reading()
                self._reading = asyncio.create_task(self._read(text))

    async def _read(self, text: str) -> None:
        await asyncio.sleep(READ_DELAY)
        await read_aloud(self._panel_send, text)

    def _stop_reading(self) -> None:
        if self._reading is not None:
            self._reading.cancel()
            self._reading = None

    async def close(self) -> None:
        self._stop_reading()
        await super().close()

    async def handle(self, msg: dict) -> None:
        if msg["type"] == "reset" or (msg["type"] in ("listen", "mic") and not msg.get("on")):
            self._stop_reading()
        path = msg.get("screenshot_path") if msg["type"] == "ask" else None
        if path:
            try:
                shutil.copy(path, path.removesuffix(".png") + ".kept.png")
            except OSError as exc:
                logging.warning("could not keep screenshot: %s", exc)
        await super().handle(msg)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    def factory(send):
        script = {"interviewer": ["E se o orçamento já estiver comprometido?"]}
        llm = CannedLLM()
        transcriber = FakeTranscriber(script)

        def loader():
            cpath = config_path()
            cdir = cpath.parent
            assistants = load_assistants(cdir)
            cfg = load_config(cpath, assistants={a.id for a in assistants})
            resume = load_resume(resume_file(cfg, cdir))
            return LoadedConfig(
                cfg=cfg,
                key="fake",
                resume=resume,
                assistants=assistants,
                llm=llm,
                transcriber=transcriber,
            )

        return KeepingEngine(
            Config(),
            llm,
            transcriber,
            lambda d: TickSource(),
            send,
            tracker_factory=lambda on_change: SweepTracker(send, on_change),
            assistants=builtin_assistants(),
            loader=loader,
            key="fake",
        )

    asyncio.run(serve(factory))


if __name__ == "__main__":
    main()
