"""Checks what an AI says against the code it was given.

Small models do not cite their sources reliably. So every name in an answer is looked up here:
it either leads to a line that really exists, or is reported as unknown.
"""

import keyword
import re
from collections.abc import Sequence
from dataclasses import dataclass

from repomind.chunking import Chunk
from repomind.index import IndexStore
from repomind.languages import KEYWORDS
from repomind.ranking import code_names
from repomind.source import RepoId

MAX_NAMES = 40

_BLOCK = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_INLINE = re.compile(r"`([^`\n]+)`")
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
_LINE = re.compile(r"\blines? (\d{1,7})\b", re.IGNORECASE)


@dataclass(frozen=True)
class Mention:
    """Something in an answer that leads to a line of code."""

    text: str
    line: int
    chunk: Chunk


@dataclass(frozen=True)
class Check:
    mentions: tuple[Mention, ...] = ()
    unknown: tuple[str, ...] = ()  # Names that are nowhere in the project.


def check(
    store: IndexStore, repo: RepoId, answer: str, sources: Sequence[Chunk], known: str = ""
) -> Check:
    """Look up the names in an answer. "known" is text that may contain other names."""
    names = _names(answer)
    mentions = [m for name in names if (m := _find_name(name, sources))]
    mentions += [m for match in _LINE.finditer(answer) if (m := _find_line(match, sources))]
    found = {mention.text for mention in mentions} | set(_IDENTIFIER.findall(known))
    missing = [name for name in names if name not in found]
    frequency = store.frequency(repo, missing)
    return Check(
        mentions=tuple({mention.text: mention for mention in mentions}.values()),
        unknown=tuple(name for name in missing if not frequency[name]),
    )


def _names(answer: str) -> list[str]:
    """Find names from the code, in the order of the answer."""
    prose = _BLOCK.sub(" ", answer)  # Longer code is usually an example.
    marked = {n for part in _INLINE.findall(prose) for n in _IDENTIFIER.findall(part)}
    wanted = {
        n
        for n in marked | code_names(prose)
        if len(n) > 2 and n not in KEYWORDS and not keyword.iskeyword(n)
    }
    in_order = dict.fromkeys(name for name in _IDENTIFIER.findall(prose) if name in wanted)
    return list(in_order)[:MAX_NAMES]


def _find_name(name: str, sources: Sequence[Chunk]) -> Mention | None:
    """Prefer the place where something is defined over places that use it."""
    word = re.escape(name)
    defining = [chunk for chunk in sources if chunk.name.rpartition(".")[2] == name]
    not_a_comment = r"^(?!\s*(?:#|//|/?\*))"
    for pattern, chunks in (
        (rf"{not_a_comment}.*\b{word}\b", defining),
        (rf"{not_a_comment}.*\b{word}\s*(?::[^=]*)?:?=[^=]", sources),
        (rf"\b{word}\b", sources),
    ):
        search = re.compile(pattern)
        for chunk in chunks:
            for number, line in enumerate(chunk.code.split("\n"), chunk.start):
                if search.search(line):
                    return Mention(name, number, chunk)
    return None


def _find_line(match: re.Match[str], sources: Sequence[Chunk]) -> Mention | None:
    """A line number alone is only useful if it can be meant in just one file."""
    number = int(match[1])
    chunks = [chunk for chunk in sources if chunk.start <= number <= chunk.end]
    return Mention(match[0], number, chunks[0]) if len(chunks) == 1 else None
