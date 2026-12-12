"""Streaming speech-to-text: finished utterances per audio source."""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from .config import Config

log = logging.getLogger(__name__)

Speaker = Literal["interviewer", "you"]
OnUtterance = Callable[["Utterance"], Awaitable[None]]
# Text of the speech in progress so far; each call replaces the previous one.
OnPartial = Callable[[str], Awaitable[None]]

# Live API audio-only sessions end at 15 min; reconnect a little before.
SESSION_SECONDS = 14 * 60


@dataclass(frozen=True)
class Utterance:
    speaker: Speaker
    text: str
    start: float  # time.monotonic()
    end: float


class Transcriber(Protocol):
    async def run(
        self,
        speaker: Speaker,
        chunks: AsyncIterator[bytes],
        on_utterance: OnUtterance,
        on_partial: OnPartial | None = None,
    ) -> None: ...


class FakeTranscriber:
    """Emits a fixed script of partials and utterances, one of each per consumed chunk."""

    def __init__(
        self, script: dict[str, list[str]], partials: dict[str, list[str]] | None = None
    ) -> None:
        self._script = {k: list(v) for k, v in script.items()}
        self._partials = {k: list(v) for k, v in (partials or {}).items()}

    async def run(
        self,
        speaker: Speaker,
        chunks: AsyncIterator[bytes],
        on_utterance: OnUtterance,
        on_partial: OnPartial | None = None,
    ) -> None:
        lines = self._script.get(speaker, [])
        partials = self._partials.get(speaker, [])
        async for _ in chunks:
            if partials and on_partial is not None:
                await on_partial(partials.pop(0))
            if lines:
                now = time.monotonic()
                await on_utterance(Utterance(speaker, lines.pop(0), now - 0.5, now))


_PUNCT = re.compile(r"[^\w\s]")


def _norm(text: str) -> str:
    return " ".join(_PUNCT.sub("", text.lower()).split())


def is_echo(
    u: Utterance, recent: Sequence[Utterance], window_s: float = 4.0, threshold: float = 0.8
) -> bool:
    """True when a mic utterance just repeats what the interviewer said (speaker bleed)."""
    if u.speaker != "you":
        return False
    mine = _norm(u.text)
    for other in recent:
        if other.speaker != "interviewer" or abs(u.end - other.end) >= window_s:
            continue
        if difflib.SequenceMatcher(None, mine, _norm(other.text)).ratio() >= threshold:
            return True
    return False


class GeminiTranscriber:
    """Transcribes one audio stream with a Gemini live session.

    Both configured paths use `client.aio.live.connect`; they differ only in the
    model and in whether the session must ask for an output modality.
    """

    def __init__(self, api_key: str, cfg: Config) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        self._cfg = cfg

    def _connect_config(self):
        from google.genai import types

        conf = dict(
            input_audio_transcription=types.AudioTranscriptionConfig(),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    silence_duration_ms=self._cfg.silence_ms
                )
            ),
        )
        if self._cfg.transcribe_path == "live-api":
            # Native audio models only answer in audio; that output is discarded.
            conf["response_modalities"] = [types.Modality.AUDIO]
        return types.LiveConnectConfig(**conf)

    async def run(
        self,
        speaker: Speaker,
        chunks: AsyncIterator[bytes],
        on_utterance: OnUtterance,
        on_partial: OnPartial | None = None,
    ) -> None:
        source = chunks.__aiter__()
        exhausted = asyncio.Event()
        while not exhausted.is_set():
            await self._one_session(speaker, source, on_utterance, on_partial, exhausted)

    async def _one_session(
        self, speaker, source, on_utterance, on_partial, exhausted
    ) -> None:
        from google.genai import types

        async with self._client.aio.live.connect(
            model=self._cfg.transcribe_model, config=self._connect_config()
        ) as session:
            deadline = time.monotonic() + SESSION_SECONDS

            async def pump() -> None:
                async for chunk in source:
                    await session.send_realtime_input(
                        audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                    )
                    if time.monotonic() >= deadline:
                        return
                exhausted.set()

            async def listen() -> None:
                parts: list[str] = []
                started: float | None = None
                async for msg in session.receive():
                    content = msg.server_content
                    if content is None:
                        continue
                    interim = content.interim_input_transcription
                    if on_partial is not None and interim is not None and interim.text:
                        await on_partial(interim.text)
                    tr = content.input_transcription
                    if tr is not None and tr.text:
                        started = started or time.monotonic()
                        parts.append(tr.text)
                        if on_partial is not None:
                            await on_partial("".join(parts))
                    # gemini-3.5-transcribe-live ends speech with generation_complete only.
                    finished = (
                        (tr is not None and tr.finished)
                        or content.generation_complete
                        or content.turn_complete
                    )
                    if finished and parts:
                        text = "".join(parts).strip()
                        now = time.monotonic()
                        if text:
                            await on_utterance(Utterance(speaker, text, started or now, now))
                        parts, started = [], None

            pump_task = asyncio.create_task(pump())
            listen_task = asyncio.create_task(listen())
            try:
                done, _ = await asyncio.wait(
                    {pump_task, listen_task}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()  # re-raise failures
                if listen_task in done:
                    raise ConnectionError("transcription session closed by server")
                await session.send_realtime_input(audio_stream_end=True)
                await asyncio.sleep(1.5)  # let the last utterance arrive
            finally:
                for task in (pump_task, listen_task):
                    task.cancel()
                await asyncio.gather(pump_task, listen_task, return_exceptions=True)
