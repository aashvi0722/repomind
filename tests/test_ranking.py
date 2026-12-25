import pytest

from repomind.chunking import chunk_files
from repomind.index import IndexStore
from repomind.ranking import Reason, code_names, rank
from repomind.source import RepoId, SourceFile

SHOP = RepoId("me", "shop")
FILES = {
    "src/shop/price.py": '''\
def total(items):
    """Add up the prices of all items."""
    return sum(item.price for item in items)


def apply_discount(price, percent):
    if percent > MAX_DISCOUNT:
        raise ValueError("discount too large")
    return price * (100 - percent) / 100
''',
    "src/shop/mail.py": "def send_receipt(address):\n    server.send(address)\n",
    "src/shop/stock.py": "def count():\n    return database.count()\n",
    "tests/test_price.py": "def test_discount():\n    assert apply_discount(10, 50) == 5\n",
}


@pytest.fixture
def store(settings) -> IndexStore:
    store = IndexStore(settings.data_dir)
    files = [SourceFile(path, text) for path, text in FILES.items()]
    store.save(SHOP, "abc", len(files), chunk_files(files))
    return store


def test_combines_the_title_and_the_text(store) -> None:
    places = rank(store, SHOP, "Wrong price", "The discount is not applied.")
    assert [place.chunk.name for place in places][:2] == ["apply_discount", "total"]
    best = places[0]
    assert best.reason is Reason.WORDS
    assert set(best.terms) == {"discount", "price"}
    assert best.lines == (6, 8, 9)


def test_a_mentioned_function_is_found(store) -> None:
    place = rank(store, SHOP, "Mail problem", "It happens in `send_receipt`.")[0]
    assert (place.chunk.name, place.reason) == ("send_receipt", Reason.NAME)


@pytest.mark.parametrize(
    "path",
    [
        "/usr/lib/python3.13/site-packages/shop/stock.py",
        r"C:\Users\me\venv\Lib\site-packages\shop\stock.py",
        "src/shop/stock.py",
    ],
)
def test_an_error_trace_counts_most(store, path) -> None:
    trace = f'File "app.py", line 1, in main\n  File "{path}", line 2, in count\nKeyError: price'
    place = rank(store, SHOP, "Crash", trace)[0]
    assert (place.chunk.name, place.reason) == ("count", Reason.TRACE)


def test_other_files_with_the_same_ending_are_not_in_the_trace(store) -> None:
    trace = 'File "/x/myshop/stock.py", line 2, in count'
    assert all(p.reason is not Reason.TRACE for p in rank(store, SHOP, "Crash", trace))


def test_tests_are_separate(store) -> None:
    code = rank(store, SHOP, "Wrong discount", "")
    tests = rank(store, SHOP, "Wrong discount", "", tests=True)
    assert "test_discount" not in [place.chunk.name for place in code]
    assert [place.chunk.name for place in tests] == ["test_discount"]


@pytest.mark.parametrize("title", ["", "???", "the of and", "zebra"])
def test_nothing_fits(store, title) -> None:
    assert rank(store, SHOP, title, "") == []


def test_plain_words_and_links_are_no_reason(store) -> None:
    place = rank(store, SHOP, "discount", "return None https://example.com/percent")[0]
    assert place.terms == ("discount",)


def test_parts_of_a_long_function_are_shown_once(settings) -> None:
    store = IndexStore(settings.data_dir)
    lines = "\n".join(f"    discount_{i} = {i}" for i in range(250))
    chunks = chunk_files([SourceFile("a.py", f"def long():\n{lines}\n")])
    assert len(chunks) == 3
    store.save(SHOP, "abc", 1, chunks)
    assert len(rank(store, SHOP, "discount", "")) == 1


def test_recognises_names_from_code() -> None:
    text = "`total` calls add_item() and Cart.checkout or HTTPAdapter, but not Normal words"
    assert code_names(text) == {"total", "add_item", "Cart", "checkout", "HTTPAdapter"}


def test_long_texts_stay_fast(store) -> None:
    rank(store, SHOP, "a_" * 5_000, "`" * 5_000 + "a.b(" * 5_000 + 'File "' * 1_000)


def test_the_title_is_not_drowned_by_a_long_text(store) -> None:
    text = "The database server has a count of 3. Send the address of the server."
    assert rank(store, SHOP, "discount", text)[0].chunk.name == "apply_discount"
