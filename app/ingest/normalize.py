import re
import unicodedata

SOFT_HYPHEN = "\u00ad"
WRAP_MARK = "↪"

_QUOTES = str.maketrans({
    "“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
    "‘": "'", "’": "'",
})
_DASHES = str.maketrans({"–": "-", "—": "-", "\u2010": "-", "\u2011": "-"})
_SOFT_HYPHEN_WRAP = re.compile(SOFT_HYPHEN + r"[ \t]*\n[ \t]*")
_HYPHEN_WRAP = re.compile(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)")
_WHITESPACE = re.compile(r"\s+")


def normalize(text: str, merge_hyphenation: bool = True) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _SOFT_HYPHEN_WRAP.sub("", text)
    text = text.replace(SOFT_HYPHEN, "").replace(WRAP_MARK, "")
    text = text.translate(_QUOTES).translate(_DASHES)
    text = _HYPHEN_WRAP.sub("" if merge_hyphenation else "-", text)  # 3.
    text = _WHITESPACE.sub(" ", text)
    return text.strip()


def quote_in_text(quote: str, text: str) -> bool:
    for merge in (True, False):
        q = normalize(quote, merge_hyphenation=merge)
        if q and q in normalize(text, merge_hyphenation=merge):
            return True
    return False