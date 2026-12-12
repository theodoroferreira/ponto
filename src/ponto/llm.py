"""Text generation backends, one per provider, and the router that picks one by model."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator, Mapping
from typing import Protocol

from .i18n import msg
from .providers import get_provider, provider_of, reads_images


class FinalError(Exception):
    """Trying again cannot help; the message is already written for the dock."""


class MissingKeyError(FinalError):
    pass


class LLM(Protocol):
    def stream(
        self, model: str, system: str, text: str, image_png: bytes | None = None
    ) -> AsyncIterator[str]: ...


class FakeLLM:
    """Replays scripted replies (one list of chunks per call); an Exception entry is raised."""

    def __init__(self, replies: list) -> None:
        self._replies = list(replies)
        self.calls: list[dict] = []

    async def stream(
        self, model: str, system: str, text: str, image_png: bytes | None = None
    ) -> AsyncIterator[str]:
        self.calls.append(
            {"model": model, "system": system, "text": text, "has_image": image_png is not None}
        )
        reply = self._replies.pop(0) if self._replies else []
        if isinstance(reply, Exception):
            raise reply
        for chunk in reply:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


class GeminiLLM:
    def __init__(self, api_key: str) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)

    async def stream(
        self, model: str, system: str, text: str, image_png: bytes | None = None
    ) -> AsyncIterator[str]:
        from google.genai import types

        parts = [types.Part.from_text(text=text)]
        if image_png is not None:
            parts.insert(0, types.Part.from_bytes(data=image_png, mime_type="image/png"))
        response = await self._client.aio.models.generate_content_stream(
            model=model,
            contents=[types.Content(role="user", parts=parts)],
            config=types.GenerateContentConfig(system_instruction=system),
        )
        async for chunk in response:
            if chunk.text:
                yield chunk.text


def _b64(image_png: bytes) -> str:
    return base64.b64encode(image_png).decode("ascii")


def _data_url(image_png: bytes) -> str:
    return f"data:image/png;base64,{_b64(image_png)}"


# The engine already retries with its own backoff, so the SDKs below do not.


class ClaudeLLM:
    # Declined requests are re-run by the API on the model Anthropic recommends.
    # Haiku has no such fallback.
    _FALLBACK = ("claude-opus-5", "claude-sonnet-5-5", "claude-fable-5")
    _NO_EFFORT = ("claude-haiku-4", "claude-sonnet-4-5", "claude-opus-4-1", "claude-3")
    _MAX_TOKENS = 32000

    def __init__(self, api_key: str) -> None:
        from anthropic import AsyncAnthropic

        self._client = AsyncAnthropic(api_key=api_key, max_retries=0)

    async def stream(
        self, model: str, system: str, text: str, image_png: bytes | None = None
    ) -> AsyncIterator[str]:
        content: list[dict] = [{"type": "text", "text": text}]
        if image_png is not None:
            source = {"type": "base64", "media_type": "image/png", "data": _b64(image_png)}
            content.insert(0, {"type": "image", "source": source})
        request: dict = {
            "model": model,
            "max_tokens": self._MAX_TOKENS,
            "system": system,
            "messages": [{"role": "user", "content": content}],
        }
        if not model.startswith(self._NO_EFFORT):
            request["output_config"] = {"effort": "low"}
        messages = self._client.messages
        if model.startswith(self._FALLBACK):
            messages = self._client.beta.messages
            request["betas"] = ["server-side-fallback-2026-07-01"]
            request["fallbacks"] = "default"
        async with messages.stream(**request) as response:
            async for chunk in response.text_stream:
                yield chunk
            final = await response.get_final_message()
        if final.stop_reason == "refusal":
            raise FinalError(msg("error.refused", provider="Claude"))


class OpenAILLM:
    _NO_EFFORT = ("gpt-3", "gpt-4", "chatgpt-")

    def __init__(self, api_key: str) -> None:
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(
            api_key=api_key, base_url="https://api.openai.com/v1", max_retries=0
        )

    async def stream(
        self, model: str, system: str, text: str, image_png: bytes | None = None
    ) -> AsyncIterator[str]:
        content: list[dict] = [{"type": "input_text", "text": text}]
        if image_png is not None:
            content.insert(0, {"type": "input_image", "image_url": _data_url(image_png)})
        request: dict = {
            "model": model,
            "instructions": system,
            "input": [{"role": "user", "content": content}],
            "stream": True,
            "store": False,  # screenshots and the résumé must not stay retrievable there
        }
        if not model.startswith(self._NO_EFFORT) and "-chat" not in model and "-pro" not in model:
            request["reasoning"] = {"effort": "low"}
        async for event in await self._client.responses.create(**request):
            if event.type == "response.output_text.delta":
                yield event.delta
            elif event.type == "response.refusal.done":
                raise FinalError(msg("error.refused", provider="ChatGPT"))
            elif event.type == "response.failed":
                error = event.response.error
                raise RuntimeError(error.message if error else msg("error.answer_failed"))
            elif event.type == "error":
                raise RuntimeError(event.message)


class DeepSeekLLM:
    """DeepSeek speaks the Chat Completions format, so it uses the OpenAI SDK."""

    def __init__(self, api_key: str) -> None:
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(
            api_key=api_key, base_url="https://api.deepseek.com", max_retries=0
        )

    async def stream(
        self, model: str, system: str, text: str, image_png: bytes | None = None
    ) -> AsyncIterator[str]:
        content: str | list[dict] = text
        if image_png is not None:
            if not reads_images(model):
                raise FinalError(msg("error.text_only_model", model=model))
            content = [
                {"type": "image_url", "image_url": {"url": _data_url(image_png)}},
                {"type": "text", "text": text},
            ]
        response = await self._client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            stream=True,
            extra_body={"thinking": {"type": "disabled"}},
        )
        async for chunk in response:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


LLM_CLASSES = {
    "gemini": GeminiLLM,
    "claude": ClaudeLLM,
    "chatgpt": OpenAILLM,
    "deepseek": DeepSeekLLM,
}


class RouterLLM:
    """Sends each call to the provider that serves its model."""

    def __init__(self, clients: Mapping[str, LLM]) -> None:
        self._clients = dict(clients)

    def missing_key(self, *models: str) -> str | None:
        """Error text for the first model whose provider has no key."""
        for model in models:
            provider = provider_of(model)
            if provider not in self._clients:
                return msg("error.missing_key", provider=get_provider(provider).name)
        return None

    async def stream(
        self, model: str, system: str, text: str, image_png: bytes | None = None
    ) -> AsyncIterator[str]:
        missing = self.missing_key(model)
        if missing:
            raise MissingKeyError(missing)
        async for chunk in self._clients[provider_of(model)].stream(
            model, system, text, image_png
        ):
            yield chunk
