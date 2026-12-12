"""Unix socket client connecting the Settings app to the Ponto engine.

Runs a lightweight background reader thread with auto-reconnect and dispatches
callbacks through an injectable `dispatch` function (e.g. `GLib.idle_add` in GTK).
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..protocol import encode


class EngineConnection:
    def __init__(
        self,
        socket_path: Path,
        on_state: Callable[[dict], None] | None = None,
        on_calibration: Callable[[dict], None] | None = None,
        on_connected: Callable[[bool], None] | None = None,
        dispatch: Callable | None = None,
        reconnect_s: float = 1.5,
    ) -> None:
        self._path = Path(socket_path)
        self._on_state = on_state
        self._on_calibration = on_calibration
        self._on_connected = on_connected
        self._dispatch = dispatch or (lambda fn, *a: fn(*a))
        self._reconnect_s = reconnect_s

        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self.connected = False
        self.last_state: dict = {}

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ponto-settings-sock", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def send(self, msg: dict) -> bool:
        data = encode(msg)
        with self._lock:
            sock = self._sock
            if sock is None:
                return False
            try:
                sock.sendall(data)
                return True
            except OSError:
                return False

    def reload(self) -> bool:
        return self.send({"type": "reload"})

    def ui(self, action: str) -> bool:
        return self.send({"type": "ui", "action": action})

    def calibrate_clear(self) -> bool:
        return self.send({"type": "calibrate", "action": "clear"})

    def _emit_connected(self, value: bool) -> None:
        self.connected = value
        if self._on_connected is not None:
            self._dispatch(self._on_connected, value)

    def _run(self) -> None:
        while not self._stop.is_set():
            sock: socket.socket | None = None
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(2.0)
                sock.connect(str(self._path))
                sock.settimeout(None)
                with self._lock:
                    self._sock = sock
                sock.sendall(encode({"type": "hello", "role": "settings"}))
                self._emit_connected(True)

                buf = b""
                while not self._stop.is_set():
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            msg = json.loads(line.decode("utf-8"))
                        except (UnicodeDecodeError, ValueError):
                            continue
                        kind = msg.get("type")
                        if kind == "state":
                            self.last_state = msg
                            if self._on_state is not None:
                                self._dispatch(self._on_state, msg)
                        elif kind == "calibration":
                            if self._on_calibration is not None:
                                self._dispatch(self._on_calibration, msg)
            except OSError:
                pass
            finally:
                was_connected = self.connected
                with self._lock:
                    if self._sock is sock:
                        self._sock = None
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                if was_connected:
                    self._emit_connected(False)
            if not self._stop.is_set():
                self._stop.wait(self._reconnect_s)
