import json
from pathlib import Path

import pytest

from ponto import i18n

CASES = json.loads((Path(__file__).parent / "data/locale_cases.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _english():
    i18n.use("en")
    yield
    i18n.use("en")


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['setting']}:{','.join(c['preferred'])}")
def test_resolve(case):
    assert i18n.resolve(case["setting"], case["preferred"], case["codes"]) == case["want"]


def test_both_languages_are_offered_by_their_own_name():
    assert dict(i18n.available())["en"] == "English"
    assert dict(i18n.available())["pt_BR"] == "Português (Brasil)"


def test_t_uses_the_current_language_then_english_then_the_key(monkeypatch):
    monkeypatch.setattr(i18n, "_catalogs", {
        "en": {"_name": "English", "a.x": "hello {name}", "a.y": "only english"},
        "xx": {"_name": "X", "a.x": "oi {name}"},
    })
    i18n.use("xx")
    assert i18n.t("a.x", name="Ana") == "oi Ana"
    assert i18n.t("a.y") == "only english"
    assert i18n.t("a.z") == "a.z"
    i18n.use("nope")
    assert i18n.current() == "en"


def test_t_leaves_unknown_placeholders_alone(monkeypatch):
    monkeypatch.setattr(i18n, "_catalogs", {"en": {"_name": "English", "a.x": "{a} in {default_language}"}})
    assert i18n.t("a.x", a="{b}", b="no") == "{b} in {default_language}"


def test_broken_locale_files_are_skipped(tmp_path):
    (tmp_path / "en.json").write_text('{"_name": "English", "a.x": "hi"}', encoding="utf-8")
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    (tmp_path / "list.json").write_text("[]", encoding="utf-8")
    (tmp_path / "noname.json").write_text('{"a.x": "hi"}', encoding="utf-8")
    (tmp_path / "nested.json").write_text('{"_name": "N", "a": {"x": "hi"}}', encoding="utf-8")
    assert list(i18n.load_catalogs(tmp_path)) == ["en"]
    assert i18n.load_catalogs(tmp_path / "missing") == {}


def test_message_is_english_text_that_can_be_translated():
    m = i18n.msg("error.missing_key", provider="Claude")
    assert m == "no API key for Claude"
    assert (m.code, m.params) == ("error.missing_key", {"provider": "Claude"})
    i18n.use("pt_BR")
    assert i18n.msg("error.missing_key", provider="Claude") == "no API key for Claude"
    assert i18n.localize(m) == "sem chave de API do Claude"
    assert i18n.localize("HTTP 500") == "HTTP 500"


def test_message_of_keeps_the_message_inside_an_exception():
    m = i18n.msg("error.missing_key", provider="Claude")
    assert i18n.message_of(ValueError(m)) is m
    assert i18n.message_of(ValueError("raw")) == "raw"


def test_wire_round_trip():
    m = i18n.msg("error.missing_key", provider="Claude")
    data = json.loads(json.dumps(i18n.to_wire("error", m)))
    assert data == {
        "error": "no API key for Claude",
        "error_code": "error.missing_key",
        "error_params": {"provider": "Claude"},
    }
    i18n.use("pt_BR")
    assert i18n.from_wire(data, "error") == "sem chave de API do Claude"
    assert i18n.from_wire(i18n.to_wire("error", None), "error") is None
    assert i18n.from_wire(i18n.to_wire("error", "raw"), "error") == "raw"


def test_wire_from_another_version_shows_its_text():
    i18n.use("pt_BR")
    assert i18n.from_wire({"error": "olá"}, "error") == "olá"
    newer = {"error": "new thing", "error_code": "error.not_here_yet", "error_params": {}}
    assert i18n.from_wire(newer, "error") == "new thing"
    assert i18n.from_wire({"error": "x", "error_code": 3, "error_params": []}, "error") == "x"


def test_numbers():
    assert (i18n.decimal(0.5), i18n.grouped(50000)) == ("0.5", "50,000")
    i18n.use("pt_BR")
    assert (i18n.decimal(0.5), i18n.grouped(50000)) == ("0,5", "50.000")
