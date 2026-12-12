"""Unix socket server: one JSON message per line, any number of clients."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from .protocol import ProtocolError, decode, encode

log = logging.getLogger(__name__)

Send = Callable[[dict], Awaitable[None]]

SETTINGS_SERVER_TYPES = frozenset({"state", "calibration"})


class SocketServer:
    def __init__(
        self,
        path: Path,
        on_message: Callable[[dict], Awaitable[None]],
        on_connect: Callable[[Send], Awaitable[None]] | None = None,
        on_disconnect: Callable[[int], Awaitable[None]] | None = None,
        on_clients: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        self._path = Path(path)
        self._on_message = on_message
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._on_clients = on_clients
        self._server: asyncio.AbstractServer | None = None
        self._roles: dict[asyncio.StreamWriter, str] = {}
        self._handlers: set[asyncio.Task] = set()

    @property
    def panel_count(self) -> int:
        return sum(1 for role in self._roles.values() if role == "panel")

    async def start(self) -> None:
        self._path.unlink(missing_ok=True)
        old_umask = os.umask(0o177)
        try:
            self._server = await asyncio.start_unix_server(self._handle, path=str(self._path))
        finally:
            os.umask(old_umask)
        os.chmod(self._path, 0o600)

    async def broadcast(self, msg: dict) -> None:
        data = encode(msg)
        kind = msg.get("type")
        for writer, role in list(self._roles.items()):
            if role == "settings" and kind not in SETTINGS_SERVER_TYPES:
                continue
            await self._write(writer, data)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
        for writer in list(self._roles):
            writer.close()
        self._roles.clear()
        if self._handlers:
            await asyncio.gather(*self._handlers, return_exceptions=True)
        if self._server is not None:
            await self._server.wait_closed()
            self._server = None
        self._path.unlink(missing_ok=True)

    async def _write(self, writer: asyncio.StreamWriter, data: bytes) -> None:
        try:
            writer.write(data)
            await writer.drain()
        except (ConnectionError, RuntimeError):
            self._roles.pop(writer, None)

    async def _notify_clients(self) -> None:
        if self._on_clients is not None:
            try:
                await self._on_clients(self.panel_count)
            except Exception:
                log.exception("clients handler failed")

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._roles[writer] = "panel"
        task = asyncio.current_task()
        assert task is not None
        self._handlers.add(task)
        try:
            await self._notify_clients()
            if self._on_connect is not None:
                await self._on_connect(lambda msg: self._write(writer, encode(msg)))
            while line := await reader.readline():
                try:
                    msg = decode(line)
                except ProtocolError as exc:
                    log.warning("ignored line from client: %s", exc)
                    continue
                if msg["type"] == "hello":
                    role = msg.get("role")
                    if role in ("panel", "settings") and self._roles.get(writer) != role:
                        self._roles[writer] = role
                        await self._notify_clients()
                        if self._on_clients is None and self._on_disconnect is not None and role == "settings":
                            try:
                                await self._on_disconnect(self.panel_count)
                            except Exception:
                                log.exception("disconnect handler failed")
                        if self._on_connect is not None:
                            await self._on_connect(lambda m: self._write(writer, encode(m)))
                    continue
                try:
                    await self._on_message(msg)
                except Exception:
                    log.exception("handler failed for %s message", msg["type"])
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            prev_role = self._roles.pop(writer, None)
            self._handlers.discard(task)
            if prev_role == "panel":
                await self._notify_clients()
                if self._on_disconnect is not None:
                    try:
                        await self._on_disconnect(self.panel_count)
                    except Exception:
                        log.exception("disconnect handler failed")
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionError, asyncio.CancelledError):
                pass
