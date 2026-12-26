"""Договорите за данните между слоевете (Pydantic схеми).

Една схема, три употреби: ограничава модела, валидира изхода му
и дава типовете за останалия код.
"""
from pydantic import BaseModel, field_validator

from app.ingest.normalize import QUOTE_MAX_WORDS, QUOTE_MIN_WORDS, count_words


class KeyPoint(BaseModel):
    quote: str
    chunk_id: str

    @field_validator("quote")
    @classmethod
    def quote_length(cls, v: str) -> str:
        n = count_words(v)
        if not QUOTE_MIN_WORDS <= n <= QUOTE_MAX_WORDS:
            raise ValueError(
                f"Цитатът трябва да е между {QUOTE_MIN_WORDS} и {QUOTE_MAX_WORDS} думи, а е {n}."
            )
        return v


class Question(BaseModel):
    reasoning: str
    concept: str
    question: str
    key_points: list[KeyPoint]


MAX_CONCEPT_NAME_CHARS = 120


class Concept(BaseModel):
    name: str
    chunk_ids: list[str]

    @field_validator("name")
    @classmethod
    def name_is_short_and_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Името на понятието не може да е празно.")
        if len(v) > MAX_CONCEPT_NAME_CHARS:
            raise ValueError(
                f"Името на понятието е над {MAX_CONCEPT_NAME_CHARS} знака; трябва да е кратко име."
            )
        return v


class ConceptList(BaseModel):
    reasoning: str  # първо: кои са основните идеи на раздела
    concepts: list[Concept]
