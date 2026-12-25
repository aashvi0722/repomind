"""Splits source files into pieces that make sense on their own.

Every line of code that is not blank ends up in a chunk, so nothing is invisible to
the search. Functions stay whole, and classes are split into their methods.
"""

import ast
import warnings
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from repomind.source import SourceFile

SUFFIXES = (".py",)

# Longer pieces are split, because they would not fit into a prompt.
MAX_LINES = 100
MAX_CHARS = 5_000


@dataclass(frozen=True)
class Chunk:
    path: str
    name: str
    kind: str  # function, method, class, module or file
    start: int  # Line numbers start at 1, and end is included.
    end: int
    code: str

    @property
    def location(self) -> str:
        return f"{self.path}:{self.start}-{self.end}"

    @property
    def is_test(self) -> bool:
        *folders, name = self.path.split("/")
        return (
            not {"test", "tests"}.isdisjoint(folders)
            or name.startswith("test_")
            or name.endswith("_test.py")
            or name == "conftest.py"
        )


@dataclass(frozen=True)
class _Scope:
    """A stretch of lines that belongs to one function, class or module."""

    name: str
    kind: str
    start: int
    end: int
    inner: "tuple[_Scope, ...]" = ()


def chunk_files(files: Iterable[SourceFile]) -> list[Chunk]:
    return [chunk for file in files for chunk in chunk_file(file)]


def chunk_file(file: SourceFile) -> list[Chunk]:
    lines = file.text.split("\n")
    chunks = [
        Chunk(file.path, name, kind, start, end, "\n".join(lines[start - 1 : end])[:MAX_CHARS])
        for name, kind, first, last in _pieces(_outline(file, lines), lines)
        for start, end in _split(lines, first, last)
    ]
    return sorted(chunks, key=lambda c: c.start)


def _outline(file: SourceFile, lines: list[str]) -> _Scope:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # Such as odd escapes in the repository's code.
            tree = ast.parse(file.text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        # Python 2, templates and broken files can still be searched as text.
        return _Scope(file.path, "file", 1, len(lines))
    return _Scope(file.path, "module", 1, len(lines), tuple(_definitions(tree.body, lines, "")))


def _definitions(body: list[ast.stmt], lines: list[str], owner: str) -> Iterator[_Scope]:
    """Find functions and classes, also inside blocks such as "if" and "try"."""
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            kind = "method" if owner else "function"
            yield _Scope(owner + node.name, kind, _first_line(node, lines), _last_line(node))
        elif isinstance(node, ast.ClassDef):
            name = owner + node.name
            inner = tuple(_definitions(node.body, lines, f"{name}."))
            yield _Scope(name, "class", _first_line(node, lines), _last_line(node), inner)
        else:
            for field in ("body", "orelse", "finalbody"):
                yield from _definitions(getattr(node, field, []), lines, owner)
            for part in [*getattr(node, "handlers", []), *getattr(node, "cases", [])]:
                yield from _definitions(part.body, lines, owner)


def _first_line(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, lines: list[str]
) -> int:
    """Include decorators, and the comment directly above."""
    start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    while start > 1 and lines[start - 2].lstrip().startswith("#"):
        start -= 1
    return start


def _last_line(node: ast.stmt) -> int:
    return node.end_lineno or node.lineno


def _pieces(scope: _Scope, lines: list[str]) -> Iterator[tuple[str, str, int, int]]:
    """Yield the lines between the inner scopes, then the inner scopes themselves."""
    position = scope.start
    for inner in scope.inner:
        yield from _between(scope, lines, position, inner.start - 1)
        yield from _pieces(inner, lines)
        position = max(position, inner.end + 1)
    yield from _between(scope, lines, position, scope.end)


def _between(
    scope: _Scope, lines: list[str], start: int, end: int
) -> Iterator[tuple[str, str, int, int]]:
    while start <= end and not lines[start - 1].strip():
        start += 1
    while end >= start and not lines[end - 1].strip():
        end -= 1
    if start <= end:
        yield scope.name, scope.kind, start, end


def _split(lines: list[str], start: int, end: int) -> Iterator[tuple[int, int]]:
    size = 0
    for number in range(start, end + 1):
        length = len(lines[number - 1]) + 1
        if number > start and (number - start >= MAX_LINES or size + length > MAX_CHARS):
            yield start, number - 1
            start, size = number, 0
        size += length
    yield start, end
