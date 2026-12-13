"""Договорите за данните между слоевете (Pydantic схеми).

Една схема, три употреби: ограничава модела, валидира изхода му
и дава типовете за останалия код.
"""
from pydantic import BaseModel


class KeyPoint(BaseModel):
    quote: str
    chunk_id: str


class Question(BaseModel):
    reasoning: str
    concept: str
    question: str
    key_points: list[KeyPoint]