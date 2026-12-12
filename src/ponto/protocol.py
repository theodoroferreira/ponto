"""Line-delimited JSON messages exchanged with the GNOME Shell extension."""

from __future__ import annotations

import json

CLIENT_TYPES = frozenset(
    {
        "listen",
        "mic",
        "ask",
        "reset",
        "cancel",
        "assistant",
        "gaze",
        "calibrate",
        "reload",
        "hello",
        "ui",
    }
)
SERVER_TYPES = frozenset(
    {
        "state",
        "answer_start",
        "answer_delta",
        "answer_end",
        "gaze_point",
        "calibration",
        "ui",
        "speech",
    }
)


class ProtocolError(ValueError):
    """A line that is not a valid client message."""


def encode(msg: dict) -> bytes:
    return json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def decode(line: bytes) -> dict:
    try:
        msg = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError("not valid JSON") from exc
    if not isinstance(msg, dict):
        raise ProtocolError("not an object")
    if msg.get("type") not in CLIENT_TYPES:
        raise ProtocolError(f"unknown type: {msg.get('type')!r}")
    return msg
