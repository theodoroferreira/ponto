import base64
from types import SimpleNamespace as NS

import pytest

from ponto.llm import (
    ClaudeLLM,
    DeepSeekLLM,
    FakeLLM,
    FinalError,
    MissingKeyError,
    OpenAILLM,
    RouterLLM,
)

PNG = b"\x89PNG-data"
B64 = base64.b64encode(PNG).decode()


async def collect(agen):
    return [c async for c in agen]


async def aiter_of(items):
    for item in items:
        yield item


# ---- router ----------------------------------------------------------------


async def test_router_sends_each_model_to_its_provider():
    claude, gemini = FakeLLM([["c"]]), FakeLLM([["g"]])
    router = RouterLLM({"claude": claude, "gemini": gemini})
    assert await collect(router.stream("claude-opus-5-5", "s", "t", PNG)) == ["c"]
    assert await collect(router.stream("gemini-3.8-flash", "s", "t")) == ["g"]
    assert claude.calls == [
        {"model": "claude-opus-5-5", "system": "s", "text": "t", "has_image": True}
    ]
    assert [c["model"] for c in gemini.calls] == ["gemini-3.8-flash"]


async def test_router_names_the_provider_without_key():
    router = RouterLLM({"gemini": FakeLLM([])})
    with pytest.raises(MissingKeyError, match="sem chave de API do Claude"):
        await collect(router.stream("claude-opus-5-5", "s", "t"))
    assert router.missing_key("gemini-3.8-flash", "gpt-6-luna") == "sem chave de API do ChatGPT"
    assert router.missing_key("gemini-3.8-flash") is None


# ---- Claude ----------------------------------------------------------------


class FakeClaudeMessages:
    def __init__(self, chunks, stop_reason="end_turn"):
        self.kwargs = None
        self._chunks, self._stop = chunks, stop_reason

    def stream(self, **kwargs):
        self.kwargs = kwargs
        outer = self

        class Ctx:
            async def __aenter__(self):
                async def final():
                    return NS(stop_reason=outer._stop)

                return NS(text_stream=aiter_of(outer._chunks), get_final_message=final)

            async def __aexit__(self, *a):
                return False

        return Ctx()


def claude(chunks, stop_reason="end_turn"):
    plain, beta = FakeClaudeMessages(chunks, stop_reason), FakeClaudeMessages(chunks, stop_reason)
    llm = ClaudeLLM("k")
    llm._client = NS(messages=plain, beta=NS(messages=beta))
    return llm, plain, beta


async def test_claude_request_with_image_and_fallback():
    llm, plain, beta = claude(["a", "b"])
    assert await collect(llm.stream("claude-opus-5-5", "sys", "hi", PNG)) == ["a", "b"]
    kw = beta.kwargs
    assert plain.kwargs is None
    assert (kw["model"], kw["system"]) == ("claude-opus-5-5", "sys")
    assert kw["output_config"] == {"effort": "low"}
    assert kw["fallbacks"] == "default"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert "thinking" not in kw and "temperature" not in kw
    image, text = kw["messages"][0]["content"]
    assert image["source"] == {"type": "base64", "media_type": "image/png", "data": B64}
    assert text == {"type": "text", "text": "hi"}


async def test_claude_haiku_has_no_fallback_and_old_models_no_effort():
    llm, plain, beta = claude(["x"])
    await collect(llm.stream("claude-haiku-5-5", "sys", "hi"))
    assert beta.kwargs is None
    assert "fallbacks" not in plain.kwargs and plain.kwargs["output_config"] == {"effort": "low"}
    await collect(llm.stream("claude-haiku-4-5", "sys", "hi"))
    assert "output_config" not in plain.kwargs


async def test_claude_refusal_is_a_final_error():
    llm, _, _ = claude([], stop_reason="refusal")
    with pytest.raises(FinalError, match="Claude recusou"):
        await collect(llm.stream("claude-opus-5-5", "s", "t"))


# ---- ChatGPT ---------------------------------------------------------------


def fake_create(result):
    async def create(**kwargs):
        create.kwargs = kwargs
        return aiter_of(result)

    return create


def chatgpt(events):
    llm = OpenAILLM("k")
    create = fake_create(events)
    llm._client = NS(responses=NS(create=create))
    return llm, create


async def test_openai_request_and_text_deltas():
    llm, create = chatgpt(
        [
            NS(type="response.created"),
            NS(type="response.output_text.delta", delta="a"),
            NS(type="response.output_text.delta", delta="b"),
            NS(type="response.completed"),
        ]
    )
    assert await collect(llm.stream("gpt-6.2-sol", "sys", "hi", PNG)) == ["a", "b"]
    kw = create.kwargs
    assert (kw["model"], kw["instructions"]) == ("gpt-6.2-sol", "sys")
    assert kw["stream"] is True and kw["store"] is False
    assert kw["reasoning"] == {"effort": "low"}
    assert kw["input"][0]["content"] == [
        {"type": "input_image", "image_url": f"data:image/png;base64,{B64}"},
        {"type": "input_text", "text": "hi"},
    ]


async def test_openai_non_reasoning_models_get_no_effort():
    llm, create = chatgpt([])
    for model in ("gpt-4.1", "gpt-4o", "gpt-5-chat-latest"):
        await collect(llm.stream(model, "s", "t"))
        assert "reasoning" not in create.kwargs


async def test_openai_failure_and_refusal_raise():
    failed = NS(type="response.failed", response=NS(error=NS(message="quota")))
    with pytest.raises(RuntimeError, match="quota"):
        await collect(chatgpt([failed])[0].stream("gpt-6-luna", "s", "t"))
    with pytest.raises(RuntimeError, match="boom"):
        await collect(chatgpt([NS(type="error", message="boom")])[0].stream("gpt-6-luna", "s", "t"))
    with pytest.raises(FinalError, match="ChatGPT recusou"):
        await collect(
            chatgpt([NS(type="response.refusal.done", refusal="no")])[0].stream("gpt-6-luna", "s", "t")
        )


# ---- DeepSeek --------------------------------------------------------------


def deepseek(chunks):
    llm = DeepSeekLLM("k")
    create = fake_create(chunks)
    base_url = str(llm._client.base_url)
    llm._client = NS(chat=NS(completions=NS(create=create)))
    return llm, create, base_url


async def test_deepseek_request_and_chunks():
    delta = lambda text: NS(choices=[NS(delta=NS(content=text))])  # noqa: E731
    llm, create, base_url = deepseek([delta(None), delta("a"), NS(choices=[]), delta("b")])
    assert base_url.startswith("https://api.deepseek.com")
    assert await collect(llm.stream("deepseek-flash", "sys", "hi", PNG)) == ["a", "b"]
    kw = create.kwargs
    assert kw["stream"] is True
    assert kw["extra_body"] == {"thinking": {"type": "disabled"}}
    assert kw["messages"] == [
        {"role": "system", "content": "sys"},
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{B64}"}},
                {"type": "text", "text": "hi"},
            ],
        },
    ]


async def test_deepseek_text_only_model_rejects_screenshot_before_sending():
    llm, create, _ = deepseek([])
    with pytest.raises(FinalError, match="deepseek-v4-pro não lê imagem"):
        await collect(llm.stream("deepseek-v4-pro", "s", "t", PNG))
    assert not hasattr(create, "kwargs")
    await collect(llm.stream("deepseek-v4-pro", "s", "t"))
    assert create.kwargs["messages"][1] == {"role": "user", "content": "t"}
