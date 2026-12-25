"""Downloads repositories and reads their source files.

A repository can contain anything, so nothing in it is ever run, and nothing
outside it can be reached through it.
"""

import os
import re
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from repomind.errors import RepoMindError

CLONE_SECONDS = 300
MAX_REPO_BYTES = 1_000_000_000
MAX_FILE_BYTES = 1_000_000  # Larger source files are almost always generated.
MAX_FILES = 20_000

# Other people's code, which would only get in the way of search results.
SKIPPED_DIRS = {".git", ".venv", "node_modules", "site-packages", "venv"}

_REPO = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:github\.com/)?"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/(?P<name>[A-Za-z0-9._-]{1,100}?)"
    r"(?:\.git)?(?:/.*|[?#].*)?$"
)


@dataclass(frozen=True)
class RepoId:
    """The name of a GitHub repository."""

    owner: str
    name: str

    @classmethod
    def parse(cls, text: str) -> "RepoId":
        """Accept a GitHub link, or just owner/name."""
        match = _REPO.match(text.strip())
        if not match or match["name"] in (".", "..") or match["owner"].lower() == "github.com":
            raise RepoMindError(
                "Enter a GitHub repository, such as https://github.com/psf/requests"
            )
        return cls(match["owner"], match["name"])

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}"

    def __str__(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True)
class SourceFile:
    path: str  # Relative to the repository, with forward slashes.
    text: str


@dataclass(frozen=True)
class Checkout:
    root: Path
    commit: str


@contextmanager
def download(repo: RepoId, ref: str = "HEAD") -> Iterator[Checkout]:
    """Download one version of a repository, and delete it again afterwards."""
    # Git marks its files as read-only, which can make deleting fail on Windows.
    with tempfile.TemporaryDirectory(prefix="repomind-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        _git(root, "init", "--quiet")
        _git(
            root,
            "fetch",
            "--quiet",
            "--depth=1",
            "--no-tags",
            repo.url,
            ref,
            failure=(
                f"Could not download {repo}. Check the name and your internet connection. "
                "Private repositories are not supported."
            ),
        )
        _git(root, "checkout", "--quiet", "--detach", "FETCH_HEAD")
        yield Checkout(root, _git(root, "rev-parse", "HEAD").strip())


def latest_commit(repo: RepoId) -> str:
    """Ask GitHub for the newest commit, without downloading anything."""
    with tempfile.TemporaryDirectory(prefix="repomind-") as folder:
        reply = _git(
            Path(folder), "ls-remote", "--quiet", repo.url, "HEAD",
            failure=f"Could not check {repo} for updates.",
        )  # fmt: skip
    return reply.partition("\t")[0].strip()


_SAFE_GIT = (
    "git",
    "-c", "protocol.allow=never",  # Only https, so no local files or commands.
    "-c", "protocol.https.allow=always",
    "-c", "core.symlinks=false",  # Links become plain text files.
    "-c", "core.hooksPath=/dev/null",
    "-c", "credential.helper=",  # Never use or ask for the user's GitHub login.
)  # fmt: skip


def _git(root: Path, *args: str, failure: str = "Could not unpack the repository.") -> str:
    env = os.environ | {
        "GCM_INTERACTIVE": "never",
        "GIT_LFS_SKIP_SMUDGE": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    with tempfile.TemporaryFile() as output:
        try:
            process = subprocess.Popen(  # noqa: S603 - a fixed command, without a shell
                [*_SAFE_GIT, *args], cwd=root, env=env, stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.DEVNULL,
            )  # fmt: skip
        except FileNotFoundError:
            raise RepoMindError("Git is not installed. Get it from https://git-scm.com") from None
        try:
            _wait(process, root)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        if process.returncode != 0:
            raise RepoMindError(failure)
        output.seek(0)
        return output.read().decode(errors="replace")


def _wait(process: "subprocess.Popen[bytes]", root: Path) -> None:
    """Wait for git, but not forever, and not until the disk is full."""
    deadline = time.monotonic() + CLONE_SECONDS
    while True:
        try:
            process.wait(timeout=1)
            return
        except subprocess.TimeoutExpired:
            if time.monotonic() > deadline:
                raise RepoMindError("Downloading the repository took too long.") from None
            if _size(root) > MAX_REPO_BYTES:
                raise RepoMindError("This repository is too large.") from None


def _size(root: Path) -> int:
    total = 0
    for folder, _, names in os.walk(root):
        for name in names:
            try:
                total += (Path(folder) / name).lstat().st_size
            except OSError:
                continue  # Git removes temporary files while this runs.
    return total


def read_files(root: Path, suffixes: tuple[str, ...]) -> list[SourceFile]:
    """Read all source files with one of the suffixes, in a stable order."""
    files: list[SourceFile] = []
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(d for d in folders if d not in SKIPPED_DIRS)
        for name in sorted(names):
            path = Path(folder) / name
            if not name.endswith(suffixes) or path.is_symlink():
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            if len(files) == MAX_FILES:
                raise RepoMindError(f"This repository has more than {MAX_FILES} source files.")
            text = path.read_bytes().decode("utf-8-sig", errors="replace")
            # Python and editors only count these as line ends.
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            files.append(SourceFile(path.relative_to(root).as_posix(), text))
    return files
