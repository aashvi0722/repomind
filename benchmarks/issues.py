"""Measures how often RepoMind finds the code that an issue is about.

    python benchmarks/issues.py [--set fixes] [--every 3] [--minimum 0.4] [--misses]

Both sets hold real bugs, and the functions that the project's own fix changed. Every bug is
searched in the code as it was before that fix.

issues.json: 81 GitHub issues from 12 Python projects. They are part of SWE-bench Lite
(https://github.com/SWE-bench/SWE-bench, MIT license), and were not used to choose the rules in
ranking.py.

fixes.json: bugs from projects in other languages, described by the commit that fixed them.
Commits that name one of the changed functions were left out, because that would be too easy.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from repomind.config import Settings
from repomind.issues import Issue, IssueId
from repomind.service import RepoMind
from repomind.source import RepoId


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure how well issues lead to their code.")
    parser.add_argument("--set", choices=("issues", "fixes"), default="issues")
    parser.add_argument("--every", type=int, default=1, help="only use every nth bug")
    parser.add_argument("--minimum", type=float, default=0.0, help="fail below this share")
    parser.add_argument("--misses", action="store_true", help="show the bugs that failed")
    options = parser.parse_args()

    entries = json.loads(Path(__file__).with_name(f"{options.set}.json").read_text("utf-8"))[
        :: options.every
    ]
    first = function = file = 0
    for entry in entries:
        repo = RepoId.parse(entry["repo"])
        issue = Issue(IssueId(repo, 0), entry["title"], entry["body"], True, False, 0)
        # Removes each project again, because all of them together need several gigabytes.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            mind = RepoMind(Settings(data_dir=Path(folder)))
            guide = mind.guide(issue, mind.add(repo, entry["commit"]))
        found = [f"{place.chunk.path}::{place.chunk.name}" for place in guide.results.places]
        files = {answer.partition("::")[0] for answer in entry["answers"]}
        first += bool(found) and found[0] in entry["answers"]
        hit = not set(found).isdisjoint(entry["answers"])
        function += hit
        file += any(place.chunk.path in files for place in guide.results.places)
        if options.misses and not hit:
            print(f"missed {entry['id']}: {issue.title}\n  got {', '.join(found)}")

    total = len(entries)
    print(f"bugs:                         {total}")
    print(f"right function first:         {first / total:.0%}")
    print(f"right function in the first 5: {function / total:.0%}")
    print(f"right file in the first 5:    {file / total:.0%}")
    return 0 if function / total >= options.minimum else 1


if __name__ == "__main__":
    sys.exit(main())
