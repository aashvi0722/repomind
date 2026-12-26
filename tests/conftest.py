import json
import subprocess
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
import requests

from repomind import issues, source
from repomind.config import Settings
from repomind.service import Answer, RepoMind

SHOP = '''\
"""A tiny shop."""

MAX_DISCOUNT = 30


# Rounds in favour of the customer.
@cached
def apply_discount(price, percent):
    return price * (100 - min(percent, MAX_DISCOUNT)) / 100


class ShoppingCart:
    """Holds the items a customer wants to buy."""

    currency = "EUR"

    def add_item(self, item):
        self.items.append(item)
'''


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data")


@pytest.fixture
def github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, str]], str]:
    """Pretend that a folder on this computer is a repository on GitHub."""

    def create(files: dict[str, str]) -> str:
        root = tmp_path / "origin"
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")
        return commit(root)

    def commit(root: Path) -> str:
        def git(*args: str) -> str:
            identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
            command = ["git", *identity, "-C", str(root), *args]
            return subprocess.run(command, check=True, capture_output=True, text=True).stdout

        git("init", "--quiet")
        git("add", "--all")
        git("commit", "--quiet", "--message", "x")
        # Only the tests may fetch from a folder.
        allowed = (*source._SAFE_GIT, "-c", "protocol.file.allow=always")
        monkeypatch.setattr(source, "_SAFE_GIT", allowed)
        monkeypatch.setattr(source.RepoId, "url", property(lambda _: root.as_uri()))
        return git("rev-parse", "HEAD").strip()

    create.commit = commit  # type: ignore[attr-defined]
    return create


class Reply:
    """An answer from GitHub, as the requests library returns it."""

    def __init__(self, data: object = None, status: int = 200, **headers: str) -> None:
        self.status_code = status
        self.headers = {name.replace("_", "-"): value for name, value in headers.items()}
        self.is_redirect = "Location" in headers
        self.content = data if isinstance(data, bytes) else json.dumps(data).encode()

    def __enter__(self) -> "Reply":
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def iter_content(self, size: int) -> list[bytes]:
        return [self.content[i : i + size] for i in range(0, len(self.content), size)]


@pytest.fixture
def replies(monkeypatch: pytest.MonkeyPatch) -> list[Reply | Exception]:
    """Answers that GitHub will give, one after the other."""
    waiting: list[Reply | Exception] = []

    def get(url: str, **options: object) -> Reply:
        sent.append((url, options))
        reply = waiting.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    sent: list[tuple[str, dict[str, object]]] = []
    get.sent = sent  # type: ignore[attr-defined]
    monkeypatch.setattr(requests, "get", get)
    return waiting


def issue_data(**changes: object) -> dict[str, object]:
    return {
        "repository_url": f"{issues.API}/repos/me/shop",
        "number": 7,
        "title": "Wrong discount",
        "body": "The price is wrong.",
        "state": "open",
        "assignees": [],
        "comments": 2,
        "labels": [{"name": "bug"}],
    } | changes


@pytest.fixture
def github_issue(replies: list[Reply | Exception]) -> Callable[..., None]:
    """An issue, and what was said about it."""

    def add(discussion: Sequence[object] = (), **changes: object) -> None:
        replies.extend([Reply(issue_data(**changes)), Reply(list(discussion))])

    return add


class FakeModel:
    """An AI that always says the same, and remembers what it was asked."""

    def __init__(self, text: str = "An answer.", context: int = 4096) -> None:
        self.context = context
        self.text = text
        self.asked: list[Sequence[dict[str, str]]] = []

    def answer(self, messages: Sequence[dict[str, str]], max_tokens: int) -> Iterator[str]:
        self.asked.append(messages)
        yield from self.text.splitlines(keepends=True)

    @property
    def size(self) -> int:
        return sum(len(message["content"]) for message in self.asked[-1])


def ask(mind: RepoMind, *args: object, **options: object) -> Answer:
    *parts, answer = mind.ask(*args, **options)
    assert isinstance(answer, Answer) and "".join(parts) == answer.text
    return answer
