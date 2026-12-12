import pytest

from pathlib import Path

from ponto.config import (
    RESUME_MAX_CHARS,
    Config,
    ConfigError,
    api_key,
    load_config,
    load_resume,
    resume_file,
)


def test_defaults_when_missing(tmp_path):
    cfg = load_config(tmp_path / "nope.toml")
    assert cfg == Config()
    assert cfg.assistant == "mixed"
    assert cfg.answer_model == "gemini-3.8-flash"
    assert cfg.auto_model == "gemini-3.5-flash-lite"
    assert cfg.default_language == "Python"
    assert cfg.compact_token_limit == 50000
    assert cfg.silence_ms == 1200
    assert cfg.mic_source == "@DEFAULT_SOURCE@"
    assert cfg.desktop_source == "@DEFAULT_MONITOR@"


def test_overrides(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('silence_ms = 500\ndefault_language = "Go"\n')
    cfg = load_config(f)
    assert cfg.silence_ms == 500 and cfg.default_language == "Go"


def test_unknown_key_raises(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("silense_ms = 500\n")
    with pytest.raises(ConfigError, match="silense_ms"):
        load_config(f)


def test_wrong_type_raises(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('silence_ms = "fast"\n')
    with pytest.raises(ConfigError, match="silence_ms"):
        load_config(f)


def test_bool_is_not_an_int(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("compact_token_limit = true\n")
    with pytest.raises(ConfigError, match="compact_token_limit"):
        load_config(f)


@pytest.mark.parametrize("value", [299, 2001])
def test_silence_ms_out_of_range_raises(tmp_path, value):
    f = tmp_path / "c.toml"
    f.write_text(f"silence_ms = {value}\n")
    with pytest.raises(ConfigError, match="silence_ms"):
        load_config(f)


def test_invalid_transcribe_path_raises(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('transcribe_path = "whisper"\n')
    with pytest.raises(ConfigError, match="transcribe_path"):
        load_config(f)


def test_old_default_assistant_means_mixed(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('assistant = "default"\n')
    assert load_config(f).assistant == "mixed"


def test_custom_assistant_id_is_accepted_and_missing_falls_back(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('assistant = "sales"\n')
    assert load_config(f).assistant == "sales"
    assert load_config(f, assistants=("mixed", "tech-candidate", "leetcode")).assistant == "mixed"
    assert load_config(f, assistants=("mixed", "sales")).assistant == "sales"


def test_empty_assistant_raises(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('assistant = "   "\n')
    with pytest.raises(ConfigError, match="assistant"):
        load_config(f)


def test_malformed_toml_raises(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("silence_ms = = 3\n")
    with pytest.raises(ConfigError):
        load_config(f)


def test_api_key_missing_raises():
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        api_key({})
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        api_key({"GEMINI_API_KEY": "  "})


def test_api_key_returned_stripped():
    assert api_key({"GEMINI_API_KEY": " abc \n"}) == "abc"


def test_resume_file_defaults_next_to_config(tmp_path):
    assert resume_file(Config(), tmp_path) == tmp_path / "resume.md"


def test_resume_file_from_config_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = Config(resume_path="~/cv.txt")
    assert resume_file(cfg, Path("/etc/ponto")) == tmp_path / "cv.txt"


def test_load_resume_missing_is_empty(tmp_path):
    assert load_resume(tmp_path / "resume.md") == ""


def test_load_resume_strips_and_caps(tmp_path):
    f = tmp_path / "resume.md"
    f.write_text("\n  # Theo\n" + "x" * (RESUME_MAX_CHARS + 100))
    text = load_resume(f)
    assert text.startswith("# Theo") and len(text) == RESUME_MAX_CHARS


def test_load_resume_binary_raises(tmp_path):
    f = tmp_path / "cv.pdf"
    f.write_bytes(b"%PDF-1.7\xff\xfe\x00")
    with pytest.raises(ConfigError, match="cv.pdf"):
        load_resume(f)


def test_camera_default_and_override(tmp_path):
    assert load_config(tmp_path / "nope.toml").camera == "DroidCam"
    f = tmp_path / "c.toml"
    f.write_text('camera = "Logitech"\n')
    assert load_config(f).camera == "Logitech"


def test_camera_must_be_string(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("camera = 3\n")
    with pytest.raises(ConfigError, match="camera"):
        load_config(f)
