"""Everything that names the version has to agree, or the install command would not work."""

import re
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from repomind.cli import main

ROOT = Path(__file__).parents[1]


def test_shows_its_version(capsys) -> None:
    with pytest.raises(SystemExit) as end:
        main(["--version"])
    assert end.value.code == 0
    assert capsys.readouterr().out == f"RepoMind {version('repomind')}\n"


def test_readme_and_changelog_name_this_version() -> None:
    current = version("repomind")
    readme = (ROOT / "README.md").read_text("utf-8")
    links = re.findall(r"/download/v([\d.]+)/repomind-([\d.]+)-", readme)
    assert links and set(links) == {(current, current)}
    assert f"\n## {current}\n" in (ROOT / "CHANGELOG.md").read_text("utf-8")


def test_a_wrong_tag_stops_the_release() -> None:
    script = [sys.executable, str(ROOT / "scripts" / "build_release.py"), "v0.0.1"]
    result = subprocess.run(script, capture_output=True, text=True)
    assert result.returncode == 1
    assert "The tag is v0.0.1" in result.stderr


def test_links_in_the_docs_exist() -> None:
    for name in ("README.md", "CONTRIBUTING.md"):
        text = (ROOT / name).read_text("utf-8")
        for link in re.findall(r"\]\((?!https?://)([^)#]+)\)", text):
            assert (ROOT / link).exists(), link
        for path in re.findall(r"(?:src|benchmarks|scripts)/[\w/]+\.(?:py|js)\b", text):
            assert (ROOT / path).exists(), path
