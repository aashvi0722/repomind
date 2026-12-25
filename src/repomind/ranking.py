"""Decides which code an issue is most likely about.

Measured on real issues whose fix is known: see benchmarks/issues.py. Other rules were
tried, such as preferring files with several matches, and left out because they did not help.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum

from repomind.chunking import Chunk
from repomind.index import STOP_WORDS, IndexStore
from repomind.source import RepoId

CANDIDATES = 400
REPEATS = 5

# How much each clue counts, next to 1 for the title and 1 for the whole text.
NAMED = 0.3
TRACED = 0.5
DEEPER = 0.85  # The end of an error trace is closest to the problem.

MAX_TERMS = 3
MAX_LINES = 8

# Shared by nearly all code, so they explain nothing.
_PLAIN_TERMS = STOP_WORDS | {"class", "def", "false", "import", "none", "return", "self", "true"}
_URL = re.compile(r"https?://\S+")
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
_FRAME = re.compile(r'File "([^"\n]+)", line \d+, in (\w+)')
# Things that only code looks like: `name`, name(), a.name, some_name and someName.
_CODE = re.compile(r"`(\w+)|(\w+)\(|(\w+)(?=\.[A-Za-z_])|\.([A-Za-z_]\w*)|\b(\w*[^\W_]_[^\W_]\w*)")
_CAMEL_CASE = re.compile(r"\b(?:[A-Za-z]*[a-z][A-Z]|[A-Z]{2,}[a-z])\w*")


class Reason(StrEnum):
    TRACE = "trace"  # The function is part of an error trace in the issue.
    NAME = "name"  # The issue mentions the function.
    WORDS = "words"  # The issue and the code share rare words.


@dataclass(frozen=True)
class Place:
    chunk: Chunk
    reason: Reason
    terms: tuple[str, ...]  # Words that the issue and the code share, rarest first.
    lines: tuple[int, ...]  # Where those words are.


def rank(
    store: IndexStore, repo: RepoId, title: str, body: str, *, tests: bool = False, limit: int = 5
) -> list[Place]:
    text = f"{title}\n{body}"
    scores: defaultdict[Chunk, float] = defaultdict(float)
    # The title says what the issue is about, and the text has the details. Searching for
    # them separately finds far more than searching for everything at once.
    for part in (title, text):
        hits = store.search(repo, part, tests=tests, limit=CANDIDATES, repeats=REPEATS)
        for hit in hits:
            scores[hit.chunk] += hit.score / hits[0].score

    frames = _frames(text)
    names = code_names(text)
    mentioned = store.defined(repo, names | {name for _, name in frames}, tests=tests)
    shared_by = Counter(_last(name) for name in {(c.path, c.name) for c in mentioned})
    reasons: dict[Chunk, Reason] = {}
    for chunk in mentioned:
        name = chunk.name.rpartition(".")[2]
        if name in names:
            scores[chunk] += NAMED / shared_by[name] ** 0.5  # "get" could be anything.
            reasons[chunk] = Reason.NAME
        depth = next((d for d, frame in enumerate(frames) if _is_in(chunk, name, frame)), None)
        if depth is not None:
            scores[chunk] += TRACED * DEEPER**depth
            reasons[chunk] = Reason.TRACE

    best = _without_repeats(sorted(scores, key=lambda c: (-scores[c], c.path, c.start)))
    found = [chunk for chunk, _ in zip(best, range(limit), strict=False)]
    return _explain(store, repo, text, found, reasons)


def code_names(text: str) -> set[str]:
    """Find the words in a text that look like names from the code."""
    names = {name for match in _CODE.findall(text) for name in match if name}
    names.update(_CAMEL_CASE.findall(text))
    return {name for name in names if len(name) > 2}


def _frames(text: str) -> list[tuple[str, str]]:
    """Find the files and functions in error traces, starting with the deepest."""
    frames = [(path.replace("\\", "/"), name) for path, name in _FRAME.findall(text)]
    return frames[::-1]


def _is_in(chunk: Chunk, name: str, frame: tuple[str, str]) -> bool:
    # Installed packages have no "src" folder: site-packages/requests/api.py
    path = chunk.path.removeprefix("src/").removeprefix("lib/")
    return name == frame[1] and f"/{frame[0]}".endswith(f"/{path}")


def _last(definition: tuple[str, str]) -> str:
    return definition[1].rpartition(".")[2]


def _without_repeats(chunks: Iterable[Chunk]) -> Iterator[Chunk]:
    """Show only the best part of a function that was split because of its length."""
    seen: set[tuple[str, str]] = set()
    for chunk in chunks:
        if (chunk.path, chunk.name) not in seen:
            seen.add((chunk.path, chunk.name))
            yield chunk


def _explain(
    store: IndexStore, repo: RepoId, text: str, chunks: list[Chunk], reasons: dict[Chunk, Reason]
) -> list[Place]:
    written = _IDENTIFIER.findall(_URL.sub(" ", text))
    terms = {
        word.lower(): word
        for word in reversed(written)  # Keeps the first way it was written.
        if len(word) > 2 and word.lower() not in _PLAIN_TERMS
    }
    code = {chunk: [_terms(line) for line in chunk.code.split("\n")] for chunk in chunks}
    present = {term for lines in code.values() for line in lines for term in line} & terms.keys()
    frequency = store.frequency(repo, sorted(present))

    places = []
    for chunk, lines in code.items():
        shared = present & set().union(*lines)
        rarest = sorted(shared, key=lambda t: (frequency[t], -len(t), t))[:MAX_TERMS]
        matches = [(len(line.intersection(rarest)), n) for n, line in enumerate(lines, chunk.start)]
        best = sorted((-count, n) for count, n in matches if count)[:MAX_LINES]
        places.append(
            Place(
                chunk=chunk,
                reason=reasons.get(chunk, Reason.WORDS),
                terms=tuple(terms[term] for term in rarest),
                lines=tuple(sorted(n for _, n in best)),
            )
        )
    return places


def _terms(line: str) -> set[str]:
    return {word.lower() for word in _IDENTIFIER.findall(line)}
