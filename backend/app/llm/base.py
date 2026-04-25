"""LLM provider interface + factory.

The factory honors ``PROVIDER_MODE`` from config:
  - "stub"    -> echoes prompt (no network, free)
  - "local"   -> Ollama (qwen2.5-coder:7b by default)
  - "bedrock" -> Anthropic Claude 3.5 Sonnet on AWS Bedrock
"""
from __future__ import annotations

from functools import lru_cache
from typing import Protocol

from ..config import settings


class LLM(Protocol):
    model_id: str

    def complete(self, prompt: str, *, max_tokens: int = 1024, temperature: float = 0.2) -> str:
        ...


def _build_llm(mode: str) -> LLM:
    if mode == "stub":
        from .stub import StubLLM
        return StubLLM()
    if mode == "local":
        from .local import OllamaLLM
        return OllamaLLM(model_id=settings.local_llm_model)
    if mode == "bedrock":
        from .bedrock import BedrockClaude
        return BedrockClaude()
    raise ValueError(
        f"Unknown PROVIDER_MODE={mode!r}. Use one of: stub, local, bedrock."
    )


@lru_cache(maxsize=4)
def _cached_llm(mode: str) -> LLM:
    """Process-wide singleton — avoids re-creating boto3/requests clients
    on every request and keeps the Ollama keep-alive warm.
    """
    return _build_llm(mode)


def get_llm() -> LLM:
    return _cached_llm(settings.provider_mode)


def reset_llm_cache() -> None:
    _cached_llm.cache_clear()
