import pytest

from repomind import languages
from repomind.chunking import chunk_file
from repomind.languages import MAX_LINES, SUFFIXES, definitions, is_test
from repomind.source import SourceFile

JAVASCRIPT = """\
import x from "x";

/**
 * Adds things.
 */
export default function add(a, b) {
  const inner = () => a;
  return a + b;
}

export const total = async (items) => {
  return items;
};
class Cart extends Base {
  #secret = 1;
  static open = () => 2;
  // Pays.
  async pay() {}
  get size() { return 1; }
}
exports.close = function () {};
Cart.prototype.empty = function () {};
module.exports = { clear() {}, "send": () => {}, price: 3 };
items.forEach((item) => {});
"""

TYPESCRIPT = """\
export interface Item { price: number }
type Price = number | string;
enum Size { S, M }
@Injectable()
export abstract class Shop<T> {
  private readonly find = (id: T): Item => null;
  constructor(private a: string) {}
  open(): void;
  open(a?: string): void {}
}
export namespace Tools {
  export function fix<T>(a: T) {}
}
declare function old(): void;
"""

JAVA = """\
package shop;

/** A shop. */
@Entity
public class Shop<T> extends Base {
  private int size;

  @Override
  // Opens it.
  public <A> List<A> open(int a) throws IOException { return null; }
  Shop() {}
  enum Size { S, M; int cm() { return 1; } }
  interface Door { void close(); }
}
record Price(int cents) { Price { } }
"""

GO = """\
package shop

import "fmt"

// Shop sells.
type Shop struct{ name string }

type (
\tDoor interface{ Close() }
\tList[T any] []T
)

// Open opens.
func (s *Shop) Open(a int) (err error) { return nil }
func (l List[T]) Len() int { return 1 }
func New() *Shop { return nil }
"""

CPP = """\
#include <string>
#define TWICE(x) ((x) * 2)

namespace shop {
template <typename T>
class Cart : public Base<T> {
 public:
  explicit Cart(int a) : a_(a) {}
  ~Cart() {}
  bool operator==(const Cart& other) const { return true; }
  T& at(int i) { return x[i]; }
  void later();
};
struct Item *open(struct Item *item) { return item; }
}  // namespace shop

template <typename T>
void shop::Cart<T>::later() {}
static int *count(void) { return 0; }
enum Size { S, M };
TEST_F(CartTest, IsEmpty) { EXPECT(1); }
"""


def names(path: str, text: str) -> list[str]:
    def flat(found) -> list[str]:
        return [name for d in found for name in (d.name, *flat(d.inner))]

    return flat(definitions(path, text))


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        ("a.js", JAVASCRIPT, "add total Cart Cart.open Cart.pay Cart.size close "
         "Cart.empty clear send"),
        ("a.ts", TYPESCRIPT, "Item Price Size Shop Shop.find Shop.constructor Shop.open "
         "Tools Tools.fix"),
        ("A.java", JAVA, "Shop Shop.open Shop.Shop Shop.Size Shop.Size.cm Shop.Door "
         "Shop.Door.close Price Price.Price"),
        ("a.go", GO, "Shop Door List Shop.Open List.Len New"),
        ("a.cpp", CPP, "TWICE Cart Cart.Cart Cart.~Cart Cart.operator== Cart.at open "
         "shop.Cart.later count Size CartTest.IsEmpty"),
        ("a.c", "int main(int c, char **v) {\n}\nstruct a { int b; };\nstatic struct a x;",
         "main a"),
        ("a.tsx", "export const Page: FC = () => <div>{a}</div>;", "Page"),
    ],
)  # fmt: skip
def test_finds_definitions(path: str, text: str, expected: str) -> None:
    assert names(path, text) == expected.split()


def test_includes_comments_annotations_and_wrappers() -> None:
    def span(path: str, text: str, name: str) -> tuple[int, int]:
        return next((c.start, c.end) for c in chunk_file(SourceFile(path, text)) if c.name == name)

    assert span("a.js", JAVASCRIPT, "add") == (3, 9)
    assert span("a.js", JAVASCRIPT, "Cart.pay") == (17, 18)
    assert span("a.ts", TYPESCRIPT, "Shop")[0] == 4
    assert span("A.java", JAVA, "Shop.open") == (8, 10)
    assert span("a.go", GO, "Shop.Open") == (13, 14)
    assert span("a.cpp", CPP, "shop.Cart.later") == (17, 18)


def test_tests_are_named_after_their_description() -> None:
    text = (
        'describe("Cart", () => {\n  it("adds v1.2 items", () => {});\n  it.skip(`is ok`, f)\n});'
    )
    long = text.replace("\n", "\n" * MAX_LINES, 1)
    assert names("cart.test.js", text) == ["Cart"]
    assert names("cart.test.js", long) == ["Cart", "Cart.adds v1 2 items", "Cart.is ok"]


def test_long_functions_are_opened() -> None:
    body = "  x();\n" * MAX_LINES
    text = f"function shop() {{\n  function open() {{}}\n{body}}}\n"
    assert names("a.js", text) == ["shop", "shop.open"]


@pytest.mark.parametrize("suffix", SUFFIXES)
@pytest.mark.parametrize(
    "text",
    ["", "\n\n", "}}}} ((( '", "é = 日本 \U0001d54f\n\nfunc", "(" * 5_000,
     "{" * 5_000 + "\n" + "}" * 5_000,
     "class A {" * 500, "a.b(" * 2_000, JAVASCRIPT, TYPESCRIPT, JAVA, GO, CPP],
)  # fmt: skip
def test_no_line_is_ever_lost(suffix: str, text: str) -> None:
    lines = text.split("\n")
    seen = {}
    for chunk in chunk_file(SourceFile(f"a{suffix}", text)):
        assert 1 <= chunk.start <= chunk.end <= len(lines)
        for number, line in enumerate(chunk.code.split("\n"), chunk.start):
            seen[number] = line
    for number, line in enumerate(lines, 1):
        assert not line.strip() or line.startswith(seen[number])


@pytest.mark.parametrize(
    "path",
    ["tests/a.py", "test_a.py", "a_test.py", "conftest.py", "src/__tests__/a.js", "a.test.ts",
     "a.spec.tsx", "src/test/java/A.java", "ShopTest.java", "ShopIT.java", "shop_test.go",
     "testdata/a.go", "shop_unittest.cc", "test-a/test_shop.c"],
)  # fmt: skip
def test_recognises_tests(path: str) -> None:
    assert is_test(path)


@pytest.mark.parametrize(
    "path",
    ["contest.py", "latest.js", "Latest.java", "testing.go", "attest/a.c", "a.ts", "UNIT.java"],
)
def test_other_files_are_not_tests(path: str) -> None:
    assert not is_test(path)


def test_a_blocked_parser_is_replaced_by_plain_text(monkeypatch, caplog) -> None:
    def blocked(name: str) -> None:
        raise ImportError("An Application Control policy has blocked this file")

    monkeypatch.setattr(languages.importlib, "import_module", blocked)
    languages._parser.cache_clear()
    (chunk,) = chunk_file(SourceFile("a.go", "package a\nfunc b() {}"))
    languages._parser.cache_clear()
    assert (chunk.kind, chunk.start, chunk.end) == ("file", 1, 2)
    assert "blocked" in caplog.text


def test_macros_do_not_hide_what_is_inside() -> None:
    text = "SHOP_NAMESPACE_BEGIN\nnamespace detail\n{\nint total() { return 1; }\n}\nEND\n"
    assert names("a.hpp", text) == ["total"]
    assert names("a.hpp", "class SHOP_NAMESPACE_BEGIN { int total() { return 1; } };") == ["total"]
