"""Test an API key by listing the models it can use, for every provider.

Plain REST on purpose: the settings app runs on the system Python, without the SDKs.
The API key is ALWAYS passed in an HTTP header, never in the URL, and is scrubbed from
any error message so it cannot leak into logs or the UI.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from ..i18n import msg

_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
    "claude": "https://api.anthropic.com/v1/models?limit=1000",
    "chatgpt": "https://api.openai.com/v1/models",
    "deepseek": "https://api.deepseek.com/models",
}
# OpenAI lists everything it serves; these cannot answer a question in text.
_OPENAI_CHAT = re.compile(r"(gpt-|chatgpt-|o\d)")
_OPENAI_OTHER = re.compile(
    r"audio|realtime|live|transcribe|tts|image|instruct|search|codex|deep-research|whisper"
)


@dataclass(frozen=True)
class ModelListResult:
    ok: bool
    models: list[str]
    error: str = ""


def _scrub(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "***")
    return text


def _auth_headers(provider: str, secret: str) -> dict[str, str]:
    if provider == "gemini":
        return {"x-goog-api-key": secret}
    if provider == "claude":
        return {"x-api-key": secret, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {secret}"}


def _usable(provider: str, model: str) -> bool:
    if provider == "chatgpt":
        return bool(_OPENAI_CHAT.match(model)) and not _OPENAI_OTHER.search(model)
    return model.startswith(f"{provider}-")


def _model_ids(payload: object) -> list[str]:
    """Gemini answers {"models": [{"name"}]}, the others {"data": [{"id"}]}."""
    if not isinstance(payload, dict):
        return []
    items = payload.get("models") or payload.get("data") or []
    names = [i.get("name") or i.get("id") for i in items if isinstance(i, dict)]
    return [n.removeprefix("models/") for n in names if isinstance(n, str)]


def list_models(
    api_key: str, provider: str = "gemini", *, opener=None, timeout: float = 10.0
) -> ModelListResult:
    secret = api_key.strip()
    if not secret:
        return ModelListResult(ok=False, models=[], error=msg("keys.test_empty"))
    req = urllib.request.Request(
        _URLS[provider],
        headers={**_auth_headers(provider, secret), "Accept": "application/json"},
        method="GET",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403):
            return ModelListResult(ok=False, models=[], error=msg("keys.test_refused_http", code=exc.code))
        return ModelListResult(ok=False, models=[], error=_scrub(f"HTTP {exc.code}", secret))
    except Exception as exc:
        return ModelListResult(ok=False, models=[], error=_scrub(type(exc).__name__, secret))

    models = [m for m in _model_ids(payload) if _usable(provider, m)]
    models.sort(reverse=True)
    return ModelListResult(ok=True, models=models)
