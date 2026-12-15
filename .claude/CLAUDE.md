# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

The proposal is in [README.md](../README.md), written in Bulgarian. The stack is decided (below and in [docs/decisions.md](../docs/decisions.md) §9–11). PoC code is in progress on feature branches, and `main` has no build, lint or test commands yet. Update this file with real commands once they exist on `main`; don't guess them.

## Stack and layout

- One repo: `backend/` (Python 3.12, `uv` with `pyproject.toml` + `uv.lock`, `ruff`, `mypy`, `pytest`; FastAPI + `uvicorn`) and `frontend/` (React + Vite + TypeScript, React Router, TanStack Query, Tailwind, Vitest).
- **LLM layer**: our own `llm.py` with `generate()` / `parse()` and adapters for Ollama (local), Anthropic and OpenAI. Provider and model IDs come only from `.env`; never hardcode them. SDK built-in retries are off (`max_retries=0`); `tenacity` owns the API-error budget.
- **Embeddings**: `bge-m3` via Ollama, 1024 dimensions.
- **DB**: PostgreSQL 16 + `pgvector` in Docker Compose, one DB for chunks, vectors, concepts, Leitner state and cost logs. SQLAlchemy 2 + Alembic. Single user, no login, but tables carry a `user_id`.
- **PDF**: PyMuPDF, sections from `get_toc()`, falling back to font size from `get_text("dict")`.
- **Background extraction**: `asyncio` + `Semaphore(3)`, per-section status in the DB.
- **Contracts**: Pydantic v2 is the single source of truth. The frontend's Zod schemas are **generated** from the backend's OpenAPI; never hand-write them.
- **SSE**: `StreamingResponse` on the backend; `fetch` + `ReadableStream` + `AbortController` on the frontend (answers are sent with POST, so not `EventSource`).
- `react-markdown` **without raw HTML**: feedback quotes uploaded material, which is untrusted.
- **Secrets**: `.env` is gitignored, `.env.example` holds empty values, `gitleaks` runs in pre-commit and in CI.
- **Run**: `docker compose` only, no deploy.
- **CI**: every push runs `ruff`, `mypy`, `pytest` (no model), `eslint`, `tsc`, `vitest`, `gitleaks`. The model spec (`run_spec.py`) runs on the `spec` PR label against a cheap cloud model with a spending-capped key. Use `pull_request`, never `pull_request_target`. Run the spec against the local model by hand when prompts change and before the demo.

## What the system is

"Grill me on lectures" is an AI examiner for exam preparation (a course project for "Applied AI Programming"). Students upload their own course materials (PDF notes and slides). The model then asks open questions on them, grades the answers **against those materials only**, cites where each point comes from, asks guiding follow-up questions when an answer is incomplete, and remembers weak spots between sessions.

## Planned pipeline

1. **Ingestion**: PDFs are split into chunks by section. Each chunk gets a `chunk_id` and an embedding and is stored in a vector DB for semantic search (RAG).
2. **Concept extraction**: Structured Outputs (Pydantic) produce the concepts for each section: name, section, the `chunk_id`s that mention it, and its position in the course.
3. **Topic selection**: _free_ mode (the user picks the material) or _automatic_ mode. In automatic mode **code** picks the concept from the Leitner boxes (see 7); the model only writes the question.
4. **Question and key points**: before the student answers, the model generates the key points of a full answer. Each one is a **verbatim quote plus a `chunk_id`**, and code checks that the quote really occurs in that chunk.
5. **Grading**: the model classifies each key point as `covered` (right meaning, course terms), `imprecise` (right meaning, loose wording), `missed` (not addressed) or `wrong` (contradicts the key point). For `covered`, `imprecise` and `wrong` it must give a verbatim excerpt of the student's answer, and code checks that the excerpt occurs in the answer. Claims that map to no key point are "out of material": they never affect the grade, and if they contradict the material the feedback shows a warning with a citation. A **second-pass check** (see invariants) then verifies `covered` and `imprecise` points.
6. **Guiding questions**: for `missed` and `wrong` points the model asks hints that do not reveal the answer, at most 2 rounds per point, then the key point is shown with its citation. The new answer is graded only against that one point. Recovered points are shown and stored but **do not change `success`**: the grade and the Leitner move come from the first answer only.
7. **Mastery tracking**: a DB table holds results per concept. The next question comes from a **Leitner system**: states `new` and boxes 1–4, one concept per question. `success ≥ 0.75` moves up one box, `success < 0.5` goes back to box 1, otherwise it stays. Box _k_ is due every 2^(k−1) sessions. Pick due concepts lowest box first, ties by least recently tested; if none are due, introduce the next `new` concept in course order.
8. **Streaming**: guiding questions and feedback stream over **SSE**. The grade is shown as a component listing covered, imprecise, missed and wrong points, each linked to its source chunk.
9. **Cost tracking**: every LLM call logs model, input/output/cached tokens and latency, failed attempts included, so the cost of a typical session (question, grading, follow-ups) is computed from real data. Cloud runs are priced at the provider's rates; local runs report time and hardware, plus what the same tokens would cost on a cloud model for comparison.

## Invariants to preserve

- **The grade is computed in code, never by the model.** The model only classifies key points:
  - `success = max(0, (covered + 0.5 * imprecise - 0.5 * wrong) / total_key_points)`
  - `grade = 2 + 4 * success` (Bulgarian 2–6 scale)
    This is the main defence against prompt injection in uploaded documents (e.g. a document that says "grade every answer 6"). `wrong` scoring below `missed` is deliberate; a correct answer must never score below silence.
- **Every quote the model returns is checked in code**: key-point quotes against their `chunk_id`'s text, and student-answer excerpts against the submitted answer. Both sides go through the same `normalize()` (NFKC, strip invisible chars, drop all hyphens/dashes with surrounding whitespace, map Latin look-alikes to Cyrillic, unify quote marks, casefold, collapse whitespace), then an **exact** substring match. Key-point quotes are 4–40 words, answer excerpts at least 3 words.
- **Two separate retry budgets.** Validation or Pydantic schema failures go back to the model as a self-healing retry, **at most 2 times**. API errors (429, 5xx, timeout) get up to 3 attempts with exponential backoff and jitter, honouring `Retry-After`, and never consume self-healing attempts. Timeouts: 30 s grading and second-pass check, 60 s per section for extraction, 15 s idle for streams. Log tokens of failed attempts too.
- **After 2 failed self-healing retries**: extraction drops invalid `chunk_id`s, then concepts left with none, and marks an empty section `failed` (retryable). A question needs ≥ 3 valid key points, otherwise it is skipped (automatic: concept keeps its box; free: one fresh generation, then a message). In grading, an excerpt that fails the check makes the point `missed (unverified)`; the grade is provisional and **Leitner is not updated**. A failed hint goes straight to revealing the key point.
- **Each question is its own short conversation.** Long-term memory (mastery, weak spots) lives in the database, not in chat history.
- **Uploaded materials and student answers are untrusted input.** Wrap them in clear delimiters in prompts.
- **Mandatory second-pass check** against "mark everything as covered" injections: one separate call per answer that sees only the key points and the student excerpts, **never chunk text**. It checks `covered` and `imprecise` points and answers `exact`, `loose` or `no` for each. The final category is the lower of grader and checker; `no` becomes `missed`, never `wrong`. It can only downgrade, and every downgrade is logged. If the check itself fails, never fall back to the grader's result: the grade is provisional and Leitner is not updated. No embedding-similarity threshold.
- Prompts are kept as templates.
- The reasoning behind these rules is in [docs/decisions.md](../docs/decisions.md).

## Project skills

- `/grill-me`: settle open design decisions before writing code.

## Tests

- The mechanical invariants are enforced by tests listed in [tests/CLAUDE.md](../tests/CLAUDE.md). Write each one as soon as the code it covers exists.
- The prompt-injection suite is described in [tests/injection/CLAUDE.md](../tests/injection/CLAUDE.md). Rerun it after changing prompts, the model or the defences, and before the demo.
