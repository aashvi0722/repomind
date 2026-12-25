"""Talks to an AI model through an OpenAI-compatible API."""

import json
import re
from collections.abc import Iterator, Sequence
from typing import Any, Literal, Protocol, TypedDict

import requests

from repomind.config import Settings
from repomind.errors import RepoMindError

CONNECT_SECONDS = 5
SILENT_SECONDS = 300  # Small computers need minutes to read a long prompt.
MAX_ANSWER_CHARS = 20_000

TOO_SLOW = "The AI took too long to answer. Try a smaller model."
CUT_OFF = "The AI stopped in the middle of its answer. Please try again."
UNREADABLE = "The AI sent an answer that could not be read."


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class Model(Protocol):
    context: int

    def answer(self, messages: Sequence[Message], max_tokens: int) -> Iterator[str]: ...


class ChatModel:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.context = settings.ai_context

    def answer(self, messages: Sequence[Message], max_tokens: int) -> Iterator[str]:
        """Give the answer in small parts, as soon as the AI has written them."""
        settings = self._settings
        headers = {"Authorization": f"Bearer {settings.ai_key}"} if settings.ai_key else {}
        body = {
            "model": settings.ai_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.1,
            "stream": True,
        }
        try:
            with requests.post(
                f"{settings.ai_url}/chat/completions", json=body, headers=headers, stream=True,
                timeout=(CONNECT_SECONDS, SILENT_SECONDS),
                allow_redirects=False,  # The question contains code, so it goes nowhere else.
            ) as response:  # fmt: skip
                if response.status_code != requests.codes.ok:
                    raise RepoMindError(_explain(response, settings.ai_model))
                yield from _not_empty(_limited(_read(response)))
        except requests.ConnectionError as error:
            # A time limit that passes during the answer is reported as this, too.
            if "timed out" in str(error).lower() and not isinstance(error, requests.ConnectTimeout):
                raise RepoMindError(TOO_SLOW) from None
            raise RepoMindError(
                f"Could not reach the AI at {settings.ai_url}. If you use Ollama, is it running?"
            ) from None
        except requests.ReadTimeout:
            raise RepoMindError(TOO_SLOW) from None
        except requests.RequestException:
            raise RepoMindError(CUT_OFF) from None


def _read(response: requests.Response) -> Iterator[str]:
    if "text/event-stream" not in response.headers.get("Content-Type", ""):
        yield _text(_parse(response.content), "message")  # Not every service can stream.
        return
    for line in response.iter_lines(chunk_size=1):  # Larger chunks would hold words back.
        kind, _, value = line.partition(b":")
        if kind != b"data":
            continue
        if value.strip() == b"[DONE]":
            return
        event = _parse(value)
        if "error" in event:
            raise RepoMindError(CUT_OFF)
        if event.get("choices"):  # The last event may only contain statistics.
            yield _text(event, "delta")
    raise RepoMindError(CUT_OFF)


def _parse(data: bytes) -> dict[str, Any]:
    try:
        event = json.loads(data)
    except ValueError:
        event = None
    if not isinstance(event, dict):
        raise RepoMindError(UNREADABLE)
    return event


def _text(event: dict[str, Any], part: str) -> str:
    try:
        choice = event["choices"][0]
        text = choice[part].get("content") or ""
        if not isinstance(text, str):
            raise TypeError
    except (LookupError, TypeError, AttributeError):
        raise RepoMindError(UNREADABLE) from None
    return text + " ..." if choice.get("finish_reason") == "length" else text


def _limited(parts: Iterator[str]) -> Iterator[str]:
    size = 0
    for part in parts:
        size += len(part)
        if size > MAX_ANSWER_CHARS:
            return
        yield part


def _not_empty(parts: Iterator[str]) -> Iterator[str]:
    has_text = False
    for part in parts:
        if not has_text:
            part = part.lstrip()
            has_text = bool(part)
        if part:
            yield part
    if not has_text:
        raise RepoMindError("The AI sent an empty answer. Please try again.")


def _explain(response: requests.Response, model: str) -> str:
    # What the service says is only used to recognise the problem, and never shown.
    details = response.raw.read(2_000, decode_content=True).decode(errors="replace").lower()
    if response.status_code == 500 and re.search(r"cuda|gpu|vulkan|rocm|metal", details):
        return (
            f'The graphics card could not run the AI model "{model}". Try a smaller model, or '
            "see README.md for how to run it without the graphics card."
        )
    if response.status_code == 500 and "memory" in details:
        return f'There is not enough free memory for the AI model "{model}". Try a smaller one.'
    match response.status_code:
        case 401 | 403:
            return "The AI service refused the key. Check REPOMIND_AI_KEY."
        case 404:
            return f'The AI model "{model}" was not found. With Ollama, run: ollama pull {model}'
        case 429:
            return "The AI service says that a rate limit or budget has been reached."
        case 502 | 503 | 504:
            return "The AI is not available right now. Please try again in a moment."
        case status:
            return f"The AI service answered with an error (status {status})."
