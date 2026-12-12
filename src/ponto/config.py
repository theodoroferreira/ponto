"""Engine configuration: ~/.config/ponto/config.toml plus the API key from the environment."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass, fields
from pathlib import Path

TRANSCRIBE_PATHS = ("transcribe-live", "live-api")
ASSISTANTS = ("mixed", "tech-candidate", "leetcode")
# Earlier name of "mixed", still accepted in config files and from the extension.
ASSISTANT_ALIASES = {"default": "mixed"}


class ConfigError(Exception):
    pass


@dataclass
class Config:
    assistant: str = "mixed"
    answer_model: str = "gemini-3.8-flash"
    auto_model: str = "gemini-3.5-flash-lite"
    transcribe_model: str = "gemini-3.5-transcribe-live"
    transcribe_path: str = "transcribe-live"
    default_language: str = "Python"
    compact_token_limit: int = 50000
    silence_ms: int = 1200
    mic_source: str = "@DEFAULT_SOURCE@"
    desktop_source: str = "@DEFAULT_MONITOR@"
    resume_path: str = ""
    camera: str = "DroidCam"


def load_config(path: Path, assistants: Collection[str] | None = None) -> Config:
    try:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config()
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    types = {f.name: f.type for f in fields(Config)}
    for key, value in raw.items():
        if key not in types:
            raise ConfigError(f"unknown config key: {key}")
        want = int if types[key] == "int" else str
        if type(value) is not want:
            raise ConfigError(f"{key} must be {want.__name__}")
    cfg = Config(**raw)
    cfg.assistant = cfg.assistant.strip()
    if not cfg.assistant:
        raise ConfigError("assistant must not be empty")
    cfg.assistant = ASSISTANT_ALIASES.get(cfg.assistant, cfg.assistant)
    if assistants is not None and cfg.assistant not in assistants:
        cfg.assistant = "mixed"
    if not 300 <= cfg.silence_ms <= 2000:
        raise ConfigError("silence_ms must be between 300 and 2000")
    if cfg.compact_token_limit <= 0:
        raise ConfigError("compact_token_limit must be positive")
    if cfg.transcribe_path not in TRANSCRIBE_PATHS:
        raise ConfigError(f"transcribe_path must be one of {', '.join(TRANSCRIBE_PATHS)}")
    return cfg


RESUME_MAX_CHARS = 20000


def resume_file(cfg: Config, config_dir: Path) -> Path:
    """The configured résumé, or resume.md next to config.toml."""
    if cfg.resume_path:
        return Path(cfg.resume_path).expanduser()
    return config_dir / "resume.md"


def load_resume(path: Path) -> str:
    """Résumé text (Markdown or plain text); empty when the file does not exist."""
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    return text[:RESUME_MAX_CHARS]


def api_key(env: Mapping[str, str] = os.environ) -> str:
    key = env.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ConfigError("GEMINI_API_KEY is missing")
    return key
