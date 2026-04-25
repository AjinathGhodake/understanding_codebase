"""Stub LLM: pulls back the retrieved context and echoes a deterministic answer.

Useful for verifying the retrieval side of RAG without spending Bedrock tokens.
The output is intentionally non-conversational so it is obvious in the CLI
that you are in stub mode.
"""
from __future__ import annotations


class StubLLM:
    model_id: str = "stub-llm-v1"

    def complete(self, prompt: str, *, max_tokens: int = 1024, temperature: float = 0.2) -> str:
        head = prompt[:4000]
        tail_note = " [...truncated]" if len(prompt) > 4000 else ""
        return (
            "[STUB LLM ANSWER] Retrieval pipeline is working. "
            "Set PROVIDER_MODE=bedrock to get a real answer.\n\n"
            "--- Prompt received by LLM ---\n"
            f"{head}{tail_note}"
        )

    def stream_complete(self, prompt: str, *, max_tokens: int = 1024, temperature: float = 0.2):
        """Fake-stream the stub answer word-by-word so the frontend streaming
        code path works uniformly across all providers."""
        full = self.complete(prompt, max_tokens=max_tokens, temperature=temperature)
        # Yield in small chunks so the UI gets the "typing" feel in stub mode too.
        for word in full.split(" "):
            yield word + " "
