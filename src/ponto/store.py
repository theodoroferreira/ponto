"""Persistent storage for config.toml edits, API keys (keys.json) and assistants (assistants.json).

Stdlib only (plus ponto.config / ponto.answer) so the GTK settings app can import it
from the system Python without the engine's virtualenv.
"""

from __future__ import annotations

import json
import os
import re
import stat
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path

from .answer import ASK_PROMPTS, AUTO_PROMPTS
from .config import Config, ConfigError, load_config
from .i18n import Message, msg, t
from .providers import is_provider

KEYS_VERSION = 1
ASSISTANTS_VERSION = 1
ASSISTANT_WIDTHS = ("narrow", "wide", "answer")

_CONFIG_FIELDS = {f.name: f.type for f in fields(Config)}
_EDITABLE_ASSISTANT_FIELDS = ("name", "short", "desc", "width", "model", "menu", "ask", "auto")


def _atomic_write_text(path: Path, text: str, mode: int | None = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None and path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)
    file_mode = 0o600 if mode is None else mode
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, file_mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, file_mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _format_toml_value(key: str, value: str | int) -> str:
    if key not in _CONFIG_FIELDS:
        raise ConfigError(f"unknown config key: {key}")
    want = int if _CONFIG_FIELDS[key] == "int" else str
    if type(value) is not want:
        raise ConfigError(f"{key} must be {want.__name__}")
    if want is int:
        return str(value)
    return json.dumps(value, ensure_ascii=False)


def _split_inline_comment(line: str) -> tuple[str, str]:
    """Return (code_part, trailing_comment_with_leading_spaces)."""
    in_double = False
    in_single = False
    escaped = False
    for idx, ch in enumerate(line):
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#":
                code = line[:idx].rstrip(" \t")
                return code, line[len(code) :]
    return line, ""


def set_config_value(path: Path, key: str, value: str | int) -> Config:
    """Update or append a single key in config.toml while preserving comments.

    Validates the resulting file with load_config before atomically replacing it.
    """
    path = Path(path)
    formatted = _format_toml_value(key, value)
    try:
        existing = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        existing = ""
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    pattern = re.compile(rf"^([ \t]*){re.escape(key)}([ \t]*=[ \t]*).*$")
    lines = existing.splitlines(keepends=True)
    replaced = False
    out_lines: list[str] = []
    for raw_line in lines:
        nl = "\n" if raw_line.endswith("\n") else ""
        body = raw_line[:-1] if nl else raw_line
        if not replaced and not body.lstrip(" \t").startswith("#"):
            m = pattern.match(body)
            if m:
                _, comment = _split_inline_comment(body)
                out_lines.append(f"{m.group(1)}{key} = {formatted}{comment}{nl or chr(10)}")
                replaced = True
                continue
        out_lines.append(raw_line)

    if not replaced:
        if out_lines and not out_lines[-1].endswith("\n"):
            out_lines[-1] += "\n"
        out_lines.append(f"{key} = {formatted}\n")

    new_text = "".join(out_lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_text)
        cfg = load_config(tmp)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        return cfg
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# ---- API keys (keys.json) --------------------------------------------------


def mask_key(key: str) -> str:
    k = key.strip()
    if len(k) <= 4:
        return "•" * len(k)
    if len(k) < 10:
        return f"{k[:2]}{'•' * max(2, len(k) - 4)}{k[-2:]}"
    return f"{k[:4]}{'•' * 20}{k[-4:]}"


@dataclass
class ApiKey:
    id: str
    name: str
    key: str
    active: bool = False
    status: str = ""  # "", "ok", "error"
    tested_at: str = ""
    provider: str = "gemini"

    def __repr__(self) -> str:
        return (
            f"ApiKey(id={self.id!r}, name={self.name!r}, provider={self.provider!r}, key='***', "
            f"active={self.active!r}, status={self.status!r})"
        )


def _read_env_file_key(env_path: Path) -> str:
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s[7:].lstrip()
        if not s.startswith("GEMINI_API_KEY="):
            continue
        val = s.split("=", 1)[1].strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        return val.strip()
    return ""


def keys_path(config_dir: Path) -> Path:
    return Path(config_dir) / "keys.json"


def load_keys(
    config_dir: Path,
    *,
    import_env: bool = False,
    env: Mapping[str, str] | None = None,
) -> list[ApiKey]:
    """Load saved API keys. Falls back to env file / environ only while keys.json is absent."""
    config_dir = Path(config_dir)
    path = keys_path(config_dir)
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        if not isinstance(raw, dict) or not isinstance(raw.get("keys"), list):
            raise ConfigError(msg("error.file_format", path=str(path)))
        out: list[ApiKey] = []
        for item in raw["keys"]:
            if not isinstance(item, dict):
                raise ConfigError(msg("error.key_item", path=str(path)))
            kid = item.get("id")
            name = item.get("name")
            secret = item.get("key")
            if not (isinstance(kid, str) and kid and isinstance(name, str) and isinstance(secret, str)):
                raise ConfigError(msg("error.key_incomplete", path=str(path)))
            provider = item.get("provider", "gemini")  # files from before other providers
            if not is_provider(provider):
                raise ConfigError(
                    msg("error.unknown_provider", path=str(path), provider=str(provider))
                )
            out.append(
                ApiKey(
                    id=kid,
                    name=name,
                    key=secret,
                    active=bool(item.get("active", False)),
                    status=str(item.get("status", "")),
                    tested_at=str(item.get("tested_at", "")),
                    provider=provider,
                )
            )
        return out

    # keys.json does not exist yet: look in ~/.config/ponto/env, then process env.
    secret = _read_env_file_key(config_dir / "env")
    if not secret:
        source = os.environ if env is None else env
        secret = source.get("GEMINI_API_KEY", "").strip()
    if not secret:
        return []
    imported = [ApiKey(id="principal", name=t("keys.imported_name"), key=secret, active=True)]
    if import_env:
        save_keys(config_dir, imported)
    return imported


def save_keys(config_dir: Path, keys: Sequence[ApiKey]) -> None:
    """Save API keys atomically with 0600 permissions, one active per provider."""
    seen_active: set[str] = set()
    items = []
    for k in keys:
        is_active = bool(k.active) and k.provider not in seen_active
        if is_active:
            seen_active.add(k.provider)
        items.append(
            {
                "id": k.id,
                "name": k.name,
                "provider": k.provider,
                "key": k.key,
                "active": is_active,
                "status": k.status,
                "tested_at": k.tested_at,
            }
        )
    data = {"version": KEYS_VERSION, "keys": items}
    _atomic_write_text(
        keys_path(config_dir),
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        mode=0o600,
    )


def active_keys(config_dir: Path, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Key in use for each provider that has one."""
    out: dict[str, str] = {}
    for k in load_keys(config_dir, import_env=False, env=env):
        if k.active and k.key.strip():
            out.setdefault(k.provider, k.key.strip())
    return out


def active_key(
    config_dir: Path, env: Mapping[str, str] | None = None, provider: str = "gemini"
) -> str | None:
    return active_keys(config_dir, env).get(provider)


# ---- Assistants (assistants.json) ------------------------------------------


@dataclass
class Assistant:
    id: str
    name: str
    short: str
    desc: str
    width: str  # "narrow" | "wide" | "answer"
    model: str
    menu: bool
    ask: str
    auto: str
    builtin: bool

    @property
    def desc_code(self) -> str | None:
        """Key of a built-in description, so it is shown translated; None once edited."""
        return self.desc.code if isinstance(self.desc, Message) else None

    def public_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "short": self.short or self.name[:12],
            "desc": self.desc,
            "desc_code": self.desc_code,
            "width": self.width,
            "menu": self.menu,
        }


_BUILTIN_META: tuple[dict, ...] = (
    {
        "id": "mixed",
        "name": "Mixed",
        "short": "Mixed",
        "desc": msg("assistant.mixed.desc"),
        "width": "answer",
    },
    {
        "id": "tech-candidate",
        "name": "Tech Candidate",
        "short": "Tech",
        "desc": msg("assistant.tech_candidate.desc"),
        "width": "narrow",
    },
    {
        "id": "leetcode",
        "name": "LeetCode Assistant",
        "short": "LeetCode",
        "desc": msg("assistant.leetcode.desc"),
        "width": "wide",
    },
)


def builtin_assistants() -> list[Assistant]:
    return [
        Assistant(
            id=m["id"],
            name=m["name"],
            short=m["short"],
            desc=m["desc"],
            width=m["width"],
            model="",
            menu=True,
            ask=ASK_PROMPTS[m["id"]],
            auto=AUTO_PROMPTS[m["id"]],
            builtin=True,
        )
        for m in _BUILTIN_META
    ]


def builtin_assistant(assistant_id: str) -> Assistant | None:
    for a in builtin_assistants():
        if a.id == assistant_id:
            return a
    return None


def assistants_path(config_dir: Path) -> Path:
    return Path(config_dir) / "assistants.json"


def _validate_assistant(a: Assistant) -> None:
    if not a.id or not a.id.strip():
        raise ConfigError("assistant id must not be empty")
    if not a.name or not a.name.strip():
        raise ConfigError(f"assistant {a.id}: name must not be empty")
    if a.width not in ASSISTANT_WIDTHS:
        raise ConfigError(f"assistant {a.id}: width must be one of {', '.join(ASSISTANT_WIDTHS)}")


def load_assistants(config_dir: Path) -> list[Assistant]:
    items = builtin_assistants()
    by_id = {a.id: a for a in items}
    path = assistants_path(config_dir)
    if not path.exists():
        return items
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(msg("error.file_format", path=str(path)))

    overrides = raw.get("overrides", {})
    if not isinstance(overrides, dict):
        raise ConfigError(msg("error.overrides", path=str(path)))
    for aid, patch in overrides.items():
        if aid not in by_id or not isinstance(patch, dict):
            continue
        target = by_id[aid]
        for field in _EDITABLE_ASSISTANT_FIELDS:
            if field not in patch:
                continue
            val = patch[field]
            if field == "menu":
                if not isinstance(val, bool):
                    raise ConfigError(
                        msg("error.must_be_bool", path=str(path), field=f"{aid}.menu")
                    )
            elif not isinstance(val, str):
                raise ConfigError(msg("error.must_be_text", path=str(path), field=f"{aid}.{field}"))
            setattr(target, field, val)
        _validate_assistant(target)

    custom = raw.get("custom", [])
    if not isinstance(custom, list):
        raise ConfigError(msg("error.custom", path=str(path)))
    seen = set(by_id)
    for entry in custom:
        if not isinstance(entry, dict):
            raise ConfigError(msg("error.custom_item", path=str(path)))
        aid = entry.get("id")
        if not isinstance(aid, str) or not aid.strip() or aid in seen:
            continue
        name = entry.get("name", "")
        short = entry.get("short", "")
        desc = entry.get("desc", "")
        width = entry.get("width", "narrow")
        model = entry.get("model", "")
        menu = entry.get("menu", True)
        ask = entry.get("ask", "")
        auto = entry.get("auto", "")
        if not all(isinstance(v, str) for v in (name, short, desc, width, model, ask, auto)):
            raise ConfigError(msg("error.custom_text", path=str(path), id=aid))
        if not isinstance(menu, bool):
            raise ConfigError(msg("error.must_be_bool", path=str(path), field=f"{aid}.menu"))
        a = Assistant(
            id=aid.strip(),
            name=name.strip(),
            short=short.strip() or name.strip()[:12],
            desc=desc,
            width=width,
            model=model,
            menu=menu,
            ask=ask,
            auto=auto,
            builtin=False,
        )
        _validate_assistant(a)
        seen.add(a.id)
        items.append(a)
    return items


def save_assistants(config_dir: Path, assistants: Sequence[Assistant]) -> None:
    defaults = {a.id: a for a in builtin_assistants()}
    overrides: dict[str, dict] = {}
    custom: list[dict] = []
    seen: set[str] = set()
    for a in assistants:
        _validate_assistant(a)
        if a.id in seen:
            raise ConfigError(f"duplicate assistant id: {a.id}")
        seen.add(a.id)
        if a.id in defaults:
            base = defaults[a.id]
            diff = {
                f: getattr(a, f)
                for f in _EDITABLE_ASSISTANT_FIELDS
                if getattr(a, f) != getattr(base, f)
            }
            if diff:
                overrides[a.id] = diff
        else:
            custom.append(
                {
                    "id": a.id,
                    "name": a.name,
                    "short": a.short,
                    "desc": a.desc,
                    "width": a.width,
                    "model": a.model,
                    "menu": a.menu,
                    "ask": a.ask,
                    "auto": a.auto,
                }
            )
    data = {"version": ASSISTANTS_VERSION, "overrides": overrides, "custom": custom}
    _atomic_write_text(
        assistants_path(config_dir),
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        mode=0o600,
    )


def slugify_assistant_id(name: str, existing: Collection[str]) -> str:
    norm = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    base = re.sub(r"[^a-z0-9]+", "-", norm).strip("-") or "assistant"
    if base not in existing:
        return base
    i = 2
    while f"{base}-{i}" in existing:
        i += 1
    return f"{base}-{i}"
