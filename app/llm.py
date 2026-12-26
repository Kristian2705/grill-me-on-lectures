"""Provider-agnostic AI слой: generate() и parse(schema) с адаптери.

Всяко извикване връща и usage (токени), за да се логва цената. Грешките
LLMParseError, LLMTruncated и LLMRefusal също носят usage на неуспешния опит,
защото токените на неуспешните опити се отчитат в цената (decisions.md §7, §10).
Вградените retry-и на SDK-тата са изключени (max_retries=0): повтарянето при
429/5xx/timeout е само в tenacity обвивката (до 3 опита).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)



@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cached_tokens: int = 0


@dataclass(frozen=True)
class LLMResult:
    text: str
    usage: Usage
    model: str


@dataclass(frozen=True)
class ParsedResult(Generic[T]):
    parsed: T
    usage: Usage
    model: str



class LLMError(Exception):
    """Базова грешка на AI слоя. usage е на неуспешния опит (ако е известно)."""

    def __init__(self, message: str = "", usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage


class LLMRefusal(LLMError):
    """Моделът е отказал да отговори."""


class LLMTruncated(LLMError):
    """Изходът е отрязан (stop_reason = max_tokens)."""


class LLMParseError(LLMError):
    """Изходът не е валиден спрямо схемата. Текстът е за self-healing retry."""


class LLMProvider(Protocol):
    def generate(self, *, system: str, user: str, model: str, max_tokens: int = 1024,
                 temperature: float | None = None, timeout: float = 30.0) -> LLMResult: ...

    def parse(self, schema: type[T], *, system: str, user: str, model: str,
              max_tokens: int = 1024, temperature: float | None = None,
              timeout: float = 30.0) -> ParsedResult[T]: ...



_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_json_text(text: str, schema: type[T]) -> T:
    """Прави JSON от текста на модела и го валидира спрямо схемата."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise LLMParseError("В отговора няма JSON обект.")
    try:
        return schema.model_validate_json(cleaned[start:end + 1])
    except ValidationError as e:
        raise LLMParseError(str(e)) from e


def _json_instruction(schema: type[BaseModel]) -> str:
    return (
        "\n\nОтговори САМО с един валиден JSON обект по тази JSON схема. "
        "Без обяснения, без markdown и без ```.\n"
        + json.dumps(schema.model_json_schema(), ensure_ascii=False)
    )



class AnthropicAdapter:
    def __init__(self, api_key: str, client=None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key, max_retries=0)
        self._client = client

    def generate(self, *, system, user, model, max_tokens=1024,
                 temperature=None, timeout=30.0) -> LLMResult:
        kwargs = dict(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            timeout=timeout,
        )
        if temperature is not None:  # някои модели не я приемат: по подразбиране не се подава
            kwargs["temperature"] = temperature
        resp = self._client.messages.create(**kwargs)

        u = resp.usage
        usage = Usage(
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cached_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        )
        if resp.stop_reason == "refusal":
            raise LLMRefusal("Моделът отказа да отговори.", usage=usage)
        if resp.stop_reason == "max_tokens":
            raise LLMTruncated("Изходът е отрязан.", usage=usage)

        text = "".join(b.text for b in resp.content if b.type == "text")
        return LLMResult(text=text, usage=usage, model=model)

    def parse(self, schema, *, system, user, model, max_tokens=1024,
              temperature=None, timeout=30.0) -> ParsedResult:
        result = self.generate(
            system=system + _json_instruction(schema), user=user, model=model,
            max_tokens=max_tokens, temperature=temperature, timeout=timeout,
        )
        try:
            parsed = parse_json_text(result.text, schema)
        except LLMParseError as e:
            raise LLMParseError(str(e), usage=result.usage) from e
        return ParsedResult(parsed, result.usage, model)



class OpenAIAdapter:
    def __init__(self, api_key: str, client=None):
        if client is None:
            import openai
            client = openai.OpenAI(api_key=api_key, max_retries=0)
        self._client = client

    @staticmethod
    def _messages(system: str, user: str) -> list[dict]:
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    @staticmethod
    def _usage(resp) -> Usage:
        u = resp.usage
        details = getattr(u, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", 0) or 0
        return Usage(u.prompt_tokens, u.completion_tokens, cached)

    def generate(self, *, system, user, model, max_tokens=1024,
                 temperature=None, timeout=30.0) -> LLMResult:
        kwargs = dict(model=model, messages=self._messages(system, user),
                      max_completion_tokens=max_tokens, timeout=timeout)
        if temperature is not None:
            kwargs["temperature"] = temperature
        resp = self._client.chat.completions.create(**kwargs)
        usage = self._usage(resp)
        choice = resp.choices[0]
        if choice.finish_reason == "length":
            raise LLMTruncated("Изходът е отрязан.", usage=usage)
        if choice.finish_reason == "content_filter" or getattr(choice.message, "refusal", None):
            raise LLMRefusal("Моделът отказа да отговори.", usage=usage)
        return LLMResult(text=choice.message.content or "", usage=usage, model=model)

    def parse(self, schema, *, system, user, model, max_tokens=1024,
              temperature=None, timeout=30.0) -> ParsedResult:
        kwargs = dict(model=model, messages=self._messages(system, user),
                      response_format=schema, max_completion_tokens=max_tokens, timeout=timeout)
        if temperature is not None:
            kwargs["temperature"] = temperature
        resp = self._client.chat.completions.parse(**kwargs)
        usage = self._usage(resp)
        choice = resp.choices[0]
        if choice.finish_reason == "length":
            raise LLMTruncated("Изходът е отрязан.", usage=usage)
        if getattr(choice.message, "refusal", None):
            raise LLMRefusal("Моделът отказа да отговори.", usage=usage)
        if choice.message.parsed is None:
            raise LLMParseError("Моделът не върна структуриран отговор.", usage=usage)
        return ParsedResult(choice.message.parsed, usage, model)



def get_llm(settings: Settings | None = None) -> LLMProvider:
    s = settings or get_settings()
    if s.provider == "anthropic":
        return AnthropicAdapter(s.anthropic_api_key)
    if s.provider == "openai":
        return OpenAIAdapter(s.openai_api_key)
    raise ValueError(f"Непознат доставчик: {s.provider!r} (очаквам anthropic или openai)")
