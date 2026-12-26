import json
from types import SimpleNamespace as NS

import pytest

from app.llm import AnthropicAdapter, LLMParseError, LLMRefusal, LLMTruncated
from app.schemas import Question


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def make_client(blocks, stop_reason="end_turn"):
    resp = NS(
        content=blocks,
        stop_reason=stop_reason,
        usage=NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=3),
    )
    return NS(messages=FakeMessages(resp))


def adapter(blocks, stop_reason="end_turn"):
    return AnthropicAdapter("key", client=make_client(blocks, stop_reason))


def call(a, **kw):
    return a.generate(system="s", user="u", model="m", **kw)


def test_text_block_found_by_type_not_position():
    a = adapter([NS(type="thinking", thinking="..."), NS(type="text", text="здравей")])
    assert call(a).text == "здравей"


def test_usage_is_returned():
    u = call(adapter([NS(type="text", text="x")])).usage
    assert (u.input_tokens, u.output_tokens, u.cached_tokens) == (10, 5, 3)


def test_refusal_raises_and_keeps_usage():
    with pytest.raises(LLMRefusal) as e:
        call(adapter([], stop_reason="refusal"))
    assert e.value.usage.output_tokens == 5


def test_truncation_raises_and_keeps_usage():
    with pytest.raises(LLMTruncated) as e:
        call(adapter([NS(type="text", text="отре")], stop_reason="max_tokens"))
    assert e.value.usage.input_tokens == 10


def test_temperature_omitted_by_default_and_passed_when_given():
    client = make_client([NS(type="text", text="x")])
    a = AnthropicAdapter("key", client=client)
    call(a)
    call(a, temperature=0.2)
    assert "temperature" not in client.messages.calls[0]
    assert client.messages.calls[1]["temperature"] == 0.2


def test_timeout_is_passed_to_the_client():
    client = make_client([NS(type="text", text="x")])
    call(AnthropicAdapter("key", client=client), timeout=60.0)
    assert client.messages.calls[0]["timeout"] == 60.0


VALID = {
    "reasoning": "r", "concept": "c", "question": "q",
    "key_points": [{"quote": "това е примерен дословен цитат", "chunk_id": "L03-2-1"}],
}


def test_parse_valid_json_in_code_fence():
    text = "```json\n" + json.dumps(VALID, ensure_ascii=False) + "\n```"
    r = adapter([NS(type="text", text=text)]).parse(Question, system="s", user="u", model="m")
    assert r.parsed.key_points[0].chunk_id == "L03-2-1"


def test_parse_invalid_raises_with_validation_text_and_usage():
    bad = json.dumps({"reasoning": "r", "concept": "c"})
    with pytest.raises(LLMParseError) as e:
        adapter([NS(type="text", text=bad)]).parse(Question, system="s", user="u", model="m")
    assert "question" in str(e.value)
    assert e.value.usage.output_tokens == 5


def test_parse_quote_that_is_too_short_is_a_parse_error():
    short = {**VALID, "key_points": [{"quote": "кратко", "chunk_id": "L03-2-1"}]}
    with pytest.raises(LLMParseError):
        adapter([NS(type="text", text=json.dumps(short))]).parse(Question, system="s", user="u", model="m")


def test_parse_without_json_raises():
    with pytest.raises(LLMParseError):
        adapter([NS(type="text", text="няма json")]).parse(Question, system="s", user="u", model="m")
