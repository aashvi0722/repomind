import pytest

from repomind.chunking import Chunk
from repomind.citations import MAX_NAMES, check
from repomind.index import IndexStore
from repomind.source import RepoId

REPO = RepoId("me", "shop")
PRICE = Chunk(
    "price.py",
    "total",
    "function",
    10,
    14,
    "# total is easy\ndef total(items: list) -> int:\n"
    "    if tax == 0:\n        tax = 1\n    return tax",
)
MAIL = Chunk("mail.py", "Mail", "class", 1, 2, "class Mail:\n    total = None")
OTHER = Chunk("other.py", "far_away", "function", 1, 1, "def far_away(): pass")


@pytest.fixture
def store(settings) -> IndexStore:
    store = IndexStore(settings.data_dir)
    store.save(REPO, "abc", 3, [PRICE, MAIL, OTHER])
    return store


@pytest.fixture
def lookup(store):
    def run(answer: str, known: str = "") -> tuple[dict, tuple]:
        result = check(store, REPO, answer, [PRICE, MAIL], known)
        found = {m.text: f"{m.chunk.path}:{m.line}" for m in result.mentions}
        return found, result.unknown

    return run


def test_leads_to_the_definition(lookup) -> None:
    assert lookup("`total()` adds `tax`, see `Mail`") == (
        {"total": "price.py:11", "tax": "price.py:13", "Mail": "mail.py:1"},
        (),
    )


def test_reports_names_that_do_not_exist(lookup) -> None:
    found, unknown = lookup("Call `compute_total` or apply_everything(), then `far_away`.")
    assert found == {}  # It exists, but the AI has not seen it.
    assert unknown == ("compute_total", "apply_everything")


def test_names_from_the_question_are_not_reported(lookup) -> None:
    assert lookup("About `my_script`", known="my_script fails")[1] == ()


def test_finds_line_numbers(lookup) -> None:
    assert lookup("See line 12 and Lines 13-14.")[0] == {
        "line 12": "price.py:12",
        "Lines 13": "price.py:13",
    }
    assert lookup("line 99, line 0, line 12345678, deadline 12") == ({}, ())


def test_an_unclear_line_number_leads_nowhere(store) -> None:
    assert check(store, REPO, "line 1", [MAIL, OTHER]).mentions == ()


def test_ordinary_words_examples_and_keywords_are_ignored(lookup) -> None:
    text = (
        "The total tax is not None. `return` `if` `x`\n```python\nmade_up()\n```\n```\nopen_end()"
    )
    assert lookup(text) == ({}, ())


def test_strange_answers_are_harmless(lookup) -> None:
    lookup("`" * 10_000 + "```" * 5_000)
    _, unknown = lookup(" ".join(f"`name_{i}`" for i in range(500)))
    assert len(unknown) == MAX_NAMES
