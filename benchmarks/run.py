"""Measures how often the search finds the right code.

    python benchmarks/run.py [--minimum 0.7] [--misses]

Every question in questions.json lists the functions that answer it. The versions of
the repositories are fixed, so results can be compared over time.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from repomind.config import Settings
from repomind.service import RepoMind
from repomind.source import RepoId

TOP = 5


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure the quality of the search.")
    parser.add_argument("--minimum", type=float, default=0.0, help="fail below this share")
    parser.add_argument("--misses", action="store_true", help="show the questions that failed")
    options = parser.parse_args()

    ranks: list[int | None] = []
    with tempfile.TemporaryDirectory() as folder:
        mind = RepoMind(Settings(data_dir=Path(folder)))
        for entry in json.loads(Path(__file__).with_name("questions.json").read_text("utf-8")):
            repo = RepoId.parse(entry["repo"])
            mind.add(repo, entry["commit"])
            for item in entry["questions"]:
                found = [chunk.name for chunk in mind.find(repo, item["question"], limit=TOP)]
                rank = next((i for i, n in enumerate(found, 1) if n in item["answers"]), None)
                ranks.append(rank)
                if options.misses and rank is None:
                    print(f"missed: {item['question']}\n  got {', '.join(found)}")

    total = len(ranks)
    in_top = sum(rank is not None for rank in ranks) / total
    print(f"questions:                   {total}")
    print(f"right code in the first:     {ranks.count(1) / total:.0%}")
    print(f"right code in the first {TOP}:   {in_top:.0%}")
    print(f"mean reciprocal rank:        {sum(1 / r for r in ranks if r) / total:.2f}")
    return 0 if in_top >= options.minimum else 1


if __name__ == "__main__":
    sys.exit(main())
