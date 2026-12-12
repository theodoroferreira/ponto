import asyncio

import pytest

from ponto.app import Engine
from ponto.audio import AudioError
from ponto.config import Config
from ponto.i18n import msg
from ponto.llm import FakeLLM
from ponto.transcribe import FakeTranscriber


class FakeSource:
    """Yields a few silent chunks; can fail on start or stay open until stopped."""

    def __init__(self, n=3, fail=False, hold=False):
        self.n, self.fail, self.hold = n, fail, hold
        self.stopped = asyncio.Event()

    async def chunks(self):
        if self.fail:
            raise AudioError(1)
        for _ in range(self.n):
            await asyncio.sleep(0.01)
            yield b"\x00" * 3200
        if self.hold:
            await self.stopped.wait()

    async def stop(self):
        self.stopped.set()


def make(replies=(), script=None, sources=None, cfg=None, resume="", tracker_factory=None, partials=None):
    sent = []

    async def send(m):
        sent.append(m)

    sources = sources if sources is not None else {}

    def audio_factory(device):
        maker = sources.get(device)
        return maker() if maker else FakeSource(hold=True)

    eng = Engine(
        cfg or Config(),
        FakeLLM(list(replies)),
        FakeTranscriber(script or {}, partials),
        audio_factory,
        send,
        backoff=(0, 0),
        resume=resume,
        tracker_factory=tracker_factory,
    )
    return eng, sent


async def settle(eng, sent, timeout=2.0):
    """Wait until the engine is idle (queue empty, nothing running)."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    await asyncio.sleep(0.05)
    while not eng.idle() and loop.time() < end:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.02)


def of(sent, *types):
    return [m for m in sent if m["type"] in types]


@pytest.fixture
async def running():
    engines = []

    async def start(*args, **kwargs):
        eng, sent = make(*args, **kwargs)
        task = asyncio.create_task(eng.run())
        engines.append((eng, task))
        await asyncio.sleep(0)
        return eng, sent

    yield start
    for eng, task in engines:
        await eng.close()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_ask_streams_start_delta_end(running):
    eng, sent = await running(replies=[["a", "b"]])
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    msgs = of(sent, "answer_start", "answer_delta", "answer_end")
    assert msgs == [
        {"type": "answer_start", "id": 1, "kind": "ask"},
        {"type": "answer_delta", "id": 1, "text": "a"},
        {"type": "answer_delta", "id": 1, "text": "b"},
        {"type": "answer_end", "id": 1},
    ]
    assert "Assistant: ab" in eng.ctx.render()


async def test_resume_survives_reset_and_reaches_ask(running):
    eng, sent = await running(replies=[["ok"]], resume="Worked at Acme.")
    await eng.handle({"type": "reset"})
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    assert "Worked at Acme." in eng.llm.calls[0]["system"]


async def test_ask_reads_and_deletes_screenshot(running, tmp_path):
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"PNGDATA")
    eng, sent = await running(replies=[["ok"]])
    await eng.handle({"type": "ask", "screenshot_path": str(shot)})
    await settle(eng, sent)
    assert eng.llm.calls[0]["has_image"] and eng.ctx.screenshot == b"PNGDATA"
    assert not shot.exists()


async def test_ask_with_missing_screenshot_still_answers(running, tmp_path):
    eng, sent = await running(replies=[["ok"]])
    await eng.handle({"type": "ask", "screenshot_path": str(tmp_path / "missing.png")})
    await settle(eng, sent)
    assert of(sent, "answer_end") == [{"type": "answer_end", "id": 1}]
    assert eng.llm.calls[0]["has_image"] is False


async def test_ask_rejects_screenshot_outside_allowed_dir(running, tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "sensitive.txt"
    outside.write_bytes(b"SECRET")
    eng, sent = await running(replies=[["ok"]])
    eng._screenshot_dir = allowed
    await eng.handle({"type": "ask", "screenshot_path": str(outside)})
    await settle(eng, sent)
    assert eng.llm.calls[0]["has_image"] is False
    assert outside.exists() and outside.read_bytes() == b"SECRET"


async def _listen(eng, sent):
    await eng.handle({"type": "listen", "on": True})
    await settle(eng, sent)


async def test_interviewer_utterance_triggers_auto(running):
    eng, sent = await running(replies=[["> What is O(n)?\nLinear."]], script={"interviewer": ["What is O(n)?"]})
    await _listen(eng, sent)
    assert of(sent, "answer_start") == [{"type": "answer_start", "id": 1, "kind": "auto"}]
    assert "Interviewer: What is O(n)?" in eng.ctx.render()


async def test_your_utterance_does_not_trigger(running):
    eng, sent = await running(script={"you": ["I think a hash map works."]})
    await _listen(eng, sent)
    assert of(sent, "answer_start") == [] and eng.llm.calls == []
    assert "You: I think a hash map works." in eng.ctx.render()


async def test_auto_skip_emits_no_answer_messages(running):
    eng, sent = await running(replies=[["SKIP"]], script={"interviewer": ["Can you hear me?"]})
    await _listen(eng, sent)
    assert of(sent, "answer_start", "answer_delta", "answer_end") == []
    assert len(eng.llm.calls) == 1


async def test_second_ask_queued_not_interleaved(running):
    eng, sent = await running(replies=[["1a", "1b", "1c"], ["2a"]])
    await eng.handle({"type": "ask", "screenshot_path": None})
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    seq = [(m["type"], m["id"]) for m in of(sent, "answer_start", "answer_delta", "answer_end")]
    assert seq == [
        ("answer_start", 1), ("answer_delta", 1), ("answer_delta", 1), ("answer_delta", 1),
        ("answer_end", 1), ("answer_start", 2), ("answer_delta", 2), ("answer_end", 2),
    ]


class SlowLLM(FakeLLM):
    async def stream(self, model, system, text, image_png=None):
        self.calls.append({"model": model, "has_image": False, "system": system, "text": text})
        n = len(self.calls)
        if n == 1:
            yield "slow"
            await asyncio.sleep(10)
        yield f"r{n}"


async def test_cancel_ends_current_and_runs_next(running):
    eng, sent = await running()
    eng.llm = SlowLLM([])
    await eng.handle({"type": "ask", "screenshot_path": None})
    await eng.handle({"type": "ask", "screenshot_path": None})
    await asyncio.sleep(0.05)
    await eng.handle({"type": "cancel"})
    await settle(eng, sent)
    seq = [(m["type"], m["id"]) for m in of(sent, "answer_start", "answer_end")]
    assert seq == [("answer_start", 1), ("answer_end", 1), ("answer_start", 2), ("answer_end", 2)]
    assert {"type": "answer_delta", "id": 2, "text": "r2"} in sent


async def test_reset_clears_queue_and_context(running):
    eng, sent = await running()
    eng.llm = SlowLLM([])
    eng.ctx.set_screenshot(b"PNG")
    await eng.handle({"type": "ask", "screenshot_path": None})
    await eng.handle({"type": "ask", "screenshot_path": None})
    await asyncio.sleep(0.05)
    await eng.handle({"type": "reset"})
    await settle(eng, sent)
    assert [m["id"] for m in of(sent, "answer_start")] == [1]
    assert of(sent, "answer_end") == [{"type": "answer_end", "id": 1}]
    assert eng.ctx.render() == "" and eng.ctx.screenshot is None


async def test_llm_failure_retries_then_reports_error(running):
    boom = RuntimeError("x" * 500)
    eng, sent = await running(replies=[boom, boom, boom])
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    assert len(eng.llm.calls) == 3
    errors = [m["error"] for m in of(sent, "state") if m["error"]]
    assert errors and all(len(e) <= 80 for e in errors)
    assert of(sent, "answer_end") == [{"type": "answer_end", "id": 1}]
    assert of(sent, "state")[-1]["busy"] is False


async def test_llm_failure_then_success_clears_error(running):
    eng, sent = await running(replies=[RuntimeError("down"), ["ok"]])
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    assert {"type": "answer_delta", "id": 1, "text": "ok"} in sent
    assert of(sent, "state")[-1]["error"] is None


async def test_audio_failure_sets_error_and_restarts(running):
    attempts = []

    def flaky():
        attempts.append(1)
        return FakeSource(fail=len(attempts) == 1, hold=True)

    cfg = Config()
    eng, sent = await running(sources={cfg.desktop_source: flaky}, cfg=cfg)
    await _listen(eng, sent)
    await asyncio.sleep(0.1)
    states = of(sent, "state")
    assert any(s["error"] for s in states)
    assert len(attempts) >= 2
    assert states[-1]["error"] is None and states[-1]["listening"] is True


async def test_echo_from_mic_is_dropped(running):
    eng, sent = await running(
        replies=[["SKIP"]],
        script={"interviewer": ["what is the time complexity"], "you": ["What is the time complexity?"]},
    )
    await _listen(eng, sent)
    assert "You:" not in eng.ctx.render()


class RoleLLM(FakeLLM):
    """Answers SKIP to auto prompts and SUMMARY to summary prompts."""

    async def stream(self, model, system, text, image_png=None):
        self.calls.append({"model": model, "system": system, "text": text, "has_image": False})
        yield "SUMMARY" if system.startswith("Summarize") else "SKIP"


async def test_compaction_runs_over_limit(running):
    cfg = Config(compact_token_limit=10)
    lines = [f"Question number {i} about arrays" for i in range(25)]
    eng, sent = await running(script={"interviewer": lines}, cfg=cfg,
                              sources={cfg.desktop_source: lambda: FakeSource(n=25, hold=True)})
    eng.llm = RoleLLM([])
    await _listen(eng, sent)
    for _ in range(300):  # wait for all 25 utterances, not just an idle moment
        if "number 24" in eng.ctx.render() or "SUMMARY" in eng.ctx.render():
            break
        await asyncio.sleep(0.01)
    await settle(eng, sent, timeout=3)
    assert "SUMMARY" in eng.ctx.render()
    assert "Question number 24" in eng.ctx.render()


async def test_echo_arriving_before_interviewer_is_removed(running):
    cfg = Config()
    eng, sent = await running(
        replies=[["SKIP"]],
        script={"you": ["What is the time complexity?"], "interviewer": ["what is the time complexity"]},
        cfg=cfg,
        sources={cfg.mic_source: lambda: FakeSource(n=1, hold=True),
                 cfg.desktop_source: lambda: FakeSource(n=3, hold=True)},
    )
    await eng.handle({"type": "listen", "on": True})
    await asyncio.sleep(0.1)
    await settle(eng, sent)
    assert "You:" not in eng.ctx.render()
    assert "Interviewer: what is the time complexity" in eng.ctx.render()


async def test_mic_off_ignores_your_utterances(running):
    eng, sent = await running(script={"you": ["secret thought"]})
    await eng.handle({"type": "mic", "on": False})
    await _listen(eng, sent)
    assert "secret thought" not in eng.ctx.render()
    assert of(sent, "state")[-1]["mic"] is False


async def test_your_partial_speech_is_sent(running):
    eng, sent = await running(partials={"you": ["eu comecei"]})
    await _listen(eng, sent)
    assert of(sent, "speech") == [{"type": "speech", "text": "eu comecei"}]


async def test_speech_carries_only_the_last_30_words(running):
    eng, sent = await running(partials={"you": [" ".join(f"w{i}" for i in range(40))]})
    await _listen(eng, sent)
    assert of(sent, "speech")[0]["text"].split() == [f"w{i}" for i in range(10, 40)]


async def test_interviewer_partials_are_not_sent(running):
    eng, sent = await running(partials={"interviewer": ["qual é"]})
    await _listen(eng, sent)
    assert of(sent, "speech") == []


async def test_partial_arriving_after_mute_is_not_sent(running):
    eng, sent = await running()
    await _listen(eng, sent)
    await eng.handle({"type": "mic", "on": False})
    await eng._on_partial("secret thought")
    assert of(sent, "speech") == []


async def test_listen_off_stops_sources(running):
    made = []

    def track():
        s = FakeSource(hold=True)
        made.append(s)
        return s

    cfg = Config()
    eng, sent = await running(sources={cfg.desktop_source: track, cfg.mic_source: track}, cfg=cfg)
    await _listen(eng, sent)
    await eng.handle({"type": "listen", "on": False})
    await settle(eng, sent)
    assert len(made) == 2 and all(s.stopped.is_set() for s in made)
    assert of(sent, "state")[-1]["listening"] is False


async def test_state_snapshot():
    eng, _ = make()
    st = eng.state()
    assert {k: v for k, v in st.items() if k != "assistants"} == {
        "type": "state",
        "listening": False,
        "mic": True,
        "busy": False,
        "error": None,
        "assistant": "mixed",
        "panel": False,
        "gaze": "off",
        "error_code": None,
        "error_params": None,
        "gaze_detail": None,
        "gaze_detail_code": None,
        "gaze_detail_params": None,
    }
    assert [a["id"] for a in st["assistants"]] == ["mixed", "tech-candidate", "leetcode"]
    for a in st["assistants"]:
        assert "ask" not in a and "auto" not in a


async def test_switch_assistant_updates_state_and_prompt(running):
    eng, sent = await running(replies=[["ok"]])
    await eng.handle({"type": "assistant", "assistant": "leetcode"})
    assert of(sent, "state")[-1]["assistant"] == "leetcode"
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    assert "# Language Detected: Pseudocode" in eng.llm.calls[0]["system"]


async def test_switch_to_old_default_name_selects_mixed(running):
    eng, sent = await running()
    await eng.handle({"type": "assistant", "assistant": "leetcode"})
    await eng.handle({"type": "assistant", "assistant": "default"})
    assert of(sent, "state")[-1]["assistant"] == "mixed"


class FakeTracker:
    def __init__(self, on_change):
        self.on_change = on_change
        self.calls = []
        self.status = "off"
        self.detail = None

    async def set_on(self, on, width=0, height=0):
        self.calls.append(("set_on", on, width, height))

    async def calibrate_start(self, width, height):
        self.calls.append(("start", width, height))

    async def calibrate_point(self, index, x, y):
        self.calls.append(("point", index, x, y))

    async def calibrate_cancel(self):
        self.calls.append(("cancel",))

    async def close(self):
        self.calls.append(("close",))


def with_tracker():
    holder = {}

    def factory(on_change):
        holder["t"] = FakeTracker(on_change)
        return holder["t"]

    eng, sent = make(tracker_factory=factory)
    return eng, sent, holder["t"]


async def test_state_has_gaze_fields():
    eng, _ = make()
    assert eng.state()["gaze"] == "off" and eng.state()["gaze_detail"] is None


async def test_gaze_messages_ignored_without_tracker():
    eng, sent = make()
    await eng.handle({"type": "gaze", "on": True, "width": 1920, "height": 1080})
    await eng.handle({"type": "calibrate", "action": "start", "width": 1920, "height": 1080})
    assert eng.state()["gaze"] == "off"


async def test_gaze_message_reaches_tracker():
    eng, _, t = with_tracker()
    await eng.handle({"type": "gaze", "on": True, "width": 1920, "height": 1080})
    await eng.handle({"type": "gaze", "on": False})
    assert t.calls == [("set_on", True, 1920, 1080), ("set_on", False, 0, 0)]


async def test_calibrate_messages_reach_tracker():
    eng, _, t = with_tracker()
    await eng.handle({"type": "calibrate", "action": "start", "width": 1920, "height": 1080})
    await eng.handle({"type": "calibrate", "action": "point", "index": 2, "x": 1766, "y": 86.5})
    await eng.handle({"type": "calibrate", "action": "cancel"})
    assert t.calls == [("start", 1920, 1080), ("point", 2, 1766, 86.5), ("cancel",)]


async def test_tracker_change_emits_state():
    eng, sent, t = with_tracker()
    t.status, t.detail = "no_camera", msg("camera.not_found")
    await t.on_change()
    st = of(sent, "state")[-1]
    assert (st["gaze"], st["gaze_detail"]) == ("no_camera", "camera not found in PipeWire")
    assert (st["gaze_detail_code"], st["gaze_detail_params"]) == ("camera.not_found", {})


@pytest.mark.parametrize("msg", [
    {"type": "gaze", "on": True, "width": "abc", "height": 1080},
    {"type": "gaze", "on": True, "width": 0, "height": 1080},
    {"type": "gaze", "on": True, "width": True, "height": 1080},
    {"type": "gaze", "on": True},
    {"type": "calibrate", "action": "point", "x": 1, "y": 2},
    {"type": "calibrate", "action": "point", "index": 0, "x": "a", "y": 2},
    {"type": "calibrate", "action": "point", "index": 0, "x": float("nan"), "y": 2},
    {"type": "calibrate", "action": "start", "width": 1920},
    {"type": "calibrate", "action": "explode"},
    {"type": "calibrate"},
])
async def test_bad_gaze_numbers_are_ignored(msg):
    eng, _, t = with_tracker()
    await eng.handle(msg)
    assert t.calls == []


async def test_last_client_gone_turns_tracking_off():
    eng, _, t = with_tracker()
    await eng.clients_changed(1)
    assert t.calls == []
    await eng.clients_changed(0)
    assert t.calls == [("set_on", False, 0, 0), ("cancel",)]


async def test_close_closes_tracker():
    eng, _, t = with_tracker()
    await eng.close()
    assert ("close",) in t.calls


async def test_reload_valid_updates_config_and_restarts_only_when_needed(running):
    from ponto.app import LoadedConfig
    from ponto.store import Assistant, builtin_assistants

    created_sources = []

    def make_source():
        s = FakeSource(hold=True)
        created_sources.append(s)
        return s

    custom = Assistant(
        id="check", name="Checagem", short="Check", desc="", width="narrow",
        model="gemini-2.5-pro", menu=True, ask="My custom prompt", auto="SKIP", builtin=False,
    )
    bundle = LoadedConfig(
        cfg=Config(answer_model="gemini-2.5-flash"),
        key="k1",
        resume="New resume",
        assistants=[*builtin_assistants(), custom],
        llm=FakeLLM([["custom-reply"]]),
    )

    eng, sent = await running(sources={"@DEFAULT_MONITOR@": make_source, "@DEFAULT_SOURCE@": make_source})
    eng._loader = lambda: bundle
    eng._key = "k1"

    await eng.handle({"type": "listen", "on": True})
    await asyncio.sleep(0.03)
    assert len(created_sources) == 2

    # Reload with only answer_model / resume / assistants changed: listening does NOT restart.
    await eng.handle({"type": "reload"})
    await asyncio.sleep(0.03)
    assert len(created_sources) == 2
    assert eng.cfg.answer_model == "gemini-2.5-flash"
    assert eng.resume == "New resume"
    assert any(a["id"] == "check" for a in of(sent, "state")[-1]["assistants"])

    # Switching to custom assistant uses its own prompt and model.
    await eng.handle({"type": "assistant", "assistant": "check"})
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    assert eng.llm.calls[0]["model"] == "gemini-2.5-pro"
    assert eng.llm.calls[0]["system"].startswith("My custom prompt")

    # Reload changing silence_ms DOES restart listening pipelines.
    bundle.cfg = Config(answer_model="gemini-2.5-flash", silence_ms=700)
    await eng.handle({"type": "reload"})
    await asyncio.sleep(0.03)
    assert len(created_sources) == 4
    assert created_sources[0].stopped.is_set() and created_sources[1].stopped.is_set()


async def test_reload_invalid_keeps_previous_config_and_reports_error(running):
    from ponto.config import ConfigError

    eng, sent = await running(cfg=Config(answer_model="keep-me"))

    def bad_loader():
        raise ConfigError("broken toml")

    eng._loader = bad_loader
    await eng.handle({"type": "reload"})
    assert eng.cfg.answer_model == "keep-me"
    assert "broken toml" in (of(sent, "state")[-1]["error"] or "")


async def test_engine_starts_without_key_and_recovers_on_reload():
    from ponto.app import LoadedConfig, NO_KEY_ERROR
    from ponto.store import builtin_assistants

    sent = []

    async def send(m):
        sent.append(m)

    eng = Engine(
        Config(),
        None,
        None,
        lambda d: FakeSource(hold=True),
        send,
        key=None,
    )
    assert eng.state()["error"] == NO_KEY_ERROR

    eng._loader = lambda: LoadedConfig(
        cfg=Config(),
        key="new-secret",
        resume="",
        assistants=builtin_assistants(),
        llm=FakeLLM([["ok"]]),
        transcriber=FakeTranscriber({}),
    )
    await eng.handle({"type": "reload"})
    assert eng.state()["error"] is None
    assert "new-secret" not in str(sent)


async def test_ui_message_forwarded_and_panel_flag_updated():
    eng, sent = make()
    await eng.clients_changed(1)
    assert of(sent, "state")[-1]["panel"] is True
    await eng.handle({"type": "ui", "action": "calibrate"})
    assert {"type": "ui", "action": "calibrate"} in sent
    await eng.handle({"type": "ui", "action": "invalid"})
    assert len(of(sent, "ui")) == 1
    await eng.clients_changed(0)
    assert of(sent, "state")[-1]["panel"] is False


async def test_missing_provider_key_is_shown_and_not_retried(running):
    from ponto.llm import RouterLLM

    eng, sent = await running(cfg=Config(answer_model="claude-opus-5-5"))
    eng.llm = RouterLLM({"gemini": FakeLLM([])})
    eng._backoff = (60,)  # a retry would hang the test
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    st = eng.state()
    assert st["error"] == "no API key for Claude"
    assert (st["error_code"], st["error_params"]) == ("error.missing_key", {"provider": "Claude"})


async def test_reload_reports_and_clears_missing_answer_key():
    from ponto.app import LoadedConfig
    from ponto.llm import RouterLLM
    from ponto.store import builtin_assistants

    eng, _ = make()

    def bundle(clients):
        return lambda: LoadedConfig(
            cfg=Config(answer_model="gpt-6.2-sol", auto_model="gpt-6-luna"),
            key="g",
            resume="",
            assistants=builtin_assistants(),
            llm=RouterLLM(clients),
            transcriber=FakeTranscriber({}),
        )

    eng._loader = bundle({"gemini": FakeLLM([])})
    await eng.handle({"type": "reload"})
    assert eng.state()["error"] == "no API key for ChatGPT"
    eng._loader = bundle({"gemini": FakeLLM([]), "chatgpt": FakeLLM([])})
    await eng.handle({"type": "reload"})
    assert eng.state()["error"] is None


async def test_provider_error_is_sent_raw_without_code(running):
    eng, sent = await running(replies=[RuntimeError("quota exceeded")] * 3)
    await eng.handle({"type": "ask", "screenshot_path": None})
    await settle(eng, sent)
    st = eng.state()
    assert st["error"] == "RuntimeError: quota exceeded"
    assert (st["error_code"], st["error_params"]) == (None, None)


async def test_broken_config_file_error_can_be_translated(tmp_path):
    from ponto.store import load_keys

    (tmp_path / "keys.json").write_text("[]")
    eng, _ = make()
    eng._loader = lambda: load_keys(tmp_path)
    await eng.handle({"type": "reload"})
    st = eng.state()
    assert st["error"] == f"{tmp_path}/keys.json: invalid format"
    assert (st["error_code"], st["error_params"]) == ("error.file_format", {"path": f"{tmp_path}/keys.json"})


async def test_answers_without_gemini_key_but_cannot_listen():
    from ponto.app import NO_TRANSCRIBE_KEY_ERROR, LoadedConfig
    from ponto.llm import RouterLLM
    from ponto.store import builtin_assistants

    eng, _ = make()
    eng._loader = lambda: LoadedConfig(
        cfg=Config(answer_model="claude-opus-5-5", auto_model="claude-haiku-5-5"),
        key=None,
        resume="",
        assistants=builtin_assistants(),
        llm=RouterLLM({"claude": FakeLLM([])}),
        transcriber=None,
    )
    await eng.handle({"type": "reload"})
    assert eng.state()["error"] is None
    await eng.handle({"type": "listen", "on": True})
    assert eng.state()["listening"] is False
    assert eng.state()["error"] == NO_TRANSCRIBE_KEY_ERROR
