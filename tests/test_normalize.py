import pytest

from app.ingest.normalize import normalize, quote_in_text


@pytest.mark.parametrize("raw, expected", [
    ("\ufb01nal", "final"),
    ("ембе\u00adдинг", "ембединг"),
    ("ембе\u00ad\nдинг", "ембединг"),
    ("foo(↪bar)", "foo(bar)"),
    ("„цитат“ и “quote”", '"цитат" и "quote"'),
    ("a – b — c", "a - b - c"),
    ("a   b\n\nc\u00a0d", "a b c d"),
    ("  hi  ", "hi"),
    ("ембе-\nдинг", "ембединг"),
    ("ембе-\r\nдинг", "ембединг"),
])
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_hyphenation_keep_variant():
    assert normalize("provider-\nagnostic", merge_hyphenation=False) == "provider-agnostic"


def test_normalize_is_idempotent():
    once = normalize("„A“ – ембе-\nдинг\u00ad  ")
    assert normalize(once) == once


CHUNK = "Слоят е provider-\nagnostic, а ембе-\nдингът се смята веднъж. “Цитат”."


@pytest.mark.parametrize("quote", [
    "provider-agnostic",
    "ембедингът",
    'Цитат"',
    "  provider-agnostic,  а ",
])
def test_quote_found(quote):
    assert quote_in_text(quote, CHUNK)


@pytest.mark.parametrize("quote", ["нещо друго", "", "   "])
def test_quote_not_found(quote):
    assert not quote_in_text(quote, CHUNK)