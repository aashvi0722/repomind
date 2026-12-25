"""Splits source files into pieces that make sense on their own.

Every line of code that is not blank ends up in a chunk, so nothing is invisible to
the search. Functions stay whole, and classes are split into their methods.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from repomind.languages import MAX_LINES, Definition, definitions, is_test
from repomind.source import SourceFile

# Longer pieces are split, because they would not fit into a prompt.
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
        return is_test(self.path)


def chunk_files(files: Iterable[SourceFile]) -> list[Chunk]:
    return [chunk for file in files for chunk in chunk_file(file)]


def chunk_file(file: SourceFile) -> list[Chunk]:
    lines = file.text.split("\n")
    found = definitions(file.path, file.text)
    kind = "file" if found is None else "module"
    whole = Definition(file.path, kind, 1, len(lines), found or ())
    chunks = [
        Chunk(file.path, name, kind, start, end, "\n".join(lines[start - 1 : end])[:MAX_CHARS])
        for name, kind, first, last in _pieces(whole, lines)
        for start, end in _split(lines, first, last)
    ]
    return sorted(chunks, key=lambda c: c.start)


def _pieces(scope: Definition, lines: list[str]) -> Iterator[tuple[str, str, int, int]]:
    """Yield the lines between the inner definitions, then the inner definitions themselves."""
    position = scope.start
    for inner in scope.inner:
        yield from _between(scope, lines, position, inner.start - 1)
        yield from _pieces(inner, lines)
        position = max(position, inner.end + 1)
    yield from _between(scope, lines, position, scope.end)


def _between(
    scope: Definition, lines: list[str], start: int, end: int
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
