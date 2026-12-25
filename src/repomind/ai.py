"""Talks to an AI model through an OpenAI-compatible API."""

from typing import Protocol

import requests

from repomind.config import Settings
from repomind.errors import RepoMindError

CONNECT_SECONDS = 5
ANSWER_SECONDS = 300  # Small computers need minutes for a long answer.


class Model(Protocol):
    context: int

    def ask(self, instructions: str, message: str, max_tokens: int) -> str: ...


class ChatModel:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.context = settings.ai_context

    def ask(self, instructions: str, message: str, max_tokens: int) -> str:
        settings = self._settings
        headers = {"Authorization": f"Bearer {settings.ai_key}"} if settings.ai_key else {}
        body = {
            "model": settings.ai_model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": message},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.1,
        }
        try:
            response = requests.post(
                f"{settings.ai_url}/chat/completions", json=body, headers=headers,
                timeout=(CONNECT_SECONDS, ANSWER_SECONDS),
                allow_redirects=False,  # The question contains code, so it goes nowhere else.
            )  # fmt: skip
        except requests.ReadTimeout:
            raise RepoMindError("The AI took too long to answer. Try a smaller model.") from None
        except requests.RequestException:
            raise RepoMindError(
                f"Could not reach the AI at {settings.ai_url}. If you use Ollama, is it running?"
            ) from None
        if response.status_code != requests.codes.ok:
            raise RepoMindError(_explain(response.status_code, settings.ai_model))
        try:
            answer = response.json()["choices"][0]["message"]["content"]
        except (ValueError, LookupError, TypeError):
            raise RepoMindError("The AI sent an answer that could not be read.") from None
        if not isinstance(answer, str) or not answer.strip():
            raise RepoMindError("The AI sent an empty answer. Please try again.")
        return answer.strip()


def _explain(status: int, model: str) -> str:
    match status:
        case 401 | 403:
            return "The AI service refused the key. Check REPOMIND_AI_KEY."
        case 404:
            return f'The AI model "{model}" was not found. With Ollama, run: ollama pull {model}'
        case 429:
            return "The AI service says that a rate limit or budget has been reached."
        case _:
            return f"The AI service answered with an error (status {status})."
