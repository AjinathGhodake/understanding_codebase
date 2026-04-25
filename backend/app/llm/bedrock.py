"""Anthropic Claude 3.5 Sonnet via AWS Bedrock.

Matches the code shown in Segment 6 of the talk.
"""
from __future__ import annotations

import json

from ..config import settings


class BedrockClaude:
    model_id: str = settings.llm_model

    def __init__(self, region: str | None = None) -> None:
        import boto3
        self._client = boto3.client(
            "bedrock-runtime",
            region_name=region or settings.aws_region,
        )

    def complete(self, prompt: str, *, max_tokens: int = 1024, temperature: float = 0.2) -> str:
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [
                {"role": "user", "content": prompt},
            ],
        })
        resp = self._client.invoke_model(modelId=self.model_id, body=body)
        payload = json.loads(resp["body"].read())
        # Bedrock Claude returns {"content": [{"type": "text", "text": "..."}], ...}
        parts = payload.get("content", [])
        texts = [p.get("text", "") for p in parts if p.get("type") == "text"]
        return "".join(texts).strip()

    def stream_complete(self, prompt: str, *, max_tokens: int = 1024, temperature: float = 0.2):
        """Native Bedrock streaming via invoke_model_with_response_stream.

        Emits the same per-token chunks that the Anthropic API's streaming
        endpoint produces: each ``content_block_delta`` event carries a
        ``text`` fragment.
        """
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        })
        resp = self._client.invoke_model_with_response_stream(
            modelId=self.model_id, body=body
        )
        for event in resp.get("body", []):
            chunk = event.get("chunk")
            if not chunk:
                continue
            data = json.loads(chunk["bytes"].decode("utf-8"))
            if data.get("type") == "content_block_delta":
                delta = data.get("delta", {})
                text = delta.get("text")
                if text:
                    yield text
            elif data.get("type") == "message_stop":
                break
