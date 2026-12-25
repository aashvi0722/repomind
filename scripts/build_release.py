"""Builds the package for a release, with its checksums and notes.

    python scripts/build_release.py v1.0.0

Stops if the tag, the package, the changelog and the README do not name the same version.
"""

import hashlib
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(tag: str) -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    if tag != f"v{version}":
        sys.exit(f"The tag is {tag}, but pyproject.toml has version {version}.")
    if f"/download/{tag}/repomind-{version}-" not in (ROOT / "README.md").read_text("utf-8"):
        sys.exit(f"The install command in README.md does not use version {version}.")
    changes = changes_of(version, (ROOT / "CHANGELOG.md").read_text("utf-8"))

    dist = ROOT / "dist"
    shutil.rmtree(dist, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "build", "--outdir", dist, ROOT], check=True)
    files = sorted(dist.iterdir())
    sums = "".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in files)
    (dist / "SHA256SUMS").write_text(sums, "utf-8", newline="\n")

    link = f"https://github.com/aashvi0722/repomind/releases/download/{tag}/{files[0].name}"
    notes = (
        f"{changes}\n\n## Install\n\n```sh\npython -m pip install {link}\npython -m repomind\n```\n"
    )
    (ROOT / "release-notes.md").write_text(notes, "utf-8", newline="\n")
    print(notes)


def changes_of(version: str, changelog: str) -> str:
    """Return the part of the changelog that is about one version."""
    match = re.search(rf"^## {re.escape(version)}\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    if not match or not match[1].strip():
        sys.exit(f"CHANGELOG.md says nothing about version {version}.")
    return match[1].strip()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
