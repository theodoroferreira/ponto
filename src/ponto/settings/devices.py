"""Pure-stdlib helpers to list PipeWire cameras, PulseAudio/PipeWire audio sources,
and read gaze.json calibration metadata (without importing numpy).
"""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..camera import _SAFE_NAME
from ..i18n import t


@dataclass(frozen=True)
class CalibrationMeta:
    width: int
    height: int
    created: str
    error_px: int


def parse_cameras(dump: list[dict]) -> list[tuple[str, str]]:
    """Return unique (match_value, display_label) pairs for PipeWire Video/Source nodes."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for obj in dump:
        if not isinstance(obj, dict):
            continue
        info = obj.get("info")
        if not isinstance(info, dict):
            continue
        props = info.get("props")
        if not isinstance(props, dict) or props.get("media.class") != "Video/Source":
            continue
        name = props.get("node.name")
        if not isinstance(name, str) or not _SAFE_NAME.fullmatch(name):
            continue
        desc = props.get("node.description")
        label = desc.strip() if isinstance(desc, str) and desc.strip() else name
        value = label
        if value not in seen:
            seen.add(value)
            out.append((value, label))
    return out


def list_cameras() -> list[tuple[str, str]]:
    try:
        proc = subprocess.run(
            ["pw-dump"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return []
        dump = json.loads(proc.stdout)
        return parse_cameras(dump) if isinstance(dump, list) else []
    except Exception:
        return []


def parse_audio_sources(sources: list[dict]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Return (mic_options, desktop_monitor_options) from `pactl -f json list sources`."""
    mics: list[tuple[str, str]] = [("@DEFAULT_SOURCE@", t("general.mic_default"))]
    monitors: list[tuple[str, str]] = [("@DEFAULT_MONITOR@", t("general.desktop_default"))]
    seen_mics = {"@DEFAULT_SOURCE@"}
    seen_mons = {"@DEFAULT_MONITOR@"}
    for src in sources:
        if not isinstance(src, dict):
            continue
        name = src.get("name")
        if not isinstance(name, str) or not name:
            continue
        desc = src.get("description")
        label = desc.strip() if isinstance(desc, str) and desc.strip() else name
        is_monitor = bool(src.get("monitor_source")) or name.endswith(".monitor")
        if is_monitor:
            if name not in seen_mons:
                seen_mons.add(name)
                monitors.append((name, label))
        else:
            if name not in seen_mics:
                seen_mics.add(name)
                mics.append((name, label))
    return mics, monitors


def list_audio_sources() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    try:
        proc = subprocess.run(
            ["pactl", "-f", "json", "list", "sources"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return parse_audio_sources([])
        data = json.loads(proc.stdout)
        return parse_audio_sources(data if isinstance(data, list) else [])
    except Exception:
        return parse_audio_sources([])


def read_calibration_meta(path: Path) -> CalibrationMeta | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1:
            return None
        w, h = data["width"], data["height"]
        if type(w) is not int or type(h) is not int or w <= 0 or h <= 0:
            return None
        created = str(data.get("created", ""))
        err = float(data["error_px"])
        err_px = int(round(err)) if math.isfinite(err) else 0
        return CalibrationMeta(width=w, height=h, created=created, error_px=err_px)
    except Exception:
        return None
