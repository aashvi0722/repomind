"""A saved search index for one repository, in a single SQLite file.

SQLite comes with Python, and its full-text search ranks results with BM25. An
index is written to a new file that then replaces the old one, so readers never
see a half-finished index.
"""

import os
import re
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from pathlib import Path

from repomind.chunking import Chunk
from repomind.errors import RepoMindError
from repomind.source import Documents, RepoId

# Changing how chunks are stored or split needs a new number.
FORMAT = 3

NO_DOCUMENTS = Documents()

MAX_WORDS = 200  # In one search. More only makes it slower.

_SCHEMA = f"""
PRAGMA user_version = {FORMAT};
CREATE TABLE info (repo TEXT, commit_id TEXT, created TEXT, files INTEGER, chunks INTEGER);
CREATE TABLE documents (readme TEXT, contributing TEXT, contributing_path TEXT);
CREATE TABLE chunks (
    id INTEGER PRIMARY KEY, path TEXT, name TEXT, kind TEXT, start INTEGER, "end" INTEGER,
    code TEXT, is_test INTEGER
);
CREATE VIRTUAL TABLE words USING fts5 (name, path, code, content='', tokenize='porter unicode61');
"""

# How much a word counts in the name, the path and the code.
_WEIGHTS = "4.0, 2.0, 1.0"

_WORD = re.compile(r"[^\W_]+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

# Words in questions that say nothing about the code.
STOP_WORDS = frozenset(
    "a about an and any are as at be been by can could do does doing done for from get gets had "
    "has have how i if in into is it its me my no not of on or our should so some than that the "
    "their them then there these they this those to use used uses using was we were what when "
    "where which who why will with would you your".split()
)


@dataclass(frozen=True)
class RepoInfo:
    repo: RepoId
    commit: str
    created: datetime
    files: int
    chunks: int


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float  # Higher is better. Only comparable within one search.


def words(text: str) -> list[str]:
    """Split into words, so that "HTTPAdapter" and "max_retries" match plain English."""
    found: list[str] = []
    for word in _WORD.findall(text):
        parts = _CAMEL.findall(word) if word.isascii() else []
        found += [word, *parts] if len(parts) > 1 else [word]
    return [word.lower() for word in found]


class IndexStore:
    """All saved indexes."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _path(self, repo: RepoId) -> Path:
        # GitHub ignores upper and lower case, and owners cannot contain an underscore.
        return self._folder / f"{repo.owner}_{repo.name}.db".lower()

    def save(
        self,
        repo: RepoId,
        commit: str,
        files: int,
        chunks: Iterable[Chunk],
        documents: Documents = NO_DOCUMENTS,
    ) -> RepoInfo:
        self._folder.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self._folder, suffix=".tmp")
        os.close(handle)
        temporary = Path(name)
        try:
            with closing(sqlite3.connect(temporary)) as db:
                db.execute("PRAGMA journal_mode = OFF")  # The file is thrown away on failure.
                db.executescript(_SCHEMA)
                count = _write(db, chunks)
                created = datetime.now(UTC).replace(microsecond=0)
                info = RepoInfo(repo, commit, created, files, count)
                db.execute(
                    "INSERT INTO info VALUES (?, ?, ?, ?, ?)",
                    (str(repo), commit, created.isoformat(), files, count),
                )
                db.execute("INSERT INTO documents VALUES (?, ?, ?)", astuple(documents))
                db.commit()
            temporary.replace(self._path(repo))
        finally:
            temporary.unlink(missing_ok=True)
        return info

    def get(self, repo: RepoId) -> RepoInfo | None:
        path = self._path(repo)
        return _read_info(path) if path.exists() else None

    def all(self) -> list[RepoInfo]:
        found = [_read_info(path) for path in sorted(self._folder.glob("*.db"))]
        return [info for info in found if info]

    def remove(self, repo: RepoId) -> bool:
        path = self._path(repo)
        existed = path.exists()
        path.unlink(missing_ok=True)
        return existed

    def search(
        self, repo: RepoId, text: str, *, tests: bool = False, limit: int = 8, repeats: int = 1
    ) -> list[Hit]:
        """Find code, or tests. They are never mixed, because tests repeat the words of
        the code they check, and would push it out of the results.

        A word that the text repeats counts up to "repeats" times."""
        query = _query(text, repeats)
        if not query:
            return []
        with self._read(repo) as db:
            rows = db.execute(
                f"""
                SELECT c.path, c.name, c.kind, c.start, c."end", c.code, -bm25(words, {_WEIGHTS})
                FROM words JOIN chunks c ON c.id = words.rowid
                WHERE words MATCH ? AND c.is_test = ?
                ORDER BY bm25(words, {_WEIGHTS}), c.id LIMIT ?
                """,  # noqa: S608 - the weights are constants
                (query, tests, limit),
            ).fetchall()
        return [Hit(Chunk(*row[:6]), row[6]) for row in rows]

    def defined(self, repo: RepoId, names: Collection[str], *, tests: bool = False) -> list[Chunk]:
        """Find functions and classes by their exact name, without the class around them."""
        with self._read(repo) as db:
            rows = db.execute("SELECT id, name FROM chunks WHERE is_test = ?", (tests,))
            ids = [id for id, name in rows if name.rpartition(".")[2] in names]
            return [_select(db, "id = ?", id)[0] for id in ids]

    def frequency(self, repo: RepoId, terms: Iterable[str]) -> dict[str, int]:
        """Count the pieces of code that contain each term. Few means that it says a lot."""
        with self._read(repo) as db:
            count = "SELECT count(*) FROM words WHERE words MATCH ?"
            return {
                term: db.execute(count, (f'"{" ".join(_WORD.findall(term))}"',)).fetchone()[0]
                for term in terms
            }

    def documents(self, repo: RepoId) -> Documents:
        with self._read(repo) as db:
            return Documents(*db.execute("SELECT * FROM documents").fetchone())

    def paths(self, repo: RepoId) -> list[str]:
        """List all files with code."""
        with self._read(repo) as db:
            return [path for (path,) in db.execute("SELECT DISTINCT path FROM chunks ORDER BY 1")]

    def at(self, repo: RepoId, path: str, line: int) -> Chunk | None:
        """Return the piece of code that contains a line."""
        with self._read(repo) as db:
            found = _select(db, 'path = ? AND start <= ? AND "end" >= ?', path, line, line)
        return found[0] if found else None

    def file(self, repo: RepoId, path: str) -> str | None:
        """Put a file together again. Every line that is not blank is in one of its pieces."""
        with self._read(repo) as db:
            pieces = _select(db, "path = ?", path)
        if not pieces:
            return None
        lines = [""] * max(piece.end for piece in pieces)
        for piece in pieces:
            for number, line in enumerate(piece.code.split("\n"), piece.start):
                lines[number - 1] = line
        return "\n".join(lines)

    @contextmanager
    def _read(self, repo: RepoId) -> Iterator[sqlite3.Connection]:
        if not self.get(repo):
            raise RepoMindError(f"{repo} has not been indexed yet.")
        with _open(self._path(repo)) as db:
            yield db


def _select(db: sqlite3.Connection, condition: str, *values: object) -> list[Chunk]:
    rows = db.execute(
        f'SELECT path, name, kind, start, "end", code FROM chunks WHERE {condition}',  # noqa: S608
        values,
    )
    return [Chunk(*row) for row in rows]


def _write(db: sqlite3.Connection, chunks: Iterable[Chunk]) -> int:
    count = 0
    for count, c in enumerate(chunks, start=1):
        db.execute(
            "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (count, c.path, c.name, c.kind, c.start, c.end, c.code, c.is_test),
        )
        db.execute(
            "INSERT INTO words (rowid, name, path, code) VALUES (?, ?, ?, ?)",
            (count, *(" ".join(words(text)) for text in (c.name, c.path, c.code))),
        )
    return count


def _query(text: str, repeats: int) -> str:
    """Build a search for any of the words. Quotes keep them from being read as commands."""
    counts = Counter(w for w in words(text) if w not in STOP_WORDS and len(w) > 1)
    return " OR ".join(
        f'"{word}"'
        for word, count in list(counts.items())[:MAX_WORDS]
        for _ in range(min(count, repeats))
    )


@contextmanager
def _open(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)) as db:
        yield db


def _read_info(path: Path) -> RepoInfo | None:
    """Return None for files that are damaged, or were written by another version."""
    try:
        with _open(path) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != FORMAT:
                return None
            repo, commit, created, files, chunks = db.execute("SELECT * FROM info").fetchone()
    except (sqlite3.Error, TypeError):
        return None
    return RepoInfo(RepoId.parse(repo), commit, datetime.fromisoformat(created), files, chunks)
