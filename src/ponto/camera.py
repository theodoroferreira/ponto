"""Camera frames from the PipeWire video node through a gst-launch subprocess.

The camera is only ever read through PipeWire, so the call (Meet in the
browser) keeps receiving the same image. Frames live only in memory: they
are never written to disk, logs or the network.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass

from .i18n import Message, msg

log = logging.getLogger(__name__)

FRAME_W, FRAME_H, FPS = 640, 480, 15
FRAME_BYTES = FRAME_W * FRAME_H * 3  # BGR

DETAIL_MAX = 80
NOT_FOUND = msg("camera.not_found")
NO_FORMATS = msg("camera.no_formats")
STOPPED = msg("camera.stopped")

# gst-launch parses its arguments as a pipeline description: a node name with
# spaces or "!" could add elements (e.g. a filesink). Only plain names pass.
_SAFE_NAME = re.compile(r"[A-Za-z0-9_.:-]+")


def _shorten(text: str) -> str:
    text = text.replace("\n", " ")
    return text if len(text) <= DETAIL_MAX else text[: DETAIL_MAX - 1] + "…"


class CameraError(Exception):
    def __init__(self, detail: str) -> None:
        if isinstance(detail, Message):  # what varies is in its params
            detail = msg(detail.code, **{k: _shorten(str(v)) for k, v in detail.params.items()})
        else:
            detail = _shorten(detail)
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class CameraNode:
    name: str
    device_id: int | None
    formats: int


def find_camera_node(dump: list[dict], match: str) -> CameraNode | None:
    """The first Video/Source node whose description or name contains `match`."""
    needle = match.casefold()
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
        haystack = f"{desc if isinstance(desc, str) else ''} {name}".casefold()
        if needle not in haystack:
            continue
        params = info.get("params")
        formats = params.get("EnumFormat") if isinstance(params, dict) else None
        device_id = props.get("device.id")
        return CameraNode(
            name,
            device_id if isinstance(device_id, int) else None,
            len(formats) if isinstance(formats, list) else 0,
        )
    return None


def gst_argv(node_name: str) -> list[str]:
    if not _SAFE_NAME.fullmatch(node_name):
        raise ValueError(f"unsafe PipeWire node name: {node_name!r}")
    return [
        "gst-launch-1.0", "-q",
        "pipewiresrc", f"target-object={node_name}", "!",
        "videoconvert", "!", "videoscale", "!", "videorate", "!",
        f"video/x-raw,format=BGR,width={FRAME_W},height={FRAME_H},framerate={FPS}/1", "!",
        "fdsink", "fd=1", "sync=false",
    ]


class FrameSource:
    def __init__(self, argv: list[str]) -> None:
        self.argv = argv
        self._proc: asyncio.subprocess.Process | None = None
        self._stopped = False

    async def frames(self) -> AsyncIterator[bytes]:
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self.argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=FRAME_BYTES * 2,
            )
        except OSError as exc:
            raise CameraError(msg("camera.failed", detail=str(exc.strerror or exc))) from exc
        assert self._proc.stdout is not None
        try:
            while not self._stopped:
                try:
                    frame = await self._proc.stdout.readexactly(FRAME_BYTES)
                except asyncio.IncompleteReadError:
                    break
                yield frame
        finally:
            await self._terminate()
        if not self._stopped:
            raise CameraError(STOPPED)

    async def stop(self) -> None:
        self._stopped = True
        await self._terminate()

    async def _terminate(self) -> None:
        proc = self._proc
        if proc is None:
            return
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        transport = getattr(proc, "_transport", None)
        if transport is not None:
            transport.close()


async def _pw_dump() -> list[dict]:
    try:
        proc = await asyncio.create_subprocess_exec(
            "pw-dump",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
    except (OSError, asyncio.TimeoutError) as exc:
        raise CameraError(msg("camera.pw_dump_failed", detail=str(exc))) from exc
    try:
        dump = json.loads(out)
    except ValueError as exc:
        raise CameraError(msg("camera.pw_dump_invalid")) from exc
    return dump if isinstance(dump, list) else []


async def reprobe(node: CameraNode) -> bool:
    """Ask PipeWire to re-read a node with zero formats, without cutting other streams.

    Restarting WirePlumber is avoided automatically because it would cut active
    call audio. Until a non-invasive reprobe is implemented, this returns False
    and the panel prompts the user to restart WirePlumber before joining a call.
    """
    return False


async def open_camera(match: str) -> FrameSource:
    node = find_camera_node(await _pw_dump(), match)
    if node is None:
        raise CameraError(NOT_FOUND)
    if node.formats == 0:
        if await reprobe(node):
            node = find_camera_node(await _pw_dump(), match)
        if node is None:
            raise CameraError(NOT_FOUND)
        if node.formats == 0:
            raise CameraError(NO_FORMATS)
    return FrameSource(gst_argv(node.name))
