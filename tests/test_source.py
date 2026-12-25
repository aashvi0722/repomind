import sys
import tempfile

import pytest

from repomind import source
from repomind.errors import RepoMindError
from repomind.source import RepoId, download, read_files

REPO = RepoId("a", "b")


@pytest.mark.parametrize(
    "text",
    [
        "psf/requests",
        " https://github.com/psf/requests ",
        "http://www.github.com/psf/requests.git",
        "github.com/psf/requests/",
        "https://github.com/psf/requests/issues/42?tab=x#y",
    ],
)
def test_accepts_links(text: str) -> None:
    assert RepoId.parse(text).url == "https://github.com/psf/requests"


@pytest.mark.parametrize(
    "text",
    [
        "", "requests", "https://evil.com/a/b", "https://github.com.evil.com/a/b", "file:///etc/x",
        "/etc/passwd", "C:\\Users\\me", "--upload-pack=touch/x", "ext::sh -c id/x", "a/..", "a/.",
        "a b/c", "https://github.com/psf", "../a/b", "git@github.com:a/b", "a/b\nc",
    ],
)  # fmt: skip
def test_refuses_everything_else(text: str) -> None:
    with pytest.raises(RepoMindError, match="Enter a GitHub repository"):
        RepoId.parse(text)


def test_download_and_clean_up(github, monkeypatch, tmp_path) -> None:
    commit = github({"pkg/a.py": "x = 1\n"})
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work))
    with download(REPO) as checkout:
        assert checkout.commit == commit
        assert [f.path for f in read_files(checkout.root, (".py",))] == ["pkg/a.py"]
    assert list(work.iterdir()) == []


def test_failed_download_is_explained_and_cleaned_up(github, monkeypatch, tmp_path) -> None:
    github({"a.py": "x"})
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work))
    with pytest.raises(RepoMindError, match="Could not download a/b"), download(REPO, "missing"):
        pass
    assert list(work.iterdir()) == []


def test_local_folders_cannot_be_fetched(github, monkeypatch) -> None:
    real_options = source._SAFE_GIT
    github({"a.py": "x"})
    with download(REPO):  # Works while the tests allow it.
        pass
    monkeypatch.setattr(source, "_SAFE_GIT", real_options)
    with pytest.raises(RepoMindError, match="Could not download"), download(REPO):
        pass


def test_links_cannot_reach_outside_the_repository(github, tmp_path) -> None:
    secret = tmp_path / "secret.py"
    secret.write_text("PASSWORD = 1")
    origin = tmp_path / "origin"
    origin.mkdir()
    try:
        (origin / "link.py").symlink_to(secret)
    except OSError:
        pytest.skip("this computer does not allow links")
    (origin / "folder").symlink_to(tmp_path, target_is_directory=True)
    github.commit(origin)
    with download(REPO) as checkout:
        texts = [f.text for f in read_files(checkout.root, (".py",))]
    assert "PASSWORD" not in "".join(texts)
    # Also when the operating system creates real links.
    assert "PASSWORD" not in "".join(f.text for f in read_files(origin, (".py",)))


def test_slow_and_huge_downloads_stop(monkeypatch, tmp_path) -> None:
    slow = (sys.executable, "-c", "import time; time.sleep(30)")
    monkeypatch.setattr(source, "CLONE_SECONDS", 0)
    with source.subprocess.Popen(slow) as process:
        with pytest.raises(RepoMindError, match="too long"):
            source._wait(process, tmp_path)
        (tmp_path / "big").write_bytes(b"x" * 1000)
        monkeypatch.setattr(source, "CLONE_SECONDS", 99)
        monkeypatch.setattr(source, "MAX_REPO_BYTES", 100)
        with pytest.raises(RepoMindError, match="too large"):
            source._wait(process, tmp_path)
        process.kill()


def test_missing_git_is_explained(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(source, "_SAFE_GIT", ("no-such-program",))
    with pytest.raises(RepoMindError, match="Git is not installed"):
        source._git(tmp_path, "init")


def test_reads_only_useful_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(source, "MAX_FILE_BYTES", 20)
    for name, data in {
        "b.py": b"\xef\xbb\xbfx = 1\r\ny = 2\r",
        "a/bad.py": b"\xff\xfe",
        "build/kept.py": b"z",
        "huge.py": b"x" * 21,
        "notes.txt": b"no",
        "node_modules/m.py": b"no",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    files = {f.path: f.text for f in read_files(tmp_path, (".py",))}
    assert files == {"a/bad.py": "\ufffd\ufffd", "b.py": "x = 1\ny = 2\n", "build/kept.py": "z"}
    monkeypatch.setattr(source, "MAX_FILES", 2)
    with pytest.raises(RepoMindError, match="more than 2"):
        read_files(tmp_path, (".py",))
