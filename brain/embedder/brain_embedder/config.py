"""Embedder settings."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env.brain", extra="ignore")

    PROVIDER: Literal["voyage", "vllm", "stub"] = "voyage"
    MODEL: str = "voyage-code-3"
    DIMENSIONS: int = 1024
    POOL_SIZE: int = 4
    REQUEST_TIMEOUT_S: float = 10.0

    VOYAGE_API_BASE: str = "https://api.voyageai.com/v1/embeddings"
    VOYAGE_API_KEY: str = ""

    VLLM_URL: str = "http://vllm:8000/v1/embeddings"
    VLLM_API_KEY: str = ""

    BATCH_MAX_SIZE: int = 64
    BATCH_MAX_WAIT_MS: int = 20

    BRAIN_LOG_LEVEL: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
