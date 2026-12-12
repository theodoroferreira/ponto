"""Language files stay consistent with each other and with the code that uses them."""

import json
import re
import warnings
from pathlib import Path

import pytest

from ponto.i18n import LOCALES_DIR, load_catalogs

REPO = Path(__file__).resolve().parents[1]
FILES = sorted(LOCALES_DIR.glob("*.json"))
EN = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
SOURCES = [
    *(REPO / "src/ponto").rglob("*.py"),
    REPO / "extension/ponto@local/extension.js",
    *(REPO / "extension/ponto@local/lib").glob("*.js"),
]
PLACEHOLDER = re.compile(r"\{\w+\}")
CALL = re.compile(r"""\b(?:t|_t|msg|_tr)\(\s*(?:\w+(?:\.\w+)*,\s*)?["']([a-z]\w*(?:\.\w+)+)["']""")
QUOTED = re.compile(r"""["']([a-z]\w*(?:\.\w+)+)["']""")


def _pairs(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=list)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_language_file(path):
    assert re.fullmatch(r"[a-z]{2,3}(_[A-Z]{2})?", path.stem), "name it like es.json or es_MX.json"
    assert path.stem in load_catalogs(), "must be a flat JSON object of texts with _name"
    pairs = _pairs(path)
    texts = dict(pairs)
    assert len(texts) == len(pairs), "repeated keys"
    assert not set(texts) - set(EN), "keys that do not exist in en.json"
    for key, text in texts.items():
        assert text, f"{key} is empty"
        assert set(PLACEHOLDER.findall(text)) == set(PLACEHOLDER.findall(EN[key])), f"variables of {key}"
    if missing := sorted(set(EN) - set(texts)):
        warnings.warn(f"{path.name}: shown in English until translated: {', '.join(missing)}", stacklevel=1)


def test_every_key_the_code_asks_for_exists():
    used = {(p.name, k) for p in SOURCES for k in CALL.findall(p.read_text(encoding="utf-8"))}
    assert used
    assert not [(name, key) for name, key in sorted(used) if key not in EN]


def test_no_text_is_left_unused():
    quoted = {k for p in SOURCES for k in QUOTED.findall(p.read_text(encoding="utf-8"))}
    assert not sorted(set(EN) - quoted - {"_name"})


def test_interface_code_has_no_text_of_its_own():
    """Accents give away Portuguese text written straight in the code."""
    files = [
        p for p in SOURCES
        if p.name != "answer.py"  # prompts for the models, not interface
    ]
    accented = re.compile(r"[áâãàéêíóôõúç]", re.IGNORECASE)
    left = [
        f"{p.name}:{n}: {line.strip()}"
        for p in files
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if accented.search(line.replace("résumé", "").replace("Résumé", ""))
    ]
    assert not left
