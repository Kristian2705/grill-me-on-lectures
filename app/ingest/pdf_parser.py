from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf

from app.generation import Chunk
from app.ingest.chunking import split_into_chunks


class ParseError(Exception):
        """PDF-ът не може да се раздели на раздели с избраната стратегия."""

@dataclass(frozen=True)
class Line:
    text: str
    page: int
    block: int


@dataclass(frozen=True)
class Section:
    lecture: int
    section: int
    title: str
    page: int
    chunks: list[Chunk]


@dataclass
class ParseResult:
    sections: list[Section]
    mode: str
    removed: dict[str, int]
    preamble_lines: int
    warnings: list[str] = field(default_factory=list)



def read_pages(doc) -> list[list[Line]]:
    pages: list[list[Line]] = []
    for pno, page in enumerate(doc, start=1):
        lines: list[Line] = []
        for b in page.get_text("blocks", sort=True):
            if b[6] != 0:
                continue
            for raw in b[4].splitlines():
                text = raw.strip()
                if text:
                    lines.append(Line(text, pno, int(b[5])))
        pages.append(lines)
    return pages



_PAGE_NUM = re.compile(
    r"^(?:page\s*)?\d+(?:\s*(?:of|/|от)\s*\d+)?$"
    r"|^(?:стр\.?|страница)\s*\d+(?:\s*(?:от|/)\s*\d+)?$",
    re.IGNORECASE,
)
_LICENSE = re.compile(r"©|\bCC[ -]BY\b", re.IGNORECASE)


def _digits_key(text: str) -> str:
    return re.sub(r"\d+", "#", text.lower())


def _edge_indices(lines: list[Line], edge_blocks: int) -> list[int]:
    order: list[int] = []
    for ln in lines:
        if ln.block not in order:
            order.append(ln.block)
    edge = set(order[:edge_blocks]) | set(order[-edge_blocks:])
    return [i for i, ln in enumerate(lines) if ln.block in edge]


def strip_headers_footers(
    pages: list[list[Line]], edge_blocks: int = 2, min_ratio: float = 0.4, min_pages: int = 3,
) -> tuple[list[list[Line]], dict[str, int]]:
    """Маха редове от краищата на страниците, които се повтарят (числата се игнорират),
    редове само с номер на страница и редове с лиценз/©."""
    counts: Counter[str] = Counter()
    for lines in pages:
        counts.update({_digits_key(lines[i].text) for i in _edge_indices(lines, edge_blocks)})
    threshold = max(min_pages, math.ceil(min_ratio * len(pages)))

    removed: dict[str, int] = {}
    sample: dict[str, str] = {}
    cleaned: list[list[Line]] = []
    for lines in pages:
        drop: set[int] = set()
        for i in _edge_indices(lines, edge_blocks):
            text = lines[i].text
            key = _digits_key(text)
            if _PAGE_NUM.match(text) or _LICENSE.search(text) or counts[key] >= threshold:
                drop.add(i)
                sample.setdefault(key, text)
        for key in {_digits_key(lines[i].text) for i in drop}:
            removed[sample[key]] = removed.get(sample[key], 0) + 1
        cleaned.append([ln for i, ln in enumerate(lines) if i not in drop])
    return cleaned, removed



@dataclass(frozen=True)
class Anchor:
    cut: int
    body_start: int
    number: int
    title: str


_LEADER = re.compile(r"\.{3,}|…")


def _match_heading(text: str, lecture: int, depth: int) -> tuple[int, str] | None:
    if depth == 1:
        m = re.match(r"^(\d{1,2})\.?\s+(\S.*)$", text)
        num, title = (int(m[1]), m[2].strip()) if m else (0, "")
    else:
        m = re.match(r"^(\d{1,2})\.(\d{1,2})\.?\s+(\S.*)$", text)
        if not m or int(m[1]) != lecture:
            return None
        num, title = int(m[2]), m[3].strip()
    if not m:
        return None
    if len(title) > 100 or not title[0].isalpha() or title[-1] in ".:,;" or _LEADER.search(title):
        return None
    return num, title


def find_numbered_headings(lines: list[Line], lecture: int, depth: int = 1) -> list[Anchor]:
    anchors: list[Anchor] = []
    expected = 1
    for i, ln in enumerate(lines):
        h = _match_heading(ln.text, lecture, depth)
        if h is None or h[0] != expected:
            continue
        anchors.append(Anchor(i, i + 1, h[0], h[1]))
        expected += 1
    return anchors


def _title_key(text: str) -> str:
    text = re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", text.strip().lower())
    return re.sub(r"[\W_]+", " ", text).strip()


def anchors_from_toc(doc, lines: list[Line], level: int) -> tuple[list[Anchor], list[str]]:
    entries = [(t, p) for lvl, t, p in doc.get_toc() if lvl == level and p >= 1]
    warnings: list[str] = []
    found: list[tuple[int, int, str]] = []  # (cut, body_start, title)
    for title, page in entries:
        page_idx = [i for i, ln in enumerate(lines) if ln.page >= page]
        if not page_idx:
            warnings.append(f"TOC: страница {page} ('{title}') няма текст, прескачам.")
            continue
        first = page_idx[0]
        tk = _title_key(title)
        hit = None
        for i in page_idx:
            if lines[i].page != lines[first].page:
                break
            lk = _title_key(lines[i].text)
            if lk == tk or (len(lk) >= 5 and tk.startswith(lk)):
                hit = i
                break
        if hit is None:
            warnings.append(f"TOC: не намерих реда със заглавие '{title}' на стр. {page}; "
                            "разделът започва от началото на страницата.")
            found.append((first, first, title))
        else:
            found.append((hit, hit + 1, title))

    cleaned: list[tuple[int, int, str]] = []
    for cut, body, title in found:
        if cleaned and cut <= cleaned[-1][0]:
            warnings.append(f"TOC: '{title}' се пресича с предишния раздел, прескачам.")
            continue
        cleaned.append((cut, body, title))

    prefixes = [re.match(r"^(\d{1,2})[.\s]", t) for _, _, t in cleaned]
    nums = [int(m[1]) if m else None for m in prefixes]
    use_prefix = bool(nums) and None not in nums and nums == sorted(set(nums))
    numbers = nums if use_prefix else list(range(1, len(cleaned) + 1))
    return [Anchor(c, b, n, t) for (c, b, t), n in zip(cleaned, numbers)], warnings



def _paragraph_text(lines: list[Line]) -> str:
    """Редовете от един блок образуват абзац; блоковете се делят с празен ред."""
    paragraphs: list[list[str]] = []
    prev: tuple[int, int] | None = None
    for ln in lines:
        key = (ln.page, ln.block)
        if key != prev:
            paragraphs.append([])
            prev = key
        paragraphs[-1].append(ln.text)
    return "\n\n".join("\n".join(p) for p in paragraphs)


def _sections_from_anchors(
    anchors: list[Anchor], lines: list[Line], lecture: int, max_chars: int,
) -> list[Section]:
    sections = []
    for k, a in enumerate(anchors):
        end = anchors[k + 1].cut if k + 1 < len(anchors) else len(lines)
        chunks = split_into_chunks(_paragraph_text(lines[a.body_start:end]), lecture, a.number, max_chars)
        sections.append(Section(lecture, a.number, a.title, lines[a.cut].page, chunks))
    return sections


def _sections_from_slides(
    pages: list[list[Line]], lecture: int, max_chars: int,
) -> tuple[list[Section], list[str]]:
    sections, warnings = [], []
    for pno, lines in enumerate(pages, start=1):
        if len(lines) < 2:
            warnings.append(f"Слайд {pno}: няма съдържание освен заглавието, прескачам.")
            continue
        chunks = split_into_chunks(_paragraph_text(lines[1:]), lecture, pno, max_chars)
        sections.append(Section(lecture, pno, lines[0].text, pno, chunks))
    return sections, warnings


def guess_lecture(path: str | Path) -> int | None:
    m = re.search(r"(?<!\d)\d{1,2}(?!\d)", Path(path).stem)
    return int(m.group()) if m else None


def parse_pdf(
    path: str | Path,
    lecture: int | None = None,
    mode: str = "auto",
    max_chars: int = 800,
    toc_level: int = 1,
    heading_depth: int = 1,
) -> ParseResult:
    lecture = lecture if lecture is not None else guess_lecture(path)
    if lecture is None:
        raise ParseError("Не мога да позная номера на лекцията от името на файла; подай --lecture.")

    with pymupdf.open(path) as doc:
        pages, removed = strip_headers_footers(read_pages(doc))
        flat = [ln for lines in pages for ln in lines]
        if not flat:
            raise ParseError("PDF-ът няма текстов слой (сканиран ли е?).")

        if mode == "auto":
            landscape = sum(1 for p in doc if p.rect.width > p.rect.height)
            if landscape > len(doc) / 2:
                mode = "slides"
            elif sum(1 for e in doc.get_toc() if e[0] == toc_level) >= 2:
                mode = "toc"
            elif len(find_numbered_headings(flat, lecture, heading_depth)) >= 2:
                mode = "headings"
            else:
                raise ParseError("Не намерих структура: няма TOC, няма номерирани заглавия, "
                                 "не са слайдове. Пробвай --mode и --toc-level/--heading-depth.")

        warnings: list[str] = []
        if mode == "slides":
            sections, warnings = _sections_from_slides(pages, lecture, max_chars)
            preamble = 0
        else:
            if mode == "toc":
                anchors, warnings = anchors_from_toc(doc, flat, toc_level)
            elif mode == "headings":
                anchors = find_numbered_headings(flat, lecture, heading_depth)
            else:
                raise ParseError(f"Непознат режим: {mode!r}")
            if not anchors:
                raise ParseError(f"Режим {mode}: не са намерени раздели.")
            sections = _sections_from_anchors(anchors, flat, lecture, max_chars)
            preamble = anchors[0].cut

    empty = [s.section for s in sections if not s.chunks]
    if empty:
        warnings.append(f"Раздели без текст (проверете ги): {empty}")
    return ParseResult(sections, mode, removed, preamble, warnings)



def _report(res: ParseResult, show: int | None) -> None:
    print(f"Режим: {res.mode} | раздели: {len(res.sections)} | "
          f"редове преди първия раздел (отпаднали): {res.preamble_lines}")
    print("\nМахнати колонтитули (пример, на колко страници):")
    for text, n in sorted(res.removed.items(), key=lambda kv: -kv[1])[:10]:
        print(f"  {n:3}x  {text[:90]!r}")
    if not res.removed:
        print("  (нищо)")
    print("\nРаздели:")
    for s in res.sections:
        chars = sum(len(c.text) for c in s.chunks)
        print(f"  {s.section:3}  стр.{s.page:3}  chunk-ове={len(s.chunks):2}  знаци={chars:5}  {s.title[:60]}")
    for w in res.warnings:
        print("ВНИМАНИЕ:", w)
    if show is not None:
        match = [s for s in res.sections if s.section == show]
        if not match:
            print(f"\nНяма раздел {show}.")
            return
        print(f"\n--- chunk-ове на раздел {show} ---")
        for c in match[0].chunks:
            print(f"[{c.chunk_id}]\n{c.text}\n")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--lecture", type=int)
    ap.add_argument("--mode", choices=["auto", "toc", "headings", "slides"], default="auto")
    ap.add_argument("--max-chars", type=int, default=800)
    ap.add_argument("--toc-level", type=int, default=1)
    ap.add_argument("--heading-depth", type=int, choices=[1, 2], default=1)
    ap.add_argument("--show", type=int, help="покажи chunk-овете на този раздел")
    args = ap.parse_args()
    try:
        res = parse_pdf(args.pdf, args.lecture, args.mode, args.max_chars,
                        args.toc_level, args.heading_depth)
    except ParseError as e:
        sys.exit(f"ГРЕШКА: {e}")
    _report(res, args.show)


if __name__ == "__main__":
    main()