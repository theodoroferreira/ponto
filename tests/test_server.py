import asyncio
import json

from ponto.server import SocketServer


async def _server(tmp_path, got):
    async def on_message(m):
        got.append(m)

    srv = SocketServer(tmp_path / "s.sock", on_message)
    await srv.start()
    return srv


async def test_server_delivers_and_broadcasts(tmp_path):
    got = []
    srv = await _server(tmp_path, got)
    r, w = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    w.write(b'{"type":"reset"}\n')
    await w.drain()
    await asyncio.sleep(0.05)
    assert got == [{"type": "reset"}]
    await srv.broadcast({"type": "answer_end", "id": 1})
    assert json.loads(await r.readline()) == {"type": "answer_end", "id": 1}
    w.close()
    await w.wait_closed()
    await srv.close()


async def test_bad_line_keeps_connection(tmp_path):
    got = []
    srv = await _server(tmp_path, got)
    _, w = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    w.write(b'{oops\n\n{"type":"nope"}\n{"type":"cancel"}\n')
    await w.drain()
    await asyncio.sleep(0.05)
    assert got == [{"type": "cancel"}]
    w.close()
    await w.wait_closed()
    await srv.close()


async def test_handler_exception_keeps_connection(tmp_path):
    got = []

    async def on_message(m):
        if m["type"] == "reset":
            raise RuntimeError("boom")
        got.append(m)

    srv = SocketServer(tmp_path / "s.sock", on_message)
    await srv.start()
    _, w = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    w.write(b'{"type":"reset"}\n{"type":"cancel"}\n')
    await w.drain()
    await asyncio.sleep(0.05)
    assert got == [{"type": "cancel"}]
    w.close()
    await w.wait_closed()
    await srv.close()


async def test_socket_mode_600(tmp_path):
    srv = await _server(tmp_path, [])
    assert (tmp_path / "s.sock").stat().st_mode & 0o777 == 0o600
    await srv.close()


async def test_start_replaces_stale_socket(tmp_path):
    (tmp_path / "s.sock").write_text("stale")
    srv = await _server(tmp_path, [])
    _, w = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    w.close()
    await w.wait_closed()
    await srv.close()


async def test_on_connect_called_for_new_client(tmp_path):
    seen = []

    async def on_message(m):
        pass

    async def on_connect(send):
        seen.append(True)
        await send({"type": "state", "listening": False, "mic": True, "busy": False, "error": None})

    srv = SocketServer(tmp_path / "s.sock", on_message, on_connect=on_connect)
    await srv.start()
    r, w = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    assert json.loads(await r.readline())["type"] == "state"
    assert seen == [True]
    w.close()
    await w.wait_closed()
    await srv.close()


async def test_on_disconnect_reports_remaining_clients(tmp_path):
    counts = []

    async def on_message(m):
        pass

    async def on_disconnect(n):
        counts.append(n)

    srv = SocketServer(tmp_path / "s.sock", on_message, on_disconnect=on_disconnect)
    await srv.start()
    _, w1 = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    _, w2 = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    await asyncio.sleep(0.05)
    w1.close()
    await w1.wait_closed()
    await asyncio.sleep(0.05)
    w2.close()
    await w2.wait_closed()
    await asyncio.sleep(0.05)
    assert counts == [1, 0]
    await srv.close()


async def test_settings_role_excluded_from_panel_count_and_filtered(tmp_path):
    panel_counts = []
    got = []

    async def on_message(m):
        got.append(m)

    async def on_clients(n):
        panel_counts.append(n)

    srv = SocketServer(tmp_path / "s.sock", on_message, on_clients=on_clients)
    await srv.start()
    r_panel, w_panel = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    await asyncio.sleep(0.03)
    r_set, w_set = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
    w_set.write(b'{"type":"hello","role":"settings"}\n')
    await w_set.drain()
    await asyncio.sleep(0.05)

    assert srv.panel_count == 1
    assert panel_counts[-1] == 1

    # Settings client receives state and calibration, NOT answer_delta, gaze_point, or ui.
    await srv.broadcast({"type": "answer_delta", "id": 1, "text": "secret"})
    await srv.broadcast({"type": "gaze_point", "x": 10, "y": 20})
    await srv.broadcast({"type": "ui", "action": "calibrate"})
    await srv.broadcast({"type": "calibration", "event": "done", "error_px": 100})
    await srv.broadcast({"type": "state", "listening": False})

    panel_msgs = [json.loads(await r_panel.readline()) for _ in range(5)]
    assert [m["type"] for m in panel_msgs] == [
        "answer_delta", "gaze_point", "ui", "calibration", "state"
    ]
    set_msgs = [json.loads(await r_set.readline()) for _ in range(2)]
    assert [m["type"] for m in set_msgs] == ["calibration", "state"]

    # Closing panel drops panel_count to 0 even though settings is still connected.
    w_panel.close()
    await w_panel.wait_closed()
    await asyncio.sleep(0.05)
    assert srv.panel_count == 0
    assert panel_counts[-1] == 0

    w_set.close()
    await w_set.wait_closed()
    await asyncio.sleep(0.05)
    await srv.close()
