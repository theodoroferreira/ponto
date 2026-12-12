import json
import stat

import pytest

from ponto import i18n
from ponto.answer import ASK_PROMPTS, AUTO_PROMPTS
from ponto.config import ConfigError, load_config
from ponto.store import (
    ApiKey,
    Assistant,
    active_key,
    active_keys,
    builtin_assistants,
    load_assistants,
    load_keys,
    mask_key,
    save_assistants,
    save_keys,
    set_config_value,
)


def test_set_config_value_preserves_comments_and_replaces_active_line(tmp_path):
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        "# Ponto — descomente para mudar os padrões.\n"
        '# answer_model = "gemini-3.8-flash"\n'
        'default_language = "Python"  # inline\n'
        "silence_ms = 1200\n",
        encoding="utf-8",
    )

    cfg = set_config_value(cfg_path, "silence_ms", 800)
    assert cfg.silence_ms == 800
    text = cfg_path.read_text(encoding="utf-8")
    assert "# Ponto — descomente para mudar os padrões." in text
    assert '# answer_model = "gemini-3.8-flash"' in text
    assert "silence_ms = 800" in text
    assert "silence_ms = 1200" not in text

    # Adding a key that was only commented leaves the comment and appends active line.
    cfg = set_config_value(cfg_path, "answer_model", "gemini-2.5-pro")
    assert cfg.answer_model == "gemini-2.5-pro"
    text = cfg_path.read_text(encoding="utf-8")
    assert '# answer_model = "gemini-3.8-flash"' in text
    assert 'answer_model = "gemini-2.5-pro"' in text
    assert load_config(cfg_path).answer_model == "gemini-2.5-pro"


def test_set_config_value_creates_file_when_missing(tmp_path):
    cfg_path = tmp_path / "nested" / "config.toml"
    cfg = set_config_value(cfg_path, "camera", "Logitech")
    assert cfg.camera == "Logitech"
    assert load_config(cfg_path).camera == "Logitech"


def test_set_config_value_invalid_keeps_original_file(tmp_path):
    cfg_path = tmp_path / "config.toml"
    original = "silence_ms = 1200\n"
    cfg_path.write_text(original, encoding="utf-8")

    with pytest.raises(ConfigError):
        set_config_value(cfg_path, "silence_ms", 9999)
    assert cfg_path.read_text(encoding="utf-8") == original

    with pytest.raises(ConfigError):
        set_config_value(cfg_path, "unknown_key", "x")
    assert cfg_path.read_text(encoding="utf-8") == original


def test_keys_save_mode_0600_and_active_key(tmp_path):
    keys = [
        ApiKey(id="k1", name="Pessoal", key="AIza1234567890abcdef1234", active=False, status="ok"),
        ApiKey(id="k2", name="Trabalho", key="AIza9999888877776666m3Fd", active=True, status="ok"),
    ]
    save_keys(tmp_path, keys)

    path = tmp_path / "keys.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    loaded = load_keys(tmp_path, env={})
    assert [(k.id, k.name, k.key, k.active) for k in loaded] == [
        ("k1", "Pessoal", "AIza1234567890abcdef1234", False),
        ("k2", "Trabalho", "AIza9999888877776666m3Fd", True),
    ]
    assert active_key(tmp_path, env={}) == "AIza9999888877776666m3Fd"


def test_keys_import_from_env_file_once_without_modifying_env(tmp_path):
    env_file = tmp_path / "env"
    env_content = "GEMINI_API_KEY=AIzaSECRETKEY12345678\n"
    env_file.write_text(env_content, encoding="utf-8")

    loaded = load_keys(tmp_path, import_env=True, env={})
    assert len(loaded) == 1
    assert loaded[0].name == "Main"
    assert loaded[0].key == "AIzaSECRETKEY12345678"
    assert loaded[0].active is True
    assert env_file.read_text(encoding="utf-8") == env_content

    keys_path = tmp_path / "keys.json"
    assert keys_path.exists()
    assert stat.S_IMODE(keys_path.stat().st_mode) == 0o600

    # Once keys.json exists (even empty), env is no longer used.
    save_keys(tmp_path, [])
    assert load_keys(tmp_path, import_env=True, env={"GEMINI_API_KEY": "OTHER"}) == []
    assert active_key(tmp_path, env={"GEMINI_API_KEY": "OTHER"}) is None


def test_keys_fallback_to_env_mapping_when_keys_json_missing(tmp_path):
    assert active_key(tmp_path, env={"GEMINI_API_KEY": "  AIzaFromEnv1234  "}) == "AIzaFromEnv1234"
    assert not (tmp_path / "keys.json").exists()


def test_key_repr_and_mask_never_expose_secret():
    secret = "AIzaSuperSecretTokenValue9999"
    k = ApiKey(id="p", name="Pessoal", key=secret, active=True)
    assert secret not in repr(k)
    masked = mask_key(secret)
    assert masked.startswith("AIza") and masked.endswith("9999")
    assert "SuperSecret" not in masked


def test_assistants_builtins_come_from_prompts(tmp_path):
    items = load_assistants(tmp_path)
    assert [a.id for a in items] == ["mixed", "tech-candidate", "leetcode"]
    for a in items:
        assert a.builtin is True
        assert a.ask == ASK_PROMPTS[a.id]
        assert a.auto == AUTO_PROMPTS[a.id]
    by_id = {a.id: a for a in items}
    assert by_id["mixed"].width == "answer"
    assert by_id["tech-candidate"].width == "narrow"
    assert by_id["leetcode"].width == "wide"


def test_assistants_save_stores_only_diffs_and_customs(tmp_path):
    items = builtin_assistants()
    items[1].ask = "Custom tech ask prompt"
    items[1].model = "gemini-2.5-pro"
    custom = Assistant(
        id="check",
        name="Checagem de dados",
        short="Checagem",
        desc="Confere números contra a pauta.",
        width="narrow",
        model="",
        menu=True,
        ask="Confira os dados.",
        auto="SKIP se não houver dado.",
        builtin=False,
    )
    items.append(custom)
    save_assistants(tmp_path, items)

    raw = json.loads((tmp_path / "assistants.json").read_text(encoding="utf-8"))
    assert set(raw["overrides"]) == {"tech-candidate"}
    assert set(raw["overrides"]["tech-candidate"]) == {"ask", "model"}
    assert len(raw["custom"]) == 1 and raw["custom"][0]["id"] == "check"

    reloaded = load_assistants(tmp_path)
    assert [a.id for a in reloaded] == ["mixed", "tech-candidate", "leetcode", "check"]
    assert reloaded[1].ask == "Custom tech ask prompt"
    assert reloaded[1].auto == AUTO_PROMPTS["tech-candidate"]
    assert reloaded[1].model == "gemini-2.5-pro"
    assert reloaded[3].builtin is False
    assert reloaded[3].ask == "Confira os dados."


def test_keys_without_provider_are_gemini(tmp_path):
    (tmp_path / "keys.json").write_text(
        '{"version": 1, "keys": [{"id": "a", "name": "A", "key": "AIzaOld", "active": true}]}',
        encoding="utf-8",
    )
    assert [k.provider for k in load_keys(tmp_path, env={})] == ["gemini"]
    assert active_keys(tmp_path, env={}) == {"gemini": "AIzaOld"}


def test_one_active_key_per_provider(tmp_path):
    save_keys(
        tmp_path,
        [
            ApiKey(id="g1", name="G1", key="gem-1", active=True),
            ApiKey(id="g2", name="G2", key="gem-2", active=True),
            ApiKey(id="c1", name="C1", key="cla-1", active=True, provider="claude"),
            ApiKey(id="d1", name="D1", key="dee-1", active=False, provider="deepseek"),
        ],
    )
    assert [(k.id, k.provider, k.active) for k in load_keys(tmp_path, env={})] == [
        ("g1", "gemini", True),
        ("g2", "gemini", False),
        ("c1", "claude", True),
        ("d1", "deepseek", False),
    ]
    assert active_keys(tmp_path, env={}) == {"gemini": "gem-1", "claude": "cla-1"}
    assert active_key(tmp_path, env={}) == "gem-1"


def test_key_of_unknown_provider_is_rejected(tmp_path):
    """Sending it anywhere would hand the secret to the wrong company."""
    (tmp_path / "keys.json").write_text(
        '{"keys": [{"id": "a", "name": "A", "key": "SECRET", "provider": "acme"}]}',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as exc:
        load_keys(tmp_path, env={})
    assert "acme" in str(exc.value) and "SECRET" not in str(exc.value)


def test_builtin_description_has_a_code_until_the_user_changes_it(tmp_path):
    items = builtin_assistants()
    assert items[1].public_dict()["desc"] == "Short spoken answers, in the narrow card."
    assert items[1].public_dict()["desc_code"] == "assistant.tech_candidate.desc"
    items[1].desc = "Mine"
    save_assistants(tmp_path, items)
    assert load_assistants(tmp_path)[1].public_dict()["desc_code"] is None


def test_interface_language_is_never_saved_as_an_edit(tmp_path):
    i18n.use("pt_BR")
    try:
        save_assistants(tmp_path, load_assistants(tmp_path))
    finally:
        i18n.use("en")
    assert json.loads((tmp_path / "assistants.json").read_text())["overrides"] == {}
