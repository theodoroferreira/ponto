import pytest

from ponto.answer import (
    ASK_PROMPTS,
    ASK_SYSTEM,
    AUTO_PROMPTS,
    AUTO_SYSTEM,
    LEETCODE_SYSTEM,
    TECH_CANDIDATE_SYSTEM,
    UMPIRE,
    answer_ask,
    answer_auto,
    summarize,
)
from ponto.config import Config
from ponto.context import SessionContext
from ponto.llm import FakeLLM
from ponto.transcribe import Utterance

U = Utterance("interviewer", "Why is that O(n)?", 0.0, 1.0)


async def collect(ait):
    return "".join([x async for x in ait])


async def test_ask_sends_screenshot_and_model():
    llm = FakeLLM([["Use a ", "hash map."]])
    ctx = SessionContext()
    ctx.set_screenshot(b"PNG")
    assert await collect(answer_ask(llm, Config(), ctx)) == "Use a hash map."
    call = llm.calls[0]
    assert call["model"] == "gemini-3.8-flash" and call["has_image"]
    assert "Python" in call["system"]


async def test_ask_without_screenshot_has_no_image():
    llm = FakeLLM([["ok"]])
    await collect(answer_ask(llm, Config(), SessionContext()))
    assert llm.calls[0]["has_image"] is False


async def test_ask_includes_transcript():
    llm = FakeLLM([["ok"]])
    ctx = SessionContext()
    ctx.add_utterance(Utterance("interviewer", "No extra memory allowed.", 0, 1))
    await collect(answer_ask(llm, Config(), ctx))
    assert "Interviewer: No extra memory allowed." in llm.calls[0]["text"]


def test_system_prompts_pin_required_content():
    assert "# Answer" in TECH_CANDIDATE_SYSTEM
    assert "{default_language}" in TECH_CANDIDATE_SYSTEM
    assert "# Language Detected" in LEETCODE_SYSTEM
    assert UMPIRE in LEETCODE_SYSTEM
    assert set(ASK_PROMPTS) == {"mixed", "tech-candidate", "leetcode"}
    assert set(AUTO_PROMPTS) == {"mixed", "tech-candidate", "leetcode"}
    for prompt in AUTO_PROMPTS.values():
        assert "SKIP" in prompt
        assert '"> "' not in prompt
        assert "never repeat" in prompt.lower()


UMPIRE_SECTIONS = ("# Understand", "# Match", "# Plan", "# Implement", "# Review", "# Evaluate")


def test_umpire_sections_in_order():
    positions = [UMPIRE.index(section) for section in UMPIRE_SECTIONS]
    assert positions == sorted(positions)
    # Spoken script, brute force before the optimum, constraint-driven complexity.
    assert "reads aloud" in UMPIRE and "first person" in UMPIRE
    assert "brute force first" in UMPIRE
    assert "n ≤ 10⁵ needs O(n log n)" in UMPIRE
    assert "Time: O(" in UMPIRE and "Space: O(" in UMPIRE
    # Adapts to the interview: interviewer requests win, no repeated steps, unblock.
    assert "The interviewer's requests win" in UMPIRE
    assert "# Unblock" in UMPIRE


def test_mixed_prompt_covers_both_modes():
    ask = ASK_PROMPTS["mixed"]
    # Coding problems: the shared UMPIRE script.
    assert ask.endswith(UMPIRE)
    assert "# Language Detected" in ask and "{default_language}" in ask
    for old in ("# Clarify Problem", "# Think aloud", "# Say it"):
        assert old not in ask
    # Spoken technical questions: a first-person answer the candidate can say.
    assert "# Answer" in ask and "first person" in ask
    auto = AUTO_PROMPTS["mixed"]
    assert "first person" in auto and "Time/Space" in auto and "hint" in auto


async def test_mixed_is_the_default_assistant():
    llm = FakeLLM([["ok"]])
    await collect(answer_ask(llm, Config(), SessionContext()))
    assert llm.calls[0]["system"].startswith(ASK_PROMPTS["mixed"].replace("{default_language}", "Python"))


async def test_unknown_assistant_falls_back_to_mixed():
    llm = FakeLLM([["SKIP"]])
    await collect(answer_auto(llm, Config(), SessionContext(), U, assistant="nope"))
    assert llm.calls[0]["system"].startswith(AUTO_PROMPTS["mixed"])


@pytest.mark.parametrize("assistant,expected", [
    ("mixed", "# Answer"),
    ("tech-candidate", "teleprompter"),
    ("leetcode", "# Language Detected: Pseudocode"),
])
async def test_ask_uses_selected_assistant_prompt(assistant, expected):
    llm = FakeLLM([["ok"]])
    await collect(answer_ask(llm, Config(assistant=assistant), SessionContext()))
    assert expected in llm.calls[0]["system"]


@pytest.mark.parametrize("chunks", [["SKIP"], ["SK", "IP"], ["  SKIP\n"], ["S", "K", "I", "P", " "]])
async def test_auto_skip_yields_nothing(chunks):
    llm = FakeLLM([chunks])
    assert await collect(answer_auto(llm, Config(), SessionContext(), U)) == ""


async def test_auto_uses_auto_model_and_mentions_utterance():
    llm = FakeLLM([["SKIP"]])
    await collect(answer_auto(llm, Config(), SessionContext(), U))
    assert llm.calls[0]["model"] == "gemini-3.5-flash-lite"
    assert "Why is that O(n)?" in llm.calls[0]["text"]


async def test_auto_answer_passes_through_unsplit():
    llm = FakeLLM([["Because it ", "scans the ", "array once."]])
    out = await collect(answer_auto(llm, Config(), SessionContext(), U))
    assert out == "Because it scans the array once."


async def test_auto_short_non_skip_reply_is_emitted():
    llm = FakeLLM([["Yes."]])
    assert await collect(answer_auto(llm, Config(), SessionContext(), U)) == "Yes."


async def test_auto_empty_stream_yields_nothing():
    llm = FakeLLM([[]])
    assert await collect(answer_auto(llm, Config(), SessionContext(), U)) == ""


async def test_summarize_returns_joined_text():
    llm = FakeLLM([["Asked about ", "hash maps."]])
    assert await summarize(llm, Config(), "Interviewer: ...") == "Asked about hash maps."
    assert llm.calls[0]["model"] == "gemini-3.5-flash-lite"


@pytest.mark.parametrize("assistant", ["mixed", "tech-candidate", "leetcode"])
async def test_every_prompt_forbids_latex(assistant):
    llm = FakeLLM([["ok"], ["SKIP"]])
    cfg = Config(assistant=assistant)
    await collect(answer_ask(llm, cfg, SessionContext()))
    await collect(answer_auto(llm, cfg, SessionContext(), U))
    for call in llm.calls:
        assert "Never use LaTeX" in call["system"]


RESUME = "Backend engineer at Acme (2022-2025): cut checkout latency 40% with Redis."


async def test_no_resume_means_no_resume_block():
    llm = FakeLLM([["ok"], ["SKIP"]])
    await collect(answer_ask(llm, Config(), SessionContext()))
    await collect(answer_auto(llm, Config(), SessionContext(), U))
    for call in llm.calls:
        assert "<RESUME>" not in call["system"]


@pytest.mark.parametrize("assistant", ["mixed", "tech-candidate", "leetcode"])
async def test_resume_reaches_every_ask_prompt(assistant):
    llm = FakeLLM([["ok"]])
    await collect(answer_ask(llm, Config(), SessionContext(), assistant, resume=RESUME))
    system = llm.calls[0]["system"]
    assert f"<RESUME>\n{RESUME}\n</RESUME>" in system
    assert "Never invent experience" in system
    assert "do not reply SKIP" not in system


@pytest.mark.parametrize("assistant", ["mixed", "tech-candidate", "leetcode"])
async def test_resume_auto_prompt_answers_background_questions(assistant):
    llm = FakeLLM([["I was a backend engineer at Acme."]])
    u = Utterance("interviewer", "Tell me about yourself.", 0, 1)
    out = await collect(answer_auto(llm, Config(), SessionContext(), u, assistant, resume=RESUME))
    assert out.startswith("I was a backend")
    system = llm.calls[0]["system"]
    assert RESUME in system and "do not reply SKIP" in system
    assert '"> "' not in system


@pytest.mark.parametrize("assistant", ["mixed", "tech-candidate", "leetcode"])
async def test_auto_prompt_answers_non_technical_questions(assistant):
    llm = FakeLLM([["SKIP"]])
    await collect(answer_auto(llm, Config(), SessionContext(), U, assistant))
    system = llm.calls[0]["system"]
    assert "any question" in system and "not only technical" in system
    assert "never invent" in system.lower()
    assert "in my last job" in system  # the model made up past jobs without this example
    assert "only a short outline" in system  # nor describe a project nobody told it about


async def test_custom_assistant_uses_own_prompts_and_model_for_ask_only():
    from ponto.store import Assistant

    custom = Assistant(
        id="check",
        name="Checagem",
        short="Check",
        desc="",
        width="narrow",
        model="gemini-2.5-pro",
        menu=True,
        ask="Check claims in {default_language}.",
        auto="Auto check prompt.",
        builtin=False,
    )
    llm = FakeLLM([["ok"], ["> Q\nA"]])
    cfg = Config(default_language="Rust", answer_model="gemini-3.8-flash", auto_model="gemini-3.5-flash-lite")
    await collect(answer_ask(llm, cfg, SessionContext(), custom, resume=RESUME))
    await collect(answer_auto(llm, cfg, SessionContext(), U, custom, resume=RESUME))

    ask_call, auto_call = llm.calls
    assert ask_call["model"] == "gemini-2.5-pro"
    assert ask_call["system"].startswith("Check claims in Rust.")
    assert "Never use LaTeX" in ask_call["system"]
    assert RESUME in ask_call["system"]

    assert auto_call["model"] == "gemini-3.5-flash-lite"
    assert auto_call["system"].startswith("Auto check prompt.")
    assert "any question" in auto_call["system"]
    assert "Never use LaTeX" in auto_call["system"]
    assert RESUME in auto_call["system"]
