import pytest

from app.ingest.chunking import load_section_file, split_into_chunks


def test_ids_and_paragraph_grouping():
    text = "Първи абзац.\n\nВтори абзац.\n\nТрети абзац."
    chunks = split_into_chunks(text, 3, 2, max_chars=30)
    assert [c.chunk_id for c in chunks] == ["L03-2-1", "L03-2-2"]
    assert chunks[0].text == "Първи абзац.\n\nВтори абзац."
    assert chunks[1].text == "Трети абзац."


def test_long_paragraph_is_split_by_sentences():
    para = " ".join(f"Изречение номер {i}." for i in range(1, 21))
    chunks = split_into_chunks(para, 1, 1, max_chars=100)
    assert len(chunks) > 1
    assert all(len(c.text) <= 100 for c in chunks)
    assert "Изречение номер 20." in chunks[-1].text


def test_empty_text_gives_no_chunks():
    assert split_into_chunks("  \n\n ", 1, 1) == []


def test_load_section_file(tmp_path):
    f = tmp_path / "L03-2.txt"
    f.write_text("Понятие: Structured Outputs\n\nТекст на раздела.", encoding="utf-8")
    sec = load_section_file(f)
    assert (sec.lecture, sec.section, sec.concept) == (3, 2, "Structured Outputs")
    assert sec.text == "Текст на раздела."


def test_bad_file_name_raises(tmp_path):
    f = tmp_path / "bad.txt"
    f.write_text("Понятие: X\n\nтекст", encoding="utf-8")
    with pytest.raises(ValueError):
        load_section_file(f)