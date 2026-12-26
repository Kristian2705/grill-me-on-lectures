import pytest

from app.concepts import ExtractedConcept, extract_concepts, validate_concepts
from app.generation import Chunk
from app.llm import LLMParseError, LLMRefusal, LLMTruncated, ParsedResult, Usage
from app.prompt_loader import load_prompt
from app.schemas import Concept, ConceptList

CHUNKS = [
    Chunk("L03-2-1", "Структурираните изходи ограничават модела със схема."),
    Chunk("L03-2-2", "Self-healing retry връща грешката на валидацията към модела."),
]


def cl(*concepts):
    return ConceptList(reasoning="r", concepts=[Concept(name=n, chunk_ids=ids) for n, ids in concepts])


A = ("Structured Outputs", ["L03-2-1"])
B = ("Self-healing retry", ["L03-2-2"])
BAD_ID = ("Измислено понятие", ["L99-9-9"])
MIXED = ("Смесено понятие", ["L03-2-1", "L99-9-9"])


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def parse(self, schema, *, system, user, model, **kwargs):
        self.calls.append({"user": user, **kwargs})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return ParsedResult(r, Usage(10, 5), model)


def test_prompts_load():
    assert "<chunk" in load_prompt("concepts_system_v1")
    assert "{title}" in load_prompt("concepts_user_v1")


def test_clean_on_first_try_and_uses_section_timeout():
    llm = FakeLLM([cl(A, B)])
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.status == "done" and res.clean and res.attempts == 1
    assert res.concepts == [
        ExtractedConcept("Structured Outputs", ("L03-2-1",)),
        ExtractedConcept("Self-healing retry", ("L03-2-2",)),
    ]
    assert llm.calls[0]["timeout"] == 60.0


def test_unknown_chunk_id_triggers_retry_with_feedback():
    llm = FakeLLM([cl(A, BAD_ID), cl(A, B)])
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.clean and res.attempts == 2 and len(res.concepts) == 2
    assert "L99-9-9" in llm.calls[1]["user"]
    assert "L03-2-1" in llm.calls[1]["user"]  # позволените id се изброяват


def test_exhausted_drops_invalid_ids_and_concepts_but_keeps_the_rest():
    llm = FakeLLM([cl(A, BAD_ID, MIXED)] * 3)
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.status == "done" and not res.clean and res.attempts == 3
    assert [c.name for c in res.concepts] == ["Structured Outputs", "Смесено понятие"]
    assert res.concepts[1].chunk_ids == ("L03-2-1",)
    assert any("L99-9-9" in d for d in res.dropped)


def test_nothing_usable_means_failed():
    llm = FakeLLM([cl(BAD_ID)] * 3)
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.status == "failed" and res.concepts == [] and res.error


def test_empty_concept_list_is_a_problem_and_fails_after_retries():
    llm = FakeLLM([cl()] * 3)
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.status == "failed" and res.attempts == 3


def test_schema_error_is_retried_and_failed_attempt_tokens_are_kept():
    llm = FakeLLM([LLMParseError("липсва поле", usage=Usage(7, 3)), cl(A)])
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.status == "done" and res.clean and res.attempts == 2
    assert "липсва поле" in llm.calls[1]["user"]
    assert res.usages == [Usage(7, 3), Usage(10, 5)]


def test_truncated_output_is_retried():
    llm = FakeLLM([LLMTruncated("отрязан", usage=Usage(5, 2000)), cl(A)])
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.status == "done" and res.attempts == 2


def test_refusal_fails_immediately_without_retry():
    llm = FakeLLM([LLMRefusal("отказ", usage=Usage(4, 0))])
    res = extract_concepts(llm, "Раздел", CHUNKS, "m")
    assert res.status == "failed" and res.attempts == 1 and len(llm.calls) == 1
    assert res.usages == [Usage(4, 0)]


def test_section_without_chunks_fails_without_calling_the_model():
    llm = FakeLLM([])
    res = extract_concepts(llm, "Празен", [], "m")
    assert res.status == "failed" and llm.calls == []


def test_duplicate_names_are_merged_across_case_and_hyphens():
    dup = cl(("Self-healing retry", ["L03-2-1"]), ("SELF-HEALING RETRY", ["L03-2-2", "L03-2-1"]))
    concepts, problems = validate_concepts(dup, {"L03-2-1", "L03-2-2"})
    assert problems == []
    assert len(concepts) == 1
    assert concepts[0].chunk_ids == ("L03-2-1", "L03-2-2")


def test_concept_name_is_stripped_and_validated():
    assert Concept(name="  RAG  ", chunk_ids=["x"]).name == "RAG"
    with pytest.raises(ValueError):
        Concept(name="   ", chunk_ids=["x"])
    with pytest.raises(ValueError):
        Concept(name="д" * 200, chunk_ids=["x"])


def test_reasoning_comes_first_in_concept_list_schema():
    fields = list(ConceptList.model_json_schema()["properties"])
    assert fields.index("reasoning") < fields.index("concepts")
