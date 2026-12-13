from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.config import get_settings
from app.generation import generate_question
from app.ingest.chunking import load_section_file, split_into_chunks
from app.llm import LLMError, get_llm


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.0f}%" if b else "-"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", choices=["cheap", "strong"], default="cheap")
    ap.add_argument("--max-chars", type=int, default=800)
    ap.add_argument("--dir", default="poc_data")
    args = ap.parse_args()

    settings = get_settings()
    model = settings.model_cheap if args.model == "cheap" else settings.model_strong
    if not model:
        sys.exit("Няма зададен модел в .env (MODEL_CHEAP / MODEL_STRONG).")
    files = sorted(Path(args.dir).glob("L*-*.txt"))
    if not files:
        sys.exit(f"Няма файлове L<лекция>-<раздел>.txt в папка {args.dir!r}.")

    llm = get_llm(settings)
    print(f"Модел: {model} | max-chars: {args.max_chars} | раздели: {len(files)}\n")

    n_clean = n_with_question = n_failed_calls = 0
    total_q = exact_q = norm_q = 0
    attempts_sum = tok_in = tok_out = tok_cached = 0
    failures: list[str] = []

    for path in files:
        sec = load_section_file(path)
        chunks = split_into_chunks(sec.text, sec.lecture, sec.section, args.max_chars)
        try:
            res = generate_question(llm, sec.concept, chunks, model)
        except LLMError as e:
            n_failed_calls += 1
            print(f"{path.stem:8} ГРЕШКА {type(e).__name__}: {e}")
            continue

        first = res.checks[0] if res.checks else []
        e_ok = sum(c.exact for c in first)
        n_ok = sum(c.normalized for c in first)
        total_q += len(first)
        exact_q += e_ok
        norm_q += n_ok
        attempts_sum += res.attempts
        for u in res.usages:
            tok_in += u.input_tokens
            tok_out += u.output_tokens
            tok_cached += u.cached_tokens

        status = "ОК" if res.clean else ("ЧАСТИЧНО" if res.question else "ПРОВАЛ")
        n_clean += res.clean
        n_with_question += res.question is not None
        print(f"{path.stem:8} chunk-ове={len(chunks):2}  опити={res.attempts}  {status:9} "
              f"1-ви опит: дословно {e_ok}/{len(first)}, с нормализация {n_ok}/{len(first)}")
        for c in first:
            if not c.normalized:
                failures.append(f"{path.stem} [{c.reason}] {c.key_point.chunk_id}: "
                                f"{c.key_point.quote[:80]!r}")

    done = len(files) - n_failed_calls
    print("\n=== РЕЗУЛТАТ ===")
    print(f"Раздели без ръчна намеса (ОК): {n_clean}/{len(files)}   (цел: поне 8 от 10)")
    print(f"Раздели с годен въпрос (ОК + ЧАСТИЧНО): {n_with_question}/{len(files)}")
    print(f"Цитати от първия опит, дословно:       {exact_q}/{total_q} ({pct(exact_q, total_q)})")
    print(f"Цитати от първия опит, с нормализация: {norm_q}/{total_q} ({pct(norm_q, total_q)})")
    print(f"Средно опити на раздел: {attempts_sum / done:.2f}" if done else "Няма успешни раздели.")
    print(f"Токени: вход {tok_in}, изход {tok_out}, кеширани {tok_cached}")
    if failures:
        print("\nОтхвърлени цитати от първия опит:")
        for f in failures:
            print("  -", f)


if __name__ == "__main__":
    main()