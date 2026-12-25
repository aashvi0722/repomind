import ast
from pathlib import Path

import pytest
from conftest import SHOP

import repomind
from repomind.chunking import MAX_CHARS, MAX_LINES, Chunk, chunk_file
from repomind.source import SourceFile


def chunks(text: str, path: str = "a.py") -> list[Chunk]:
    return chunk_file(SourceFile(path, text))


def test_splits_at_functions_and_classes() -> None:
    found = [(c.kind, c.name, c.start, c.end) for c in chunks(SHOP)]
    assert found == [
        ("module", "a.py", 1, 3),
        ("function", "apply_discount", 6, 9),  # With its comment and decorator.
        ("class", "ShoppingCart", 12, 15),
        ("method", "ShoppingCart.add_item", 17, 18),
    ]


def test_finds_definitions_inside_blocks() -> None:
    text = """\
if fast:
    def a(): pass
elif slow:
    def b(): pass
try:
    class C:
        if x:
            async def d(self): pass
        class Inner:
            def e(self): pass
except ImportError:
    def f(): pass
match x:
    case 1:
        def g(): pass
"""
    names = [c.name for c in chunks(text) if c.kind in ("function", "method")]
    assert names == ["a", "b", "C.d", "C.Inner.e", "f", "g"]


@pytest.mark.parametrize("path", sorted(Path(repomind.__file__).parent.glob("*.py")), ids=str)
def test_every_line_is_found_exactly_once(path: Path) -> None:
    text = path.read_text("utf-8")
    lines = text.split("\n")
    covered: list[int] = []
    for c in chunks(text):
        assert c.code == "\n".join(lines[c.start - 1 : c.end])
        covered += range(c.start, c.end + 1)
    assert len(covered) == len(set(covered))
    assert {n for n, line in enumerate(lines, 1) if line.strip()} <= set(covered)


def test_code_directly_after_a_function() -> None:
    found = [(c.name, c.code) for c in chunks("def f(): pass\nx = 1\ndef g(): pass\ny = 2")]
    assert found[1] == ("a.py", "x = 1")
    assert found[3] == ("a.py", "y = 2")


def test_line_numbers_match_python() -> None:
    # Some characters look like line ends to str.splitlines, but not to Python.
    text = 'a = "\x0c \u2028 \x85"\n\x0c\ndef f():\n    pass\n'
    function = next(c for c in chunks(text) if c.name == "f")
    assert function.start == ast.parse(text).body[1].lineno == 3


@pytest.mark.parametrize("text", ["print 'python 2'\n", "x = '\0'\n", "(" * 3000])
def test_broken_files_can_still_be_searched(text: str) -> None:
    assert [c.kind for c in chunks(text)] == ["file"]


@pytest.mark.parametrize("text", ["", "\n\n", "   \n"])
def test_empty_files(text: str) -> None:
    assert chunks(text) == []


def test_long_code_is_split_without_gaps() -> None:
    body = "\n".join(f"    x{i} = {i}" for i in range(250))
    found = chunks(f"def long():\n{body}")
    assert [(c.start, c.end) for c in found] == [(1, 100), (101, 200), (201, 251)]
    assert {c.name for c in found} == {"long"}
    wide = chunks("\n".join(["a = '" + "x" * 2000 + "'"] * 5) + "\nb = '" + "y" * 99_999 + "'")
    assert all(len(c.code) <= MAX_CHARS and c.end - c.start < MAX_LINES for c in wide)
    assert wide[-1].end == 6


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/x.py", True), ("pkg/test/x.py", True), ("test_x.py", True), ("x_test.py", True),
        ("conftest.py", True), ("src/testing.py", False), ("latest/x.py", False),
        ("contest.py", False),
    ],
)  # fmt: skip
def test_recognises_tests(path: str, expected: bool) -> None:
    assert Chunk(path, "", "", 1, 1, "").is_test is expected
