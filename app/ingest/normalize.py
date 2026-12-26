"""Нормализация за дословните проверки (docs/decisions.md, §6).

Една и съща функция се прилага към двете страни на сравнението:
откъс от материала и цитат; отговор на студента и откъс от него.
Съвпадението е точен подниз върху нормализирания текст, без fuzzy логика.
Потребителят винаги вижда оригиналния текст.
"""
import re
import unicodedata

QUOTE_MIN_WORDS = 4
QUOTE_MAX_WORDS = 40
EXCERPT_MIN_WORDS = 3

_DASHES = re.compile(r"\s*[\u00ad\-\u2010\u2011\u2012\u2013\u2014\u2015\u2212]\s*")

_INVISIBLE = dict.fromkeys(
    map(ord, "\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u2194\u21aa"), None
)

_LATIN_TO_CYRILLIC = str.maketrans({
    "a": "а", "e": "е", "o": "о", "p": "р", "c": "с", "x": "х", "y": "у",
    "A": "А", "E": "Е", "O": "О", "P": "Р", "C": "С", "X": "Х", "Y": "У",
})

_QUOTES = str.maketrans({ch: '"' for ch in "“”„‟«»‹›‘’‚‛'`´″"})

_WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _DASHES.sub("", text)
    #
    text = text.translate(_INVISIBLE)
    text = text.translate(_LATIN_TO_CYRILLIC)
    text = text.translate(_QUOTES)
    text = text.casefold()
    return _WHITESPACE.sub(" ", text).strip()


def quote_in_text(quote: str, text: str) -> bool:
    """Точно съвпадение (подниз) след нормализация на двете страни."""
    q = normalize(quote)
    return bool(q) and q in normalize(text)


def count_words(text: str) -> int:
    """Брой думи в оригиналния текст (не в нормализирания, където тиретата изчезват)."""
    return len(text.split())