"""Central config. Reads from env with sensible defaults.

Path defaults are resolved against the *project root* (the ``codebase-rag/``
directory that contains ``backend/`` and ``frontend/``), NOT the current
working directory. That way ``uv run`` from inside ``backend/`` and
``uv run --directory backend`` from the project root both find the same
``data/microservices-demo`` and ``data/chroma`` folders.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    # Load .env from project root (one level up from backend/) and from backend/.
    _here = Path(__file__).resolve()
    for candidate in (
        _here.parent.parent.parent / ".env",
        _here.parent.parent / ".env",
    ):
        if candidate.exists():
            load_dotenv(candidate)
except ImportError:
    pass


def _find_project_root() -> Path:
    """Return the codebase-rag/ directory (parent of backend/).

    Layout:
        codebase-rag/           <-- returned
          backend/
            pyproject.toml
            app/
              config.py         <-- __file__
          frontend/
          data/
    """
    here = Path(__file__).resolve()
    # Walk up looking for a directory that contains backend/pyproject.toml
    for ancestor in here.parents:
        if (ancestor / "backend" / "pyproject.toml").exists():
            return ancestor
    # Fallback: app/ -> backend/ -> project_root
    return here.parent.parent.parent


PROJECT_ROOT: Path = _find_project_root()


def _resolve_path(env_var: str, default_rel: str) -> Path:
    """Read an env var path. Absolute paths are used as-is.
    Relative paths are resolved against the project root (not CWD).
    """
    raw = os.getenv(env_var, default_rel)
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = (PROJECT_ROOT / p).resolve()
    return p


@dataclass
class Settings:
    # Provider toggle: one of "stub" | "bedrock" | "local"
    provider_mode: str = os.getenv("PROVIDER_MODE", "stub").lower()

    # AWS / Bedrock
    aws_region: str = os.getenv("AWS_REGION", "us-east-1")
    embed_model: str = os.getenv("BEDROCK_EMBED_MODEL", "amazon.titan-embed-text-v2:0")
    llm_model: str = os.getenv(
        "BEDROCK_LLM_MODEL", "anthropic.claude-3-5-sonnet-20241022-v2:0"
    )

    # Local models (demo mode, runs on the laptop — no network, no API keys)
    local_embed_model: str = os.getenv("LOCAL_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
    local_llm_model: str = os.getenv("LOCAL_LLM_MODEL", "qwen2.5-coder:7b")
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

    # Storage
    chroma_path: Path = _resolve_path("CHROMA_PATH", "data/chroma")
    collection_name: str = os.getenv("COLLECTION_NAME", "online_boutique")

    # Target repo
    target_repo_path: Path = _resolve_path(
        "TARGET_REPO_PATH", "data/microservices-demo"
    )

    # Exposed for debugging / error messages
    project_root: Path = PROJECT_ROOT

    @property
    def use_stub(self) -> bool:
        return self.provider_mode == "stub"

    @property
    def use_local(self) -> bool:
        return self.provider_mode == "local"

    @property
    def use_bedrock(self) -> bool:
        return self.provider_mode == "bedrock"


settings = Settings()
