import pytest

from app.ingest.normalize import count_words, normalize, quote_in_text


@pytest.mark.parametrize("a, b", [
    ("\ufb01nal", "final"),
    ("ембе\u00ad\nдинг", "ембединг"),
    ("ембе\u00adдинг", "ембединг"),
    ("self-\nhealing", "selfhealing"),
    ("provider - agnostic", "provider-agnostic"),
    ("a \u2013 b \u2014 c", "a-b-c"),
    ("ци\u200bтат", "цитат"),
    ("\ufeffцитат", "цитат"),
    ("foo(\u21aabar)", "foo(bar)"),
    ("cyxo", "сухо"),
    ("COXA", "соха"),
    ("ЗДРАВЕЙ", "здравей"),
    ("Stra\u00dfe", "STRASSE"),
    ("\u201e\u0446\u0438\u0442\u0430\u0442\u201c", '"цитат"'),
    ("don\u2019t", "don't"),
    ("a   b\n\nc\u00a0d", "a b c d"),
])
def test_normalize_equivalent(a, b):
    assert normalize(a) == normalize(b)


def test_normalize_absolute():
    assert normalize("  ЗДРАВЕЙ,   свят  ") == "здравей, свят"
    assert normalize("ембе-\nдинг") == "ембединг"


def test_different_words_stay_different():
    assert normalize("RAG извлича") != normalize("RAG не извлича")


def test_normalize_is_idempotent():
    once = normalize("\u201eA\u201c \u2013 ембе-\nдинг\u00ad  Cyxo")
    assert normalize(once) == once


CHUNK = "Слоят е provider-\nagnostic, а ембе-\nдингът се смята веднъж. \u201cЦитат\u201d."


@pytest.mark.parametrize("quote", [
    "provider-agnostic",
    "ембедингът",
    'Цитат"',
    "  provider-agnostic,  а ",
    "СЛОЯТ Е PROVIDER-AGNOSTIC",
])
def test_quote_found(quote):
    assert quote_in_text(quote, CHUNK)


@pytest.mark.parametrize("quote", ["нещо друго", "", "   ", "слоят не е provider-agnostic"])
def test_quote_not_found(quote):
    assert not quote_in_text(quote, CHUNK)


def test_count_words_uses_original_text():
    assert count_words("self-healing retry loop") == 3
    assert count_words("  едно   две  ") == 2