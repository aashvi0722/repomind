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


@pytest.mark.parametrize(
    ("path", "code", "trace"),
    [
        ("lib/cart.js", "class Cart {\n  total() {}\n}",
         "    at Cart.total (/app/node_modules/shop/lib/cart.js:2:5)\n    at main (/app/x.js:1:1)"),
        ("lib/cart.js", "const total = () => {}",
         "at async Object.total [as x] (C:\\lib\\cart.js:1:5)"),
        ("src/main/java/com/shop/Cart.java", "class Cart {\n  void total() {}\n}",
         "java.lang.Error: x\n\tat com.shop.Cart.total(Cart.java:2)\n\tat a.B.c(B.java:1)"),
        ("src/main/java/com/shop/Cart.java", "class Cart {\n  Cart() {}\n}",
         "\tat com.shop.Cart.<init>(Cart.java:2)"),
        ("cart/cart.go", "func (c *Cart) Total(a int) {}",
         "panic: x\n\ngoroutine 1 [running]:\ngithub.com/me/shop/cart.(*Cart).Total(0x1, 0x2)\n"
         "\t/go/src/shop/cart/cart.go:1 +0x1d"),
        ("src/cart.cpp", "int shop::Cart::total(int a) { return 1; }",
         "#0  0x00007f3 in shop::Cart::total (this=0x1, a=2) at /home/me/src/cart.cpp:1"),
    ],
)  # fmt: skip
def test_reads_error_traces_of_all_languages(settings, path, code, trace) -> None:
    store = IndexStore(settings.data_dir)
    files = [SourceFile(path, code), SourceFile("other.py", "def total(): pass")]
    store.save(SHOP, "abc", 2, chunk_files(files))
    place = rank(store, SHOP, "crash", trace)[0]
    assert (place.chunk.path, place.reason) == (path, Reason.TRACE)


def test_strange_traces_stay_fast(store) -> None:
    for part in ("at a.", "#1 a ", "at (", "a.b(\n\t", "(((", "a/" * 9 + "("):
        rank(store, SHOP, "x", part * 3_000)


def test_copies_of_the_code_are_shown_once(settings) -> None:
    store = IndexStore(settings.data_dir)
    code = "int discount(int a) {\n  return a;\n}\n"
    files = [
        SourceFile("a.h", "int first;\n" * 50 + code),
        SourceFile("src/shop/price/total.h", "int x;\n" + code),
        SourceFile("src/other.h", code.replace("return a", "return 2 * a")),
    ]
    store.save(SHOP, "abc", 3, chunk_files(files))
    places = rank(store, SHOP, "discount", "")
    assert sorted(p.chunk.path for p in places) == ["src/other.h", "src/shop/price/total.h"]
