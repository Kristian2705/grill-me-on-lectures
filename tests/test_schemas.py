import pytest

from app.schemas import KeyPoint, Question


def test_question_parses_from_dict():
    q = Question.model_validate({
        "reasoning": "Ключовите моменти са в първите два chunk-а.",
        "concept": "Structured Outputs",
        "question": "Защо се използва схема при изхода на модела?",
        "key_points": [
            {"quote": "схемата е единственият източник на истина", "chunk_id": "L03-2-1"},
            {"quote": "полето за разсъждение стои преди отговора", "chunk_id": "L03-4-2"},
        ],
    })
    assert len(q.key_points) == 2
    assert q.key_points[0].chunk_id == "L03-2-1"


def test_reasoning_comes_before_answer_fields():
    fields = list(Question.model_json_schema()["properties"])
    assert fields.index("reasoning") < fields.index("question")
    assert fields.index("reasoning") < fields.index("key_points")


@pytest.mark.parametrize("quote", ["само три думи", "една", "", "дума " * 41])
def test_quote_outside_4_to_40_words_is_rejected(quote):
    with pytest.raises(ValueError):
        KeyPoint(quote=quote, chunk_id="L03-2-1")


@pytest.mark.parametrize("quote", ["точно четири думи тук", "дума " * 40])
def test_quote_of_4_to_40_words_is_accepted(quote):
    assert KeyPoint(quote=quote, chunk_id="L03-2-1")
