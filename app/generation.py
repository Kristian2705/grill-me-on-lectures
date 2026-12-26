"""Генериране на въпрос с ключови моменти и проверка на цитатите (PoC от седмица 1).

Моделът предлага, кодът проверява: всеки цитат трябва да се среща в посочения
chunk (след нормализация). При проблем моделът получава конкретна обратна връзка
(self-healing retry).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.ingest.normalize import quote_in_text
from app.llm import LLMParseError, LLMProvider, Usage
from app.prompt_loader import load_prompt
from app.schemas import KeyPoint, Question

PROMPT_VERSION = "v2"


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str


@dataclass(frozen=True)
class QuoteCheck:
    key_point: KeyPoint
    exact: bool
    normalized: bool
    reason: str | None


@dataclass
class GenerationResult:
    question: Question | None
    attempts: int
    clean: bool
    checks: list[list[QuoteCheck]] = field(default_factory=list)
    usages: list[Usage] = field(default_factory=list)
    error: str | None = None


def format_chunks(chunks: list[Chunk]) -> str:
    return "\n".join(f'<chunk id="{c.chunk_id}">\n{c.text}\n</chunk>' for c in chunks)


def check_key_points(question: Question, chunks: list[Chunk]) -> list[QuoteCheck]:
    by_id = {c.chunk_id: c for c in chunks}
    checks = []
    for kp in question.key_points:
        chunk = by_id.get(kp.chunk_id)
        if chunk is None:
            checks.append(QuoteCheck(kp, False, False, "unknown_chunk"))
            continue
        exact = kp.quote in chunk.text
        ok = quote_in_text(kp.quote, chunk.text)
        checks.append(QuoteCheck(kp, exact, ok, None if ok else "quote_not_found"))
    return checks


def _problems(question: Question, checks: list[QuoteCheck]) -> list[str]:
    problems = []
    if not question.key_points:
        problems.append("Няма нито един ключов момент.")
    for c in checks:
        if c.normalized:
            continue
        if c.reason == "unknown_chunk":
            problems.append(f'chunk_id "{c.key_point.chunk_id}" не съществува в материала.')
        else:
            problems.append(
                f'Цитатът "{c.key_point.quote}" не се среща дословно в chunk {c.key_point.chunk_id}.'
            )
    return problems


def _repair_user(base_user: str, previous: Question, problems: list[str]) -> str:
    lines = "\n".join(f"- {p}" for p in problems)
    return (
        f"{base_user}\n\nПредишният ти опит:\n{previous.model_dump_json(indent=2)}\n\n"
        f"Проблеми:\n{lines}\n\n"
        "Поправи ги: всеки цитат трябва да е копиран дословно от посочения chunk. "
        "Върни пълния нов отговор."
    )


def generate_question(
    llm: LLMProvider,
    concept: str,
    chunks: list[Chunk],
    model: str,
    *,
    max_retries: int = 2,
    min_valid: int = 3,
) -> GenerationResult:
    system = load_prompt(f"question_system_{PROMPT_VERSION}")
    base_user = load_prompt(f"question_user_{PROMPT_VERSION}").format(
        concept=concept, chunks=format_chunks(chunks)
    )
    user = base_user
    checks_log: list[list[QuoteCheck]] = []
    usages: list[Usage] = []
    last: Question | None = None
    error: str | None = None
    attempts = 0

    for attempts in range(1, max_retries + 2):
        try:
            r = llm.parse(Question, system=system, user=user, model=model, max_tokens=1500)
        except LLMParseError as e:
            error = str(e)
            if e.usage is not None:
                usages.append(e.usage)
            user = (
                f"{base_user}\n\nПредишният опит не мина валидация на схемата:\n{error}\n"
                "Върни пълен и валиден отговор."
            )
            continue
        usages.append(r.usage)
        last = r.parsed
        checks = check_key_points(last, chunks)
        checks_log.append(checks)
        problems = _problems(last, checks)
        if not problems:
            return GenerationResult(last, attempts, True, checks_log, usages)
        user = _repair_user(base_user, last, problems)

    if last is not None:
        valid = [c.key_point for c in checks_log[-1] if c.normalized]
        if len(valid) >= min_valid:
            trimmed = last.model_copy(update={"key_points": valid})
            return GenerationResult(trimmed, attempts, False, checks_log, usages)
    return GenerationResult(
        None, attempts, False, checks_log, usages,
        error or "Няма достатъчно валидни ключови момента.",
    )
