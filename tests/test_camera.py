import sys

import pytest

from ponto import camera
from ponto.camera import (
    FRAME_BYTES,
    CameraError,
    CameraNode,
    FrameSource,
    find_camera_node,
    gst_argv,
    open_camera,
)
from ponto.i18n import msg


def node(name, desc, media_class="Video/Source", formats=2, device_id=58, id=66):
    return {
        "id": id,
        "type": "PipeWire:Interface:Node",
        "info": {
            "props": {
                "media.class": media_class,
                "node.name": name,
                "node.description": desc,
                "device.id": device_id,
            },
            "params": {"EnumFormat": [{}] * formats},
        },
    }


DROID = "v4l2_input._sys_devices_virtual_video4linux_video0"


def test_find_matches_description_case_insensitive():
    dump = [node("other", "Webcam"), node(DROID, "DroidCam (V4L2)")]
    assert find_camera_node(dump, "droidcam") == CameraNode(DROID, 58, 2)


def test_find_matches_node_name_too():
    dump = [node("droidcam_source", "Something")]
    assert find_camera_node(dump, "DroidCam").name == "droidcam_source"


def test_find_ignores_devices_and_streams():
    dump = [
        node("a", "DroidCam", media_class="Video/Device"),
        node("b", "DroidCam", media_class="Stream/Input/Video"),
    ]
    assert find_camera_node(dump, "droidcam") is None


def test_find_reports_zero_formats():
    assert find_camera_node([node(DROID, "DroidCam (V4L2)", formats=0)], "droidcam").formats == 0


def test_find_none_when_absent():
    assert find_camera_node([node("x", "Webcam")], "droidcam") is None


def test_find_tolerates_objects_without_info():
    dump = [{"id": 1, "type": "x"}, {"info": None}, {"info": {"props": None}},
            node(DROID, "DroidCam (V4L2)")]
    assert find_camera_node(dump, "droidcam").name == DROID


def test_gst_argv_targets_node_and_format():
    argv = gst_argv(DROID)
    assert argv[0] == "gst-launch-1.0"
    for part in (f"target-object={DROID}", "fd=1"):
        assert part in argv
    caps = " ".join(argv)
    for part in ("format=BGR", "width=640", "height=480", "framerate=15/1"):
        assert part in caps


def writer(code):
    return [sys.executable, "-c", code]


async def test_frames_yields_whole_frames():
    src = FrameSource(writer(
        f"import sys; sys.stdout.buffer.write(b'\\x01' * int({FRAME_BYTES} * 2.5))"
    ))
    out = []
    with pytest.raises(CameraError) as info:
        async for frame in src.frames():
            out.append(frame)
    assert [len(f) for f in out] == [FRAME_BYTES, FRAME_BYTES]
    assert info.value.detail == "camera stopped sending video"


async def test_stop_ends_quietly():
    src = FrameSource(writer(
        "import sys\nwhile True: sys.stdout.buffer.write(b'\\x00' * 65536)"
    ))
    n = 0
    async for _ in src.frames():
        n += 1
        await src.stop()
    assert n == 1


async def test_stop_before_start_is_safe():
    await FrameSource(["true"]).stop()


async def test_missing_binary_raises_camera_error():
    with pytest.raises(CameraError) as info:
        async for _ in FrameSource(["/nao/existe"]).frames():
            pass
    assert len(info.value.detail) <= 80


async def test_open_camera_absent(monkeypatch):
    async def dump():
        return [node("x", "Webcam")]

    monkeypatch.setattr(camera, "_pw_dump", dump)
    with pytest.raises(CameraError) as info:
        await open_camera("DroidCam")
    assert info.value.detail == "camera not found in PipeWire"


async def test_open_camera_zero_formats(monkeypatch):
    async def dump():
        return [node(DROID, "DroidCam (V4L2)", formats=0)]

    async def reprobe(n):
        return False

    monkeypatch.setattr(camera, "_pw_dump", dump)
    monkeypatch.setattr(camera, "reprobe", reprobe)
    with pytest.raises(CameraError) as info:
        await open_camera("DroidCam")
    assert info.value.detail == "camera has no formats: restart wireplumber before the call"


async def test_open_camera_returns_source_for_node(monkeypatch):
    async def dump():
        return [node(DROID, "DroidCam (V4L2)")]

    monkeypatch.setattr(camera, "_pw_dump", dump)
    src = await open_camera("DroidCam")
    assert isinstance(src, FrameSource)
    assert f"target-object={DROID}" in src.argv


async def test_open_camera_pw_dump_failure(monkeypatch):
    async def dump():
        raise CameraError("pw-dump falhou")

    monkeypatch.setattr(camera, "_pw_dump", dump)
    with pytest.raises(CameraError):
        await open_camera("DroidCam")


async def test_detail_is_truncated():
    assert len(CameraError("x" * 200).detail) <= 80


@pytest.mark.parametrize("name", ["a ! filesink location=/tmp/x", "a b", "a!b", ""])
def test_find_skips_unsafe_node_names(name):
    assert find_camera_node([node(name, "DroidCam (V4L2)")], "droidcam") is None


def test_gst_argv_rejects_unsafe_name():
    with pytest.raises(ValueError):
        gst_argv("x ! filesink location=/tmp/x")


def test_camera_error_shortens_the_detail_and_keeps_the_code():
    err = CameraError(msg("camera.failed", detail="x\n" * 500))
    assert (err.detail.code, "\n" in err.detail) == ("camera.failed", False)
    assert err.detail.endswith("…") and len(err.detail) < 250
    assert CameraError("plain").detail == "plain"
