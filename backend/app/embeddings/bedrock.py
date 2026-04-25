"""Amazon Titan Embed v2 via AWS Bedrock.

Matches the code shown in Segment 5 of the talk. Kept deliberately minimal
so the slide and the implementation are 1:1 readable.
"""
from __future__ import annotations

import json
import time
from typing import Sequence

from ..config import settings


class BedrockEmbedder:
    model_id: str = settings.embed_model
    dim: int = 1024  # Titan v2 default output dim

    def __init__(self, region: str | None = None) -> None:
        import boto3  # imported lazily so stub path works without boto3 installed
        self._client = boto3.client(
            "bedrock-runtime",
            region_name=region or settings.aws_region,
        )

    def _invoke(self, text: str) -> list[float]:
        body = json.dumps({"inputText": text})
        resp = self._client.invoke_model(modelId=self.model_id, body=body)
        payload = json.loads(resp["body"].read())
        return payload["embedding"]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        # Titan Embed is single-input per call. Loop with light throttling.
        out: list[list[float]] = []
        for i, t in enumerate(texts):
            out.append(self._invoke(t))
            if i and i % 50 == 0:
                time.sleep(0.2)
        return out

    def embed_one(self, text: str) -> list[float]:
        return self._invoke(text)
