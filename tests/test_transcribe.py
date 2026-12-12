import asyncio
import contextlib

from google.genai import types

from ponto.config import Config
from ponto.transcribe import FakeTranscriber, GeminiTranscriber, Utterance, is_echo


async def _chunks(n):
    for _ in range(n):
        yield b"\x00" * 3200


async def test_fake_emits_script():
    got = []

    async def on_utt(u):
        got.append(u)

    t = FakeTranscriber({"interviewer": ["What is a hash map?", "Why?"]})
    await t.run("interviewer", _chunks(5), on_utt)
    assert [(u.speaker, u.text) for u in got] == [
        ("interviewer", "What is a hash map?"),
        ("interviewer", "Why?"),
    ]
    assert all(u.end >= u.start for u in got)


async def test_fake_with_no_script_for_speaker_emits_nothing():
    got = []

    async def on_utt(u):
        got.append(u)

    await FakeTranscriber({}).run("you", _chunks(2), on_utt)
    assert got == []


def _u(speaker, text, end):
    return Utterance(speaker, text, end - 1.0, end)


def test_is_echo_true_for_near_duplicate():
    recent = [_u("interviewer", "what is the time complexity", 10.0)]
    assert is_echo(_u("you", "What is the time complexity?", 11.0), recent)


def test_is_echo_false_outside_window():
    recent = [_u("interviewer", "what is the time complexity", 10.0)]
    assert not is_echo(_u("you", "What is the time complexity?", 16.0), recent)


def test_is_echo_false_for_interviewer_speaker():
    recent = [_u("interviewer", "what is the time complexity", 10.0)]
    assert not is_echo(_u("interviewer", "what is the time complexity", 11.0), recent)


def test_is_echo_false_for_different_text():
    recent = [_u("interviewer", "what is the time complexity", 10.0)]
    assert not is_echo(_u("you", "I would use two pointers here", 11.0), recent)


def test_is_echo_ignores_your_own_previous_utterances():
    recent = [_u("you", "what is the time complexity", 10.0)]
    assert not is_echo(_u("you", "what is the time complexity", 11.0), recent)


class _FakeSession:
    """A live session that plays back server messages, then stays open in silence."""

    def __init__(self, contents):
        self._contents = contents

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def send_realtime_input(self, **kwargs):
        pass

    async def receive(self):
        for content in self._contents:
            yield types.LiveServerMessage(server_content=types.LiveServerContent(**content))
        await asyncio.Event().wait()


async def _utterances(contents, on_partial=None):
    """What GeminiTranscriber emits for these messages while the audio keeps coming."""
    transcriber = GeminiTranscriber("test-key", Config())
    session = _FakeSession(contents)
    transcriber._client = type("Client", (), {})()
    transcriber._client.aio = type("Aio", (), {})()
    transcriber._client.aio.live = type("Live", (), {"connect": lambda self, **kw: session})()
    got = []

    async def on_utt(u):
        got.append(u.text)

    async def endless():
        while True:
            yield b"\x00" * 3200
            await asyncio.sleep(0.01)

    with contextlib.suppress(asyncio.TimeoutError):
        await asyncio.wait_for(transcriber.run("interviewer", endless(), on_utt, on_partial), 0.2)
    return got


async def test_gemini_utterance_ends_at_generation_complete():
    # What gemini-3.5-transcribe-live sends (2026-12-11): no finished, no turn_complete.
    got = await _utterances(
        [
            {"interim_input_transcription": {"text": "Qual é o"}},
            {"input_transcription": {"text": "Qual é o orçamento?"}},
            {"generation_complete": True},
            {"input_transcription": {"text": "E o prazo?"}},
            {"generation_complete": True},
        ]
    )
    assert got == ["Qual é o orçamento?", "E o prazo?"]


async def test_gemini_utterance_is_not_repeated_when_several_end_signals_arrive():
    got = await _utterances(
        [
            {"input_transcription": {"text": "Qual é o "}},
            {"input_transcription": {"text": "orçamento?", "finished": True}},
            {"generation_complete": True},
            {"turn_complete": True},
        ]
    )
    assert got == ["Qual é o orçamento?"]


async def test_gemini_reports_partials_and_the_final_text():
    heard = []

    async def on_partial(text):
        heard.append(text)

    await _utterances(
        [
            {"interim_input_transcription": {"text": "Qual é"}},
            {"interim_input_transcription": {"text": "Qual é o"}},
            {"input_transcription": {"text": "Qual é o prazo?"}},
            {"generation_complete": True},
        ],
        on_partial,
    )
    assert heard == ["Qual é", "Qual é o", "Qual é o prazo?"]
