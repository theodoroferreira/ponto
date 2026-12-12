"""Interface texts in several languages: one flat JSON file per language in locales/.

Stdlib only: the GTK settings app imports it from the system Python. The engine never
knows which language the user picked: it sends English text plus a code (`Message`),
and whoever draws the text translates the code. lib/i18n.js does the same in the dock.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Collection, Iterable
from pathlib import Path

log = logging.getLogger(__name__)

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
FALLBACK = "en"
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def load_catalogs(folder: Path = LOCALES_DIR) -> dict[str, dict[str, str]]:
    """Every usable language file by code; a broken one is skipped, not fatal."""
    out: dict[str, dict[str, str]] = {}
    for path in sorted(Path(folder).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("ignored language file %s: %s", path.name, exc)
            continue
        if (
            not isinstance(data, dict)
            or not data.get("_name")
            or not all(isinstance(v, str) for v in data.values())
        ):
            log.warning("ignored language file %s: not a flat JSON object with _name", path.name)
            continue
        out[path.stem] = data
    return out


def resolve(setting: str, preferred: Iterable[str], codes: Collection[str]) -> str:
    """Language to show: the chosen one, else the first system language we have."""
    if setting in codes:
        return setting
    for name in preferred:
        code = re.split(r"[.@]", name)[0]
        if code in codes:
            return code
        base = code.split("_")[0]
        if base in codes:
            return base
        for other in sorted(codes):
            if other.split("_")[0] == base:
                return other
    return FALLBACK


_catalogs = load_catalogs()
_current = FALLBACK


def available() -> list[tuple[str, str]]:
    """(code, own name) of every language, sorted by name."""
    return sorted(((c, cat["_name"]) for c, cat in _catalogs.items()), key=lambda x: x[1].lower())


def use(code: str) -> None:
    global _current
    _current = code if code in _catalogs else FALLBACK


def current() -> str:
    return _current


def _has(key: str) -> bool:
    return any(key in _catalogs.get(code, {}) for code in (_current, FALLBACK))


def _text(code: str, key: str, params: dict) -> str:
    text = _catalogs.get(code, {}).get(key) or _catalogs.get(FALLBACK, {}).get(key) or key
    return _PLACEHOLDER.sub(lambda m: str(params.get(m[1], m[0])), text)


def t(key: str, **params: object) -> str:
    """Text in the current language, else in English, else the key itself."""
    return _text(_current, key, params)


# ---- messages from the engine -----------------------------------------------


class Message(str):
    """English text that remembers its key, so the interface can translate it."""

    code: str
    params: dict


def msg(key: str, **params: object) -> Message:
    out = Message(_text(FALLBACK, key, params))
    out.code = key
    out.params = params
    return out


def message_of(exc: BaseException) -> str:
    """Text of an exception; stays a Message when it was raised with one."""
    if len(exc.args) == 1 and isinstance(exc.args[0], Message):
        return exc.args[0]
    return str(exc)


def localize(value: str) -> str:
    return t(value.code, **value.params) if isinstance(value, Message) else value


def to_wire(field: str, value: str | None) -> dict:
    """Protocol fields of a text; `<field>` alone still reads fine, in English."""
    coded = isinstance(value, Message)
    return {
        field: None if value is None else str(value),
        f"{field}_code": value.code if coded else None,
        f"{field}_params": value.params if coded else None,
    }


def from_wire(data: dict, field: str) -> str | None:
    code, params = data.get(f"{field}_code"), data.get(f"{field}_params")
    if isinstance(code, str) and _has(code):
        return t(code, **(params if isinstance(params, dict) else {}))
    return data.get(field)


# ---- numbers ------------------------------------------------------------------


def decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", t("format.decimal"))


def grouped(value: int) -> str:
    return f"{value:,}".replace(",", t("format.group"))
