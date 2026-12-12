---
name: grill-me
description: Interview the user relentlessly about a plan, design or feature for this project, one question at a time, until every open decision is resolved. Use when the user says "grill me", asks to stress-test or poke holes in a plan, or wants to settle the design before writing code.
---

# Grill me

Interview the user about the plan in front of you until you both share one understanding of it. Treat the design as a tree of decisions. Walk down each branch and settle dependencies before the decisions that rest on them. For example, settle how chunks and `chunk_id`s are formed before how quotes are validated against them.

## How to run the interview

- **Ask one question at a time.** Wait for the answer before asking the next one. Never send a list of questions.
- **Give your recommendation with every question**, plus a one-line reason and the main alternative. The user should be able to answer with "yes", "no" or a short correction.
- **Don't ask what you can look up.** If the code, [README.md](../../../README.md) or [CLAUDE.md](../../CLAUDE.md) answers a question, read them and state the answer as a fact for the user to confirm.
- **Push back** on vague answers ("we'll see", "something standard"). Ask for the concrete choice, number or threshold. Follow up when an answer conflicts with an earlier one or with an invariant in CLAUDE.md.
- **Probe failure modes**: what happens on bad input, an empty result, a model refusal, a timeout, or a hostile document?
- The README is in Bulgarian. Reply in the language the user writes in, and keep the code terms (`chunk_id`, `covered`, `wrong`) in English.
- Keep a running list of decisions and open questions. Every ~5 questions, show a short recap.

## Open decisions in this project

If the user doesn't name a topic, start here. Skip anything they have already settled.

1. **Chunking**: how do slides (many short pages) differ from notes? What exactly is a "section" when a PDF has no headings? Is a `chunk_id` stable when the same file is uploaded again?
2. **Quote matching**: exact substring or normalized? PDF extraction breaks lines, hyphenates words and mangles ligatures, and Cyrillic adds its own problems. Decide the normalization rules (whitespace, case, hyphens, quote characters), and decide how short a quote may be before it proves nothing.
3. **Grading categories**: settled in `docs/decisions.md` §1–2 (`covered` / `imprecise` / `missed` / `wrong`). Reopen only if the user asks.
4. **Out of material**: how is it detected? Does a wrong claim that contradicts the material count against the student, or is it ignored?
5. **Retries**: after 2 failed self-healing retries, what does the user see? Is the question skipped, partially graded or shown as an error?
6. **Guiding questions**: how many rounds per missed point? Does a point recovered after a hint count fully toward the grade and toward mastery?
7. **Leitner**: how many boxes? What grade or `success` value promotes or demotes a concept? A question can touch several concepts, so how is the result split between them?
8. **Injection defences**: will the embedding-similarity check, the second-pass check, or both be built? What is the threshold, and how will it be tuned?
9. **Stack**: model and provider, embedding model, vector DB, web framework for SSE, relational DB, and whether there are multiple users.
10. **Cost**: where do the per-token prices come from? What counts as a "typical session" for the reported number?
11. **Evaluation**: how will you know the grader is right? Decide on a small hand-graded set of answers and the agreement level you'd accept.
12. **Demo**: what exact script, materials and injection documents will the demo use, and what counts as passing?

## Ending

Stop when the user says to, or when no branch has an open question left. Then:

1. Give a final summary: each decision in one line, and anything still open with the reason it's open.
2. Offer to write the decisions to `docs/decisions.md`, and to update [CLAUDE.md](../../CLAUDE.md) where a decision changes the plan or the invariants. Write files only if the user agrees.
