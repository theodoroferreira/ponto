"""Engine: wires audio, transcription, context and answers to the extension."""

from __future__ import annotations

import asyncio
import collections
import contextlib
import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .answer import answer_ask, answer_auto, summarize
from .audio import AudioSource
from .config import ASSISTANT_ALIASES, Config
from .context import SessionContext
from .i18n import Message, message_of, msg, to_wire
from .llm import LLM, FinalError, RouterLLM
from .store import Assistant, builtin_assistants
from .transcribe import Speaker, Transcriber, Utterance, is_echo

if TYPE_CHECKING:
    from .tracker import Source, Tracker

log = logging.getLogger(__name__)

ERROR_MAX = 80
SPEECH_WORDS = 30  # the panel only needs the last few
NO_KEY_ERROR = msg("error.no_key")
NO_TRANSCRIBE_KEY_ERROR = msg("error.listen_needs_gemini")
UI_ACTIONS = frozenset({"gaze-toggle", "calibrate"})


@dataclass
class LoadedConfig:
    cfg: Config
    key: str | None  # Gemini's, the only one that transcribes
    resume: str
    assistants: list[Assistant]
    llm: LLM | None = None
    transcriber: Transcriber | None = None
    open_camera: Callable[[], Awaitable[Source]] | None = None


@dataclass
class _Job:
    kind: str  # "ask" | "auto"
    utterance: Utterance | None = None


def _pos_int(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _number(value: object) -> float | None:
    if type(value) in (int, float) and math.isfinite(value):
        return value
    return None


def _short(exc: BaseException) -> str:
    text = message_of(exc)
    if isinstance(text, Message):
        return text
    text = f"{type(exc).__name__}: {text}".replace("\n", " ")
    return text if len(text) <= ERROR_MAX else text[: ERROR_MAX - 1] + "…"


class Engine:
    def __init__(
        self,
        cfg: Config,
        llm: LLM | None,
        transcriber: Transcriber | None,
        audio_factory: Callable[[str], AudioSource],
        send: Callable[[dict], Awaitable[None]],
        backoff: Sequence[float] = (1, 2, 4),
        resume: str = "",
        tracker_factory: Callable[[Callable[[], Awaitable[None]]], Tracker] | None = None,
        assistants: Sequence[Assistant] | None = None,
        loader: Callable[[], LoadedConfig] | None = None,
        key: str | None = "",
        screenshot_dir: Path | None = None,
    ) -> None:
        self.cfg = cfg
        self.resume = resume
        self.llm = llm
        self.ctx = SessionContext()
        self._transcriber = transcriber
        self._audio_factory = audio_factory
        self._send = send
        self._backoff = tuple(backoff) or (1,)
        self._loader = loader
        self._key = key
        self._screenshot_dir = Path(screenshot_dir) if screenshot_dir is not None else None

        self._assistants: list[Assistant] = (
            list(assistants) if assistants is not None else builtin_assistants()
        )
        self._listening = False
        self._mic = True
        self._busy = False
        self._panel_connected = False
        self._assistant = self._resolve_assistant_id(cfg.assistant)
        self._errors: dict[str, str] = {}
        self._check_keys()

        self._queue: asyncio.Queue[_Job] = asyncio.Queue()
        self._current: asyncio.Task | None = None
        self._next_id = 1
        self._pipelines: dict[Speaker, asyncio.Task] = {}
        self._sources: dict[Speaker, AudioSource] = {}
        self._recent: collections.deque[Utterance] = collections.deque(maxlen=20)
        self._tracker = tracker_factory(self._emit_state) if tracker_factory else None

    def _check_keys(self) -> None:
        """Show at once that answers cannot work, instead of on the first question."""
        error = None
        if self.llm is None:
            error = NO_KEY_ERROR
        elif isinstance(self.llm, RouterLLM):
            error = self.llm.missing_key(self.cfg.answer_model, self.cfg.auto_model)
        if error is None:
            self._errors.pop("api_key", None)
        else:
            self._errors["api_key"] = error

    def _resolve_assistant_id(self, name: str | None) -> str:
        norm = ASSISTANT_ALIASES.get(name, name) if isinstance(name, str) else None
        ids = {a.id for a in self._assistants}
        if norm and norm in ids:
            return norm
        if "mixed" in ids:
            return "mixed"
        return self._assistants[0].id if self._assistants else "mixed"

    def _current_assistant(self) -> Assistant | str:
        for a in self._assistants:
            if a.id == self._assistant:
                return a
        for a in self._assistants:
            if a.id == "mixed":
                return a
        return self._assistant

    # ---- state -------------------------------------------------------------

    def state(self) -> dict:
        error = next(iter(self._errors.values()), None)
        return {
            "type": "state",
            "listening": self._listening,
            "mic": self._mic,
            "busy": self._busy,
            **to_wire("error", error),
            "assistant": self._assistant,
            "assistants": [a.public_dict() for a in self._assistants],
            "panel": self._panel_connected,
            "gaze": self._tracker.status if self._tracker else "off",
            **to_wire("gaze_detail", self._tracker.detail if self._tracker else None),
        }

    def idle(self) -> bool:
        return self._queue.empty() and (self._current is None or self._current.done())

    async def _emit_state(self) -> None:
        await self._send(self.state())

    async def _set_error(self, key: str, value: str | None) -> None:
        before = self.state()
        if value is None:
            self._errors.pop(key, None)
        else:
            self._errors[key] = value
        if self.state() != before:
            await self._emit_state()

    # ---- messages ----------------------------------------------------------

    async def handle(self, msg: dict) -> None:
        kind = msg["type"]
        if kind == "listen":
            await (self._start_listening() if msg.get("on") else self._stop_listening())
        elif kind == "mic":
            self._mic = bool(msg.get("on"))
            await self._emit_state()
        elif kind == "ask":
            self._load_screenshot(msg.get("screenshot_path"))
            await self._queue.put(_Job("ask"))
        elif kind == "cancel":
            await self._cancel_current()
        elif kind == "reset":
            while not self._queue.empty():
                self._queue.get_nowait()
            await self._cancel_current()
            self.ctx.reset()
            self._recent.clear()
        elif kind == "assistant":
            name = msg.get("assistant")
            name = ASSISTANT_ALIASES.get(name, name)
            if isinstance(name, str) and any(a.id == name for a in self._assistants):
                self._assistant = name
                await self._emit_state()
        elif kind == "gaze":
            await self._handle_gaze(msg)
        elif kind == "calibrate":
            await self._handle_calibrate(msg)
        elif kind == "reload":
            await self._reload()
        elif kind == "ui":
            action = msg.get("action")
            if action in UI_ACTIONS:
                await self._send({"type": "ui", "action": action})

    async def _reload(self) -> None:
        if self._loader is None:
            return
        try:
            bundle = self._loader()
        except Exception as exc:
            log.warning("config reload failed: %s", _short(exc))
            await self._set_error("config", _short(exc))
            return

        self._errors.pop("config", None)
        old_cfg = self.cfg
        old_key = self._key
        key_changed = bundle.key != old_key
        listen_changed = key_changed or (
            old_cfg.mic_source,
            old_cfg.desktop_source,
            old_cfg.transcribe_model,
            old_cfg.transcribe_path,
            old_cfg.silence_ms,
        ) != (
            bundle.cfg.mic_source,
            bundle.cfg.desktop_source,
            bundle.cfg.transcribe_model,
            bundle.cfg.transcribe_path,
            bundle.cfg.silence_ms,
        )
        camera_changed = bundle.cfg.camera != old_cfg.camera

        self.cfg = bundle.cfg
        self.resume = bundle.resume
        self._assistants = list(bundle.assistants)
        if bundle.cfg.assistant != old_cfg.assistant:
            self._assistant = self._resolve_assistant_id(bundle.cfg.assistant)
        else:
            self._assistant = self._resolve_assistant_id(self._assistant)

        self._key = bundle.key
        self.llm = bundle.llm
        if bundle.key is None:
            self._transcriber = None
        elif bundle.transcriber is not None:
            self._transcriber = bundle.transcriber
        self._errors.pop("llm", None)  # it came from the previous key or model
        self._check_keys()

        if listen_changed and self._listening:
            await self._stop_listening()
            if self._transcriber is not None:
                await self._start_listening()

        if camera_changed and self._tracker is not None and bundle.open_camera is not None:
            await self._tracker.set_camera_opener(bundle.open_camera)

        await self._emit_state()

    async def _handle_gaze(self, msg: dict) -> None:
        if self._tracker is None:
            return
        if not msg.get("on"):
            await self._tracker.set_on(False)
            return
        width, height = _pos_int(msg.get("width")), _pos_int(msg.get("height"))
        if width is None or height is None:
            log.warning("ignored gaze message without a valid monitor size")
            return
        await self._tracker.set_on(True, width, height)

    async def _handle_calibrate(self, msg: dict) -> None:
        if self._tracker is None:
            return
        action = msg.get("action")
        if action == "start":
            width, height = _pos_int(msg.get("width")), _pos_int(msg.get("height"))
            if width is not None and height is not None:
                samples = _pos_int(msg.get("samples"))
                if samples is not None:
                    await self._tracker.calibrate_start(width, height, samples=samples)
                else:
                    await self._tracker.calibrate_start(width, height)
                return
        elif action == "point":
            index = msg.get("index")
            x, y = _number(msg.get("x")), _number(msg.get("y"))
            if type(index) is int and index >= 0 and x is not None and y is not None:
                await self._tracker.calibrate_point(index, x, y)
                return
        elif action == "cancel":
            await self._tracker.calibrate_cancel()
            return
        elif action == "clear":
            await self._tracker.calibrate_clear()
            return
        log.warning("ignored calibrate message (action %r)", action)

    async def clients_changed(self, count: int) -> None:
        """With no extension connected nobody can see the dock: stop reading the camera."""
        prev = self._panel_connected
        self._panel_connected = count > 0
        if count == 0 and self._tracker is not None:
            await self._tracker.set_on(False)
            await self._tracker.calibrate_cancel()
        if self._panel_connected != prev:
            await self._emit_state()

    def _load_screenshot(self, path: str | None) -> None:
        if not path:
            return
        p = Path(path)
        if self._screenshot_dir is not None:
            try:
                resolved = p.resolve()
                allowed = self._screenshot_dir.resolve()
            except OSError:
                return
            if not resolved.is_relative_to(allowed) or resolved == allowed:
                log.warning("ignored screenshot outside %s", allowed)
                return
            p = resolved
        try:
            self.ctx.set_screenshot(p.read_bytes())
        except OSError as exc:
            log.warning("screenshot not readable: %s", exc.strerror)
        with contextlib.suppress(OSError):
            p.unlink()

    async def _cancel_current(self) -> None:
        task = self._current
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task})

    # ---- answers -----------------------------------------------------------

    async def run(self) -> None:
        while True:
            job = await self._queue.get()
            self._busy = True
            await self._emit_state()
            self._current = asyncio.create_task(self._answer(job))
            await asyncio.wait({self._current})
            self._current = None
            self._busy = False
            await self._emit_state()
            await self._maybe_compact()

    async def _answer(self, job: _Job) -> None:
        if self.llm is None:
            await self._set_error("api_key", NO_KEY_ERROR)
            return
        answer_id = self._next_id
        self._next_id += 1
        started = False
        parts: list[str] = []

        async def start() -> None:
            nonlocal started
            if not started:
                started = True
                await self._send({"type": "answer_start", "id": answer_id, "kind": job.kind})

        try:
            if job.kind == "ask":
                await start()
            for attempt in range(len(self._backoff) + 1):
                try:
                    async for chunk in self._stream(job):
                        await start()
                        parts.append(chunk)
                        await self._send({"type": "answer_delta", "id": answer_id, "text": chunk})
                    await self._set_error("llm", None)
                    break
                except asyncio.CancelledError:
                    raise
                except FinalError as exc:
                    log.warning("answer not possible: %s", _short(exc))
                    await self._set_error("llm", message_of(exc))
                    break
                except Exception as exc:
                    log.warning("answer attempt %d failed: %s", attempt + 1, _short(exc))
                    if parts or attempt == len(self._backoff):
                        await self._set_error("llm", _short(exc))
                        break
                    await asyncio.sleep(self._backoff[attempt])
        finally:
            if parts:
                self.ctx.add_answer(job.kind, "".join(parts))
            if started:
                with contextlib.suppress(Exception):
                    await self._send({"type": "answer_end", "id": answer_id})

    def _stream(self, job: _Job) -> AsyncIterator[str]:
        assert self.llm is not None
        asst = self._current_assistant()
        if job.kind == "ask":
            return answer_ask(self.llm, self.cfg, self.ctx, asst, self.resume)
        assert job.utterance is not None
        return answer_auto(self.llm, self.cfg, self.ctx, job.utterance, asst, self.resume)

    async def _maybe_compact(self) -> None:
        if self.llm is None:
            return
        if not self.ctx.needs_compaction(self.cfg.compact_token_limit):
            return
        old = self.ctx.old_text()
        if not old:
            return
        try:
            self.ctx.compact(await summarize(self.llm, self.cfg, old))
        except Exception as exc:
            log.warning("compaction failed: %s", _short(exc))

    # ---- listening ---------------------------------------------------------

    async def _start_listening(self) -> None:
        if self._listening:
            return
        if self._transcriber is None:
            await self._set_error("api_key", NO_TRANSCRIBE_KEY_ERROR)
            return
        self._listening = True
        await self._emit_state()
        for speaker, device in (
            ("interviewer", self.cfg.desktop_source),
            ("you", self.cfg.mic_source),
        ):
            self._pipelines[speaker] = asyncio.create_task(self._pipeline(speaker, device))

    async def _stop_listening(self) -> None:
        if not self._listening:
            return
        self._listening = False
        for source in list(self._sources.values()):
            await source.stop()
        tasks = list(self._pipelines.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._pipelines.clear()
        self._sources.clear()
        for speaker in ("interviewer", "you"):
            self._errors.pop(speaker, None)
        await self._emit_state()

    async def _pipeline(self, speaker: Speaker, device: str) -> None:
        failures = 0
        while self._listening:
            if self._transcriber is None:
                await self._set_error("api_key", NO_TRANSCRIBE_KEY_ERROR)
                return
            source = self._audio_factory(device)
            self._sources[speaker] = source
            try:
                await self._transcriber.run(
                    speaker,
                    self._chunks(speaker, source),
                    self._on_utterance,
                    self._on_partial if speaker == "you" else None,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("%s audio/transcription failed: %s", speaker, _short(exc))
                await self._set_error(speaker, _short(exc))
            finally:
                await source.stop()
            if not self._listening:
                return
            delay = self._backoff[min(failures, len(self._backoff) - 1)]
            failures += 1
            await asyncio.sleep(delay)

    async def _chunks(self, speaker: Speaker, source: AudioSource) -> AsyncIterator[bytes]:
        recovered = False
        async for chunk in source.chunks():
            if not recovered:
                recovered = True
                await self._set_error(speaker, None)
            if speaker == "you" and not self._mic:
                continue
            yield chunk

    async def _on_partial(self, text: str) -> None:
        """Your speech in progress, for the panel to follow the reading."""
        if self._mic:
            await self._send({"type": "speech", "text": " ".join(text.split()[-SPEECH_WORDS:])})

    async def _on_utterance(self, u: Utterance) -> None:
        if u.speaker == "you" and not self._mic:
            return
        if is_echo(u, self._recent):
            return
        if u.speaker == "interviewer":
            for mine in [r for r in self._recent if r.speaker == "you"]:
                if is_echo(mine, [u]):
                    self.ctx.remove_utterance(mine)
                    self._recent.remove(mine)
        self._recent.append(u)
        self.ctx.add_utterance(u)
        if u.speaker == "interviewer":
            await self._queue.put(_Job("auto", u))

    async def close(self) -> None:
        if self._tracker is not None:
            await self._tracker.close()
        await self._stop_listening()
        while not self._queue.empty():
            self._queue.get_nowait()
        await self._cancel_current()
