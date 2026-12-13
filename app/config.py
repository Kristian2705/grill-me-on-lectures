"""Настройки от .env. Без хардкоднати модели и ключове."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    provider: str
    anthropic_api_key: str
    openai_api_key: str
    model_strong: str
    model_cheap: str


def get_settings() -> Settings:
    return Settings(
        provider=os.getenv("LLM_PROVIDER", "anthropic").lower(),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        model_strong=os.getenv("MODEL_STRONG", ""),
        model_cheap=os.getenv("MODEL_CHEAP", ""),
    )