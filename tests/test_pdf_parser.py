import pymupdf
import pytest

from app.ingest.pdf_parser import ParseError, guess_lecture, parse_pdf

HEADER = "\u00a9 2026 Course notes CC BY-NC-ND 4.0"


def make_pdf(path, pages, landscape=False, toc=None, header=True):
    w, h = (842, 595) if landscape else (595, 842)
    doc = pymupdf.open()
    for n, items in enumerate(pages, start=1):
        page = doc.new_page(width=w, height=h)
        if header:
            page.insert_textbox(pymupdf.Rect(40, 20, w - 40, 40), HEADER, fontsize=8)
            page.insert_textbox(pymupdf.Rect(40, h - 40, w - 40, h - 20), f"Page {n} of {len(pages)}", fontsize=8)
        y = 80
        for text, size in items:
            height = 40 if size > 12 else 70
            page.insert_textbox(pymupdf.Rect(50, y, w - 50, y + height), text, fontsize=size)
            y += height + 25
    if toc:
        doc.set_toc(toc)
    doc.save(path)
    doc.close()


NOTES = [
    [("Lecture title page", 20)],
    [("1. Introduction", 16),
     ("The model returns structured output. The schema is the single source of truth.", 11),
     ("Second paragraph about retries and backoff.", 11)],
    [("2. Schemas", 16),
     ("Fields that may be missing are optional. Otherwise the model invents a value.", 11),
     ("1. first list item without any dot at the end", 11),
     ("Code: provider-agnostic layer", 11)],
    [("3. Errors", 16),
     ("Check the stop reason before parsing the response.", 11)],
]


def test_guess_lecture():
    assert guess_lecture("pdfs/Lecture 4 - Streaming.pdf") == 4
    assert guess_lecture("L03.pdf") == 3
    assert guess_lecture("slides_2026.pdf") is None


def test_headings_mode(tmp_path):
    f = tmp_path / "L03.pdf"
    make_pdf(f, NOTES)
    res = parse_pdf(f)
    assert res.mode == "headings"
    assert [s.section for s in res.sections] == [1, 2, 3]
    assert [s.title for s in res.sections] == ["Introduction", "Schemas", "Errors"]
    text2 = "\n".join(c.text for c in res.sections[1].chunks)
    assert "provider-agnostic" in text2
    assert "first list item" in text2  # номерираният списък не е заглавие
    assert res.sections[0].chunks[0].chunk_id == "L03-1-1"
    assert res.preamble_lines >= 1  # заглавната страница отпада


def test_headers_and_footers_removed(tmp_path):
    f = tmp_path / "L03.pdf"
    make_pdf(f, NOTES)
    res = parse_pdf(f)
    all_text = "\n".join(c.text for s in res.sections for c in s.chunks)
    assert "CC BY" not in all_text
    assert "Page 2 of 4" not in all_text
    assert any("CC BY" in k for k in res.removed)


def test_toc_mode_with_unnumbered_titles(tmp_path):
    pages = [
        [("Introduction", 16), ("Body one is here for the first section.", 11)],
        [("Schemas", 16), ("Body two is here for the second section.", 11)],
        [("Errors", 16), ("Body three is here for the third section.", 11)],
    ]
    f = tmp_path / "L05.pdf"
    make_pdf(f, pages, toc=[[1, "Introduction", 1], [1, "Schemas", 2], [1, "Errors", 3]])
    res = parse_pdf(f)
    assert res.mode == "toc"
    assert [s.title for s in res.sections] == ["Introduction", "Schemas", "Errors"]
    assert [s.section for s in res.sections] == [1, 2, 3]
    assert "Body two" in res.sections[1].chunks[0].text
    assert "Body two" not in res.sections[0].chunks[0].text
    assert "Schemas" not in res.sections[1].chunks[0].text  # заглавието не е в тялото


def test_toc_two_sections_on_one_page(tmp_path):
    pages = [
        [("Alpha", 16), ("Alpha body text.", 11), ("Beta", 16), ("Beta body text.", 11)],
        [("Gamma", 16), ("Gamma body text.", 11)],
        [("Delta", 16), ("Delta body text.", 11)],
    ]
    f = tmp_path / "L02.pdf"
    make_pdf(f, pages, toc=[[1, "Alpha", 1], [1, "Beta", 1], [1, "Gamma", 2], [1, "Delta", 3]])
    res = parse_pdf(f)
    texts = {s.title: " ".join(c.text for c in s.chunks) for s in res.sections}
    assert "Alpha body" in texts["Alpha"] and "Beta body" not in texts["Alpha"]
    assert "Beta body" in texts["Beta"]


def test_slides_mode(tmp_path):
    pages = [
        [("Slide one title", 20), ("point a", 12), ("point b", 12)],
        [("Slide two title", 20), ("point c", 12)],
        [("Only a title", 20)],
        [("Slide four title", 20), ("point d", 12)],
    ]
    f = tmp_path / "L07.pdf"
    make_pdf(f, pages, landscape=True)
    res = parse_pdf(f)
    assert res.mode == "slides"
    assert [s.section for s in res.sections] == [1, 2, 4]
    assert res.sections[0].title == "Slide one title"
    assert res.warnings  # слайдът само със заглавие е прескочен


def test_no_structure_raises(tmp_path):
    f = tmp_path / "L01.pdf"
    make_pdf(f, [[("Just some text without structure at all here.", 11)]] * 3)
    with pytest.raises(ParseError):
        parse_pdf(f)


def test_lecture_required_when_name_has_no_number(tmp_path):
    f = tmp_path / "notes.pdf"
    make_pdf(f, NOTES)
    with pytest.raises(ParseError):
        parse_pdf(f)
    assert parse_pdf(f, lecture=3).sections


def test_empty_pdf_without_text_layer(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    f = tmp_path / "L01.pdf"
    doc.save(f)
    with pytest.raises(ParseError):
        parse_pdf(f)