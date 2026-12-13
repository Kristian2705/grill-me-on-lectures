from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app.generation import Chunk

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_FILE_NAME = re.compile(r"^L(\d+)-(\d+)\.txt$")


@dataclass(frozen=True)
class SectionFile:
    lecture: int
    section: int
    concept: str
    text: str


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    parts, current = [], ""
    for sentence in _SENTENCE_END.split(paragraph):
        if current and len(current) + 1 + len(sentence) > max_chars:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}" if current else sentence
    if current:
        parts.append(current)
    return parts


def split_into_chunks(text: str, lecture: int, section: int, max_chars: int = 800) -> list[Chunk]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in paragraphs:
        pieces.extend(_split_long(p, max_chars) if len(p) > max_chars else [p])

    texts: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + 2 + len(piece) > max_chars:
            texts.append(current)
            current = piece
        else:
            current = f"{current}\n\n{piece}" if current else piece
    if current:
        texts.append(current)

    return [Chunk(f"L{lecture:02d}-{section}-{i}", t) for i, t in enumerate(texts, start=1)]


def load_section_file(path: Path) -> SectionFile:
    m = _FILE_NAME.match(path.name)
    if not m:
        raise ValueError(f"Името {path.name!r} не е от вида L03-2.txt (лекция-раздел).")
    first, _, body = path.read_text(encoding="utf-8-sig").partition("\n")
    concept = first.strip().removeprefix("Понятие:").strip()
    if not concept:
        raise ValueError(f"{path.name}: първият ред трябва да е 'Понятие: <име>'.")
    return SectionFile(int(m[1]), int(m[2]), concept, body.strip())