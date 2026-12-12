"""Who can answer: Gemini, Claude, ChatGPT and DeepSeek.

Stdlib only: the GTK settings app imports it from the system Python. The provider is
read from the model name, so config.toml and assistants only ever store a model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    company: str
    console: str  # where the user creates a key
    key_hint: str
    answer_model: str  # screenshot + ask
    auto_model: str  # automatic replies and summary
    models: tuple[str, ...]  # offered before a key test lists the real ones


PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="gemini",
        name="Gemini",
        company="Google",
        console="Google AI Studio",
        key_hint="AIza…",
        answer_model="gemini-3.8-flash",
        auto_model="gemini-3.5-flash-lite",
        models=(
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
            "gemini-2.5-pro",
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
        ),
    ),
    Provider(
        id="claude",
        name="Claude",
        company="Anthropic",
        console="Claude Console",
        key_hint="sk-ant-…",
        answer_model="claude-opus-5-5",
        auto_model="claude-haiku-5-5",
        models=("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"),
    ),
    Provider(
        id="chatgpt",
        name="ChatGPT",
        company="OpenAI",
        console="OpenAI Platform",
        key_hint="sk-…",
        answer_model="gpt-6.2-sol",
        auto_model="gpt-6-luna",
        models=("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"),
    ),
    Provider(
        id="deepseek",
        name="DeepSeek",
        company="DeepSeek",
        console="DeepSeek Platform",
        key_hint="sk-…",
        answer_model="deepseek-flash",
        auto_model="deepseek-flash",
        models=("deepseek-flash", "deepseek-v4-pro"),
    ),
)

_BY_ID = {p.id: p for p in PROVIDERS}
_OPENAI_MODEL = re.compile(r"(gpt-|chatgpt-|o\d)")
_TEXT_ONLY = ("deepseek-v4-pro",)


def is_provider(provider_id: object) -> bool:
    return isinstance(provider_id, str) and provider_id in _BY_ID


def get_provider(provider_id: str) -> Provider:
    return _BY_ID[provider_id]


def provider_of(model: str) -> str:
    """Provider id that serves `model`; names we do not recognise belong to Gemini."""
    if model.startswith("claude-"):
        return "claude"
    if model.startswith("deepseek-"):
        return "deepseek"
    if _OPENAI_MODEL.match(model):
        return "chatgpt"
    return "gemini"


def reads_images(model: str) -> bool:
    return not model.startswith(_TEXT_ONLY)
