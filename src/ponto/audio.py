"""Raw PCM capture from a PipeWire/Pulse source through a subprocess."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

CHUNK_BYTES = 3200  # 100 ms of s16le mono at 16 kHz


class AudioError(Exception):
    def __init__(self, returncode: int | None, detail: str = "") -> None:
        super().__init__(f"audio capture ended (code {returncode}) {detail}".strip())
        self.returncode = returncode


def parec_argv(device: str) -> list[str]:
    return [
        "parec",
        f"--device={device}",
        "--format=s16le",
        "--rate=16000",
        "--channels=1",
        "--raw",
        "--latency-msec=50",
    ]


class AudioSource:
    def __init__(self, argv: list[str]) -> None:
        self._argv = argv
        self._proc: asyncio.subprocess.Process | None = None
        self._stopped = False

    async def chunks(self) -> AsyncIterator[bytes]:
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self._argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            raise AudioError(None, str(exc)) from exc
        assert self._proc.stdout is not None
        try:
            while not self._stopped:
                try:
                    chunk = await self._proc.stdout.readexactly(CHUNK_BYTES)
                except asyncio.IncompleteReadError:
                    break
                yield chunk
        finally:
            await self._terminate()
        if not self._stopped:
            raise AudioError(self._proc.returncode)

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
        # Unread output keeps the pipe transport open after exit; close it
        # explicitly so nothing is left for the garbage collector.
        transport = getattr(proc, "_transport", None)
        if transport is not None:
            transport.close()
