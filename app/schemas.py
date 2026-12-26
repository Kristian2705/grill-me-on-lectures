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