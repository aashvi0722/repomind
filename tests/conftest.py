import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from repomind import source
from repomind.config import Settings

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
