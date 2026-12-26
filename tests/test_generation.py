from app.generation import PROMPT_VERSION, Chunk, check_key_points, format_chunks, generate_question
from app.llm import LLMParseError, ParsedResult, Usage
from app.prompt_loader import load_prompt
from app.schemas import KeyPoint, Question

CHUNKS = [
    Chunk("L03-2-1", "Схемата е единственият източник на истина.\nПолето за разсъждение стои преди отговора."),
    Chunk("L03-2-2", "Retry с експоненциален backoff и jitter."),
]
V1 = ("Схемата е единственият източник на истина", "L03-2-1")
V2 = ("Retry с експоненциален backoff", "L03-2-2")
V3 = ("Полето за разсъждение стои преди отговора", "L03-2-1")
BAD = ("напълно измислен цитат тук", "L03-2-1")


def q(*points):
    return Question(
        reasoning="r", concept="c", question="въпрос?",
        key_points=[KeyPoint(quote=a, chunk_id=b) for a, b in points],
    )


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def parse(self, schema, *, system, user, model, **kwargs):
        self.calls.append(user)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return ParsedResult(r, Usage(1, 1), model)


def test_prompts_load_and_chunks_are_tagged():
    assert "<chunk" in load_prompt(f"question_system_{PROMPT_VERSION}")
    assert '<chunk id="L03-2-1">' in format_chunks(CHUNKS)


def test_check_distinguishes_exact_from_normalized():
    chunk = Chunk("L1-1-1", "Той каза \u201cздравей на всички тук\u201d днес.")
    check = check_key_points(q(('"здравей на всички тук"', "L1-1-1")), [chunk])[0]
    assert check.exact is False
    assert check.normalized is True


def test_unknown_chunk_is_detected():
    check = check_key_points(q(("някакъв цитат от материала", "L99-1-1")), CHUNKS)[0]
    assert not check.normalized
    assert check.reason == "unknown_chunk"


def test_quote_in_wrong_chunk_is_rejected():
    check = check_key_points(q(("Retry с експоненциален backoff", "L03-2-1")), CHUNKS)[0]
    assert check.reason == "quote_not_found"


def test_clean_on_first_try():
    llm = FakeLLM([q(V1, V2)])
    res = generate_question(llm, "Structured Outputs", CHUNKS, "m")
    assert res.clean and res.attempts == 1 and len(llm.calls) == 1


def test_repaired_on_second_try_and_feedback_is_sent():
    llm = FakeLLM([q(V1, BAD), q(V1, V2)])
    res = generate_question(llm, "c", CHUNKS, "m")
    assert res.clean and res.attempts == 2
    assert "напълно измислен цитат тук" in llm.calls[1]
    assert len(res.question.key_points) == 2


def test_exhausted_keeps_valid_points_when_enough():
    llm = FakeLLM([q(V1, V2, V3, BAD)] * 3)
    res = generate_question(llm, "c", CHUNKS, "m")
    assert not res.clean and res.attempts == 3
    assert len(res.question.key_points) == 3


def test_exhausted_with_too_few_valid_points_fails():
    llm = FakeLLM([q(V1, V2, BAD)] * 3)  # 2 валидни < праг 3
    res = generate_question(llm, "c", CHUNKS, "m")
    assert res.question is None and res.error


def test_schema_error_is_retried_with_error_text():
    llm = FakeLLM([LLMParseError("липсва поле"), q(V1, V2)])
    res = generate_question(llm, "c", CHUNKS, "m")
    assert res.clean and res.attempts == 2
    assert "липсва поле" in llm.calls[1]
    assert len(res.usages) == 1


def test_tokens_of_failed_attempts_are_recorded():
    llm = FakeLLM([LLMParseError("липсва поле", usage=Usage(9, 4)), q(V1, V2)])
    res = generate_question(llm, "c", CHUNKS, "m")
    assert res.usages == [Usage(9, 4), Usage(1, 1)]
