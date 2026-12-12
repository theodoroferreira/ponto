import pytest

from ponto.audio import CHUNK_BYTES, AudioError, AudioSource, parec_argv


def test_parec_argv():
    assert parec_argv("@DEFAULT_MONITOR@") == [
        "parec",
        "--device=@DEFAULT_MONITOR@",
        "--format=s16le",
        "--rate=16000",
        "--channels=1",
        "--raw",
        "--latency-msec=50",
    ]


async def test_chunks_fixed_size(tmp_path):
    f = tmp_path / "a.raw"
    f.write_bytes(b"\x01" * (CHUNK_BYTES * 3 + 100))
    src = AudioSource(["cat", str(f)])
    out = []
    with pytest.raises(AudioError):  # cat ends on its own: the source died
        async for chunk in src.chunks():
            out.append(chunk)
    assert [len(c) for c in out] == [3200, 3200, 3200]


async def test_stop_ends_iteration_cleanly():
    src = AudioSource(["sh", "-c", "yes | head -c 100000000"])
    n = 0
    async for _ in src.chunks():
        n += 1
        await src.stop()
    assert n == 1


async def test_stop_before_start_is_safe():
    await AudioSource(["true"]).stop()


async def test_missing_binary_raises_audio_error():
    with pytest.raises(AudioError):
        async for _ in AudioSource(["/nonexistent/bin"]).chunks():
            pass


async def test_failing_process_reports_returncode():
    with pytest.raises(AudioError) as info:
        async for _ in AudioSource(["sh", "-c", "exit 3"]).chunks():
            pass
    assert info.value.returncode == 3
