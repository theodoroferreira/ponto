import pytest

from ponto.protocol import ProtocolError, decode, encode


def test_roundtrip():
    msg = {"type": "ask", "screenshot_path": None}
    assert decode(encode(msg)) == msg


def test_encode_is_one_line():
    data = encode({"type": "answer_delta", "id": 1, "text": "a\nb"})
    assert data.endswith(b"\n") and data.count(b"\n") == 1


@pytest.mark.parametrize(
    "line", [b"", b"\n", b"{oops", b"[1]", b'{"x":1}', b'{"type":"nope"}', b"\xff\xfe"]
)
def test_decode_rejects(line):
    with pytest.raises(ProtocolError):
        decode(line)


def test_decode_accepts_gaze_and_calibrate():
    for msg in (
        {"type": "gaze", "on": True, "width": 1920, "height": 1080},
        {"type": "calibrate", "action": "start", "width": 1920, "height": 1080, "samples": 30},
        {"type": "calibrate", "action": "point", "index": 0, "x": 960, "y": 540},
        {"type": "calibrate", "action": "cancel"},
        {"type": "calibrate", "action": "clear"},
        {"type": "reload"},
        {"type": "hello", "role": "settings"},
        {"type": "ui", "action": "gaze-toggle"},
    ):
        assert decode(encode(msg)) == msg
