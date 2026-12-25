"""Settings, read from environment variables."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from repomind.errors import RepoMindError


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    # Any service with an OpenAI-compatible API: Ollama, api-gateway and others.
    ai_url: str = "http://localhost:11434/v1"
    ai_model: str = "qwen2.5-coder:3b"
    ai_key: str = field(default="", repr=False)
    # The longest prompt plus answer, in tokens. Ollama's own default is 4096.
    ai_context: int = 4096
    # Optional. Raises the number of issues that GitHub lets you read in an hour.
    github_token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        settings = cls(
            data_dir=Path(env.get("REPOMIND_DATA", "") or Path.home() / ".repomind"),
            ai_url=(env.get("REPOMIND_AI_URL") or cls.ai_url).rstrip("/"),
            ai_model=env.get("REPOMIND_AI_MODEL") or cls.ai_model,
            ai_key=env.get("REPOMIND_AI_KEY", "").strip(),
            ai_context=_integer(env, "REPOMIND_AI_CONTEXT", cls.ai_context, minimum=2048),
            github_token=env.get("REPOMIND_GITHUB_TOKEN", "").strip(),
        )
        url = urlsplit(settings.ai_url)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise RepoMindError("REPOMIND_AI_URL must look like http://localhost:11434/v1")
        return settings


def _integer(env: Mapping[str, str], name: str, default: int, minimum: int) -> int:
    text = env.get(name, "")
    if not text:
        return default
    if not text.isascii() or not text.isdigit() or int(text) < minimum:
        raise RepoMindError(f"{name} must be a whole number of at least {minimum}")
    return int(text)
