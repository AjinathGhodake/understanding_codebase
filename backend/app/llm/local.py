"""Local LLM via Ollama (no network, no API keys).

Default model: ``qwen2.5-coder:7b`` — a code-tuned 7B model that punches
well above its weight on code Q&A. On an M2 MacBook (24 GB RAM, 10-core
GPU) the quantized weights (~4.7 GB) load fast and leave plenty of
headroom for embeddings + the rest of the stack.

Setup (one-time, on the demo laptop):

    brew install ollama
    ollama serve                     # in one terminal
    ollama pull qwen2.5-coder:7b     # ~4.7 GB

Then set ``PROVIDER_MODE=local`` and the backend will hit
``http://localhost:11434`` automatically.
"""
from __future__ import annotations

import json

from ..config import settings


class OllamaLLM:
    """Minimal Ollama client; honors the ``LLM`` Protocol from ``base.py``."""

    model_id: str = "qwen2.5-coder:7b"

    def __init__(
        self,
        model_id: str | None = None,
        base_url: str | None = None,
        timeout: float = 180.0,
    ) -> None:
        self.model_id = model_id or settings.local_llm_model or self.model_id
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.timeout = timeout

    def complete(
        self,
        prompt: str,
        *,
        max_tokens: int = 1024,
        temperature: float = 0.2,
    ) -> str:
        # Lazy import so the stub/bedrock paths don't require `requests`.
        import requests

        url = f"{self.base_url}/api/generate"
        payload = {
            "model": self.model_id,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        try:
            resp = requests.post(url, json=payload, timeout=self.timeout)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(
                f"Could not reach Ollama at {self.base_url}. "
                f"Start it with `ollama serve` and pull the model: "
                f"`ollama pull {self.model_id}`."
            ) from e

        data = resp.json()
        # Ollama /api/generate returns {"response": "...", "done": true, ...}
        return (data.get("response") or "").strip()

    def stream_complete(
        self,
        prompt: str,
        *,
        max_tokens: int = 1024,
        temperature: float = 0.2,
    ):
        """Yield token-ish chunks as Ollama produces them.

        Ollama's /api/generate with ``stream: true`` returns newline-delimited
        JSON where each line is roughly one token with ``{"response": "...",
        "done": false}``. This is the big demo-day UX win: tokens appear as
        they are generated instead of blocking ~8 s for the full answer.
        """
        import json as _json
        import requests

        url = f"{self.base_url}/api/generate"
        payload = {
            "model": self.model_id,
            "prompt": prompt,
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        try:
            with requests.post(
                url, json=payload, stream=True, timeout=self.timeout
            ) as resp:
                resp.raise_for_status()
                for raw in resp.iter_lines(decode_unicode=True):
                    if not raw:
                        continue
                    try:
                        obj = _json.loads(raw)
                    except _json.JSONDecodeError:
                        continue
                    tok = obj.get("response") or ""
                    if tok:
                        yield tok
                    if obj.get("done"):
                        break
        except requests.exceptions.ConnectionError as e:
            raise RuntimeError(
                f"Could not reach Ollama at {self.base_url}. "
                f"Start it with `ollama serve` and pull the model: "
                f"`ollama pull {self.model_id}`."
            ) from e
