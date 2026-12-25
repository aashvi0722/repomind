"""The command line: repomind add, ask, find, list and remove."""

import argparse
import sys
from collections.abc import Sequence

from repomind.config import Settings
from repomind.errors import RepoMindError
from repomind.service import RepoMind
from repomind.source import RepoId


def main(args: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(args)
    try:
        _run(options, RepoMind(Settings.from_env()))
    except RepoMindError as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="repomind", description="Find your way around any repo.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in {
        "add": "download and index a repository, or update it",
        "find": "show the code that fits a question, without AI",
        "ask": "answer a question about a repository",
        "remove": "delete the index of a repository",
    }.items():
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("repo", help="such as psf/requests, or a GitHub link")
        if name in ("find", "ask"):
            command.add_argument("question")
        if name == "find":
            command.add_argument("--tests", action="store_true", help="search the tests instead")
    commands.add_parser("list", help="show all indexed repositories")
    return parser


def _run(options: argparse.Namespace, mind: RepoMind) -> None:
    if options.command == "list":
        for info in mind.indexes.all():
            print(f"{info.repo}  {info.commit[:7]}  {info.files} files  {info.created:%Y-%m-%d}")
        return
    repo = RepoId.parse(options.repo)
    match options.command:
        case "add":
            info = mind.add(repo)
            print(f"Indexed {info.chunks} pieces of code from {info.files} files in {repo}.")
        case "find":
            for chunk in mind.find(repo, options.question, tests=options.tests):
                print(f"{chunk.location}  {chunk.name}")
        case "ask":
            answer = mind.ask(repo, options.question)
            print(answer.text)
            if answer.sources:
                print("\nSources:")
            for chunk in answer.sources:
                print(f"  {chunk.location}  {chunk.name}")
        case "remove":
            print(f"Removed {repo}." if mind.indexes.remove(repo) else f"{repo} was not indexed.")
