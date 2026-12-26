"""Извличане на понятия по раздел (седмица 2; docs/decisions.md §7-8).

Моделът предлага понятия с chunk_ids, кодът проверява, че всеки chunk_id е от
раздела (self-healing retry до 2 пъти). След неуспешните опити:
  - невалидните chunk_id отпадат;
  - понятие без валиден chunk_id отпада;
  - раздел без нищо използваемо е "failed" и може да се повтори.

Грешките на API (429, 5xx, timeout) НЕ се прихващат тук: те имат отделен бюджет
в tenacity обвивката и не изразходват self-healing опитите.

Пускане за проба върху един PDF (нужен е ключ в .env):
    python -m app.concepts pdfs/ФАЙЛ.pdf --section 2
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field

from app.generation import Chunk, format_chunks
from app.ingest.normalize import normalize
from app.llm import LLMParseError, LLMProvider, LLMRefusal, LLMTruncated, Usage
from app.prompt_loader import load_prompt
from app.schemas import ConceptList

CONCEPT_PROMPT_VERSION = "v1"
SECTION_TIMEOUT = 60.0   # §7: 60 s на раздел
MAX_TOKENS = 2000


@dataclass(frozen=True)
class ExtractedConcept:
    name: str
    chunk_ids: tuple[str, ...]


@dataclass
class ConceptExtraction:
    status: str
    concepts: list[ExtractedConcept]
    attempts: int
    clean: bool
    dropped: list[str] = field(default_factory=list)
    usages: list[Usage] = field(default_factory=list)
    error: str | None = None


def validate_concepts(
    result: ConceptList, valid_ids: set[str],
) -> tuple[list[ExtractedConcept], list[str]]:
    """Връща използваемите понятия (с махнати невалидни chunk_id) и списък с проблеми.

    Понятия със същото нормализирано име се обединяват (chunk-овете се сливат).
    """
    merged: dict[str, tuple[str, list[str]]] = {}
    problems: list[str] = []
    if not result.concepts:
        problems.append("Няма нито едно понятие.")
    for c in result.concepts:
        good: list[str] = []
        for cid in c.chunk_ids:
            if cid in valid_ids:
                if cid not in good:
                    good.append(cid)
            else:
                problems.append(f'Понятие "{c.name}": chunk_id "{cid}" не е от този раздел.')
        if not good:
            problems.append(f'Понятие "{c.name}" няма нито един валиден chunk_id.')
            continue
        key = normalize(c.name)
        if key in merged:
            ids = merged[key][1]
            ids.extend(i for i in good if i not in ids)
        else:
            merged[key] = (c.name, good)
    concepts = [ExtractedConcept(name, tuple(ids)) for name, ids in merged.values()]
    return concepts, problems


def _repair_user(base_user: str, previous: ConceptList, problems: list[str], valid_ids: set[str]) -> str:
    lines = "\n".join(f"- {p}" for p in problems)
    ids = ", ".join(sorted(valid_ids))
    return (
        f"{base_user}\n\nПредишният ти опит:\n{previous.model_dump_json(indent=2)}\n\n"
        f"Проблеми:\n{lines}\n\n"
        f"Поправи ги. Позволените chunk_id са само: {ids}. "
        "Върни пълния нов отговор."
    )


def extract_concepts(
    llm: LLMProvider,
    title: str,
    chunks: list[Chunk],
    model: str,
    *,
    max_retries: int = 2,
) -> ConceptExtraction:
    if not chunks:
        return ConceptExtraction("failed", [], 0, False, error="Разделът няма chunk-ове.")

    valid_ids = {c.chunk_id for c in chunks}
    system = load_prompt(f"concepts_system_{CONCEPT_PROMPT_VERSION}")
    base_user = load_prompt(f"concepts_user_{CONCEPT_PROMPT_VERSION}").format(
        title=title, chunks=format_chunks(chunks)
    )
    user = base_user
    usages: list[Usage] = []
    last_parsed: ConceptList | None = None
    last_concepts: list[ExtractedConcept] = []
    last_problems: list[str] = []
    error: str | None = None
    attempts = 0

    for attempts in range(1, max_retries + 2):
        try:
            r = llm.parse(ConceptList, system=system, user=user, model=model,
                          max_tokens=MAX_TOKENS, timeout=SECTION_TIMEOUT)
        except LLMRefusal as e:
            if e.usage is not None:
                usages.append(e.usage)
            return ConceptExtraction("failed", [], attempts, False, usages=usages,
                                     error="Моделът отказа да отговори.")
        except (LLMParseError, LLMTruncated) as e:
            error = str(e)
            if e.usage is not None:
                usages.append(e.usage)
            user = (
                f"{base_user}\n\nПредишният опит не беше използваем:\n{error}\n"
                "Върни пълен и валиден отговор с по-малко понятия."
            )
            continue

        usages.append(r.usage)
        last_parsed = r.parsed
        last_concepts, last_problems = validate_concepts(last_parsed, valid_ids)
        if not last_problems:
            return ConceptExtraction("done", last_concepts, attempts, True, usages=usages)
        user = _repair_user(base_user, last_parsed, last_problems, valid_ids)

    if last_concepts:
        return ConceptExtraction("done", last_concepts, attempts, False,
                                 dropped=last_problems, usages=usages)
    return ConceptExtraction(
        "failed", [], attempts, False, dropped=last_problems, usages=usages,
        error=error or "Няма нито едно използваемо понятие.",
    )



def main() -> None:
    from app.config import get_settings
    from app.ingest.pdf_parser import ParseError, parse_pdf
    from app.llm import get_llm

    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--lecture", type=int)
    ap.add_argument("--section", type=int, help="само този раздел (по подразбиране всички)")
    ap.add_argument("--model", choices=["cheap", "strong"], default="cheap")
    ap.add_argument("--max-chars", type=int, default=800)
    args = ap.parse_args()

    settings = get_settings()
    model = settings.model_cheap if args.model == "cheap" else settings.model_strong
    if not model:
        sys.exit("Няма зададен модел в .env (MODEL_CHEAP / MODEL_STRONG).")
    try:
        parsed = parse_pdf(args.pdf, args.lecture, max_chars=args.max_chars)
    except ParseError as e:
        sys.exit(f"ГРЕШКА: {e}")

    llm = get_llm(settings)
    sections = [s for s in parsed.sections if args.section in (None, s.section)]
    tok_in = tok_out = 0
    for s in sections:
        res = extract_concepts(llm, s.title, s.chunks, model)
        for u in res.usages:
            tok_in += u.input_tokens
            tok_out += u.output_tokens
        print(f"\nРаздел {s.section}: {s.title}  [{res.status}, опити={res.attempts}"
              f"{'' if res.clean else ', НЕ е чисто'}]")
        for c in res.concepts:
            print(f"  - {c.name}  ->  {', '.join(c.chunk_ids)}")
        for d in res.dropped:
            print(f"  ! изхвърлено: {d}")
        if res.error:
            print(f"  ГРЕШКА: {res.error}")
    print(f"\nТокени: вход {tok_in}, изход {tok_out}")


if __name__ == "__main__":
    main()
