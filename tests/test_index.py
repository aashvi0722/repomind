import sqlite3
import threading
from contextlib import closing

import pytest
from conftest import SHOP

from repomind.chunking import Chunk, chunk_files
from repomind.errors import RepoMindError
from repomind.index import IndexStore, words
from repomind.source import RepoId, SourceFile

REPO = RepoId("Me", "Shop")


@pytest.fixture
def store(tmp_path) -> IndexStore:
    store = IndexStore(tmp_path / "new" / "folder")
    files = [SourceFile("shop.py", SHOP), SourceFile("tests/test_shop.py", "def test_cart(): pass")]
    store.save(REPO, "c0ffee", 2, chunk_files(files))
    return store


def test_words() -> None:
    assert words("HTTPAdapter.max_retries2") == [
        "httpadapter", "http", "adapter", "max", "retries2", "retries", "2",
    ]  # fmt: skip
    assert words("größe 数据") == ["größe", "数据"]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("How do I add an item to the shopping cart?", "ShoppingCart.add_item"),
        ("where are DISCOUNTS applied", "apply_discount"),  # Other forms of a word.
        ("ShoppingCart currency", "ShoppingCart"),
    ],
)
def test_finds_the_best_code_first(store: IndexStore, question: str, expected: str) -> None:
    assert store.search(REPO, question)[0].chunk.name == expected


def test_tests_are_kept_apart(store: IndexStore) -> None:
    assert not any(hit.chunk.is_test for hit in store.search(REPO, "cart"))
    assert [hit.chunk.name for hit in store.search(REPO, "cart", tests=True)] == ["test_cart"]


@pytest.mark.parametrize(
    "question",
    ["", "???", "what is this", 'cart" OR name:*', "cart AND (", "NEAR(cart)", "'; DROP TABLE x",
     "\0", "cart*", "-cart", "x" * 5000, "a b " * 3000],
)  # fmt: skip
def test_strange_questions_are_harmless(store: IndexStore, question: str) -> None:
    store.search(REPO, question)
    assert store.get(REPO)


def test_info_ignores_case_and_survives_a_restart(store: IndexStore, tmp_path) -> None:
    info = IndexStore(tmp_path / "new" / "folder").get(RepoId("me", "SHOP"))
    assert info and (str(info.repo), info.commit, info.files) == ("Me/Shop", "c0ffee", 2)


def test_remove(store: IndexStore) -> None:
    assert store.remove(REPO) and not store.remove(REPO)
    with pytest.raises(RepoMindError, match="not been indexed"):
        store.search(REPO, "cart")


def test_failed_update_keeps_the_old_index(store: IndexStore, tmp_path) -> None:
    def broken():
        yield from chunk_files([SourceFile("x.py", "x = 1")])
        raise ValueError

    with pytest.raises(ValueError):
        store.save(REPO, "new", 1, broken())
    assert store.get(REPO).commit == "c0ffee"
    assert [p.suffix for p in (tmp_path / "new" / "folder").iterdir()] == [".db"]


def test_damaged_and_outdated_files_are_ignored(store: IndexStore, tmp_path) -> None:
    folder = tmp_path / "new" / "folder"
    (folder / "bad_file.db").write_bytes(b"not a database")
    (folder / "empty_file.db").touch()
    with closing(sqlite3.connect(folder / "old_version.db")) as db:
        db.execute("PRAGMA user_version = 999")
    assert [str(info.repo) for info in store.all()] == ["Me/Shop"]


def test_many_readers_at_once(store: IndexStore) -> None:
    results: list[int] = []
    threads = [
        threading.Thread(target=lambda: results.append(len(store.search(REPO, "cart"))))
        for _ in range(20)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 20 and set(results) == {results[0]} and results[0] > 0


def test_repeated_words_count_more(settings) -> None:
    store = IndexStore(settings.data_dir)
    repo = RepoId("me", "shop")
    chunks = [
        Chunk("a.py", "x", "function", 1, 1, "apple"),
        Chunk("b.py", "y", "function", 1, 1, "pear"),
    ]
    store.save(repo, "abc", 2, chunks)
    text = "apple pear pear"
    once = {hit.chunk.path: hit.score for hit in store.search(repo, text)}
    more = {hit.chunk.path: hit.score for hit in store.search(repo, text, repeats=5)}
    assert once["b.py"] == once["a.py"] == more["a.py"] < more["b.py"]


def test_puts_files_together_again(settings) -> None:
    store = IndexStore(settings.data_dir)
    repo = RepoId("me", "shop")
    text = "\n# é\nimport a\n\n\nclass B:\n\n    def c(self):\n        pass\n\n    d = 1\n\n\ne = 2"
    store.save(repo, "abc", 1, chunk_files([SourceFile("a.py", text)]))
    assert store.file(repo, "a.py") == text
    assert store.file(repo, "b.py") is None
    assert store.at(repo, "a.py", 9).name == "B.c"
    assert store.at(repo, "a.py", 99) is None
