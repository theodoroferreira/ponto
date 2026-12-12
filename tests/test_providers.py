import pytest

from ponto.config import Config
from ponto.providers import PROVIDERS, get_provider, provider_of, reads_images


@pytest.mark.parametrize(
    ("model", "provider"),
    [
        ("gemini-3.8-flash", "gemini"),
        ("claude-opus-5-5", "claude"),
        ("gpt-6.2-sol", "chatgpt"),
        ("chatgpt-4o-latest", "chatgpt"),
        ("o3-mini", "chatgpt"),
        ("deepseek-flash", "deepseek"),
        ("keep-me", "gemini"),
        ("openthing", "gemini"),
    ],
)
def test_provider_of_model(model, provider):
    assert provider_of(model) == provider


def test_every_default_model_belongs_to_its_provider():
    assert [p.id for p in PROVIDERS] == ["gemini", "claude", "chatgpt", "deepseek"]
    for p in PROVIDERS:
        assert {p.answer_model, p.auto_model} <= set(p.models)
        assert {provider_of(m) for m in p.models} == {p.id}
        assert reads_images(p.answer_model)
    gemini = get_provider("gemini")
    assert (gemini.answer_model, gemini.auto_model) == (Config().answer_model, Config().auto_model)


def test_deepseek_pro_does_not_read_images():
    assert not reads_images("deepseek-v4-pro")
    assert reads_images("deepseek-flash")
