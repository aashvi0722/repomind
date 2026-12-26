"""The command line. Without a command, it opens the web page."""

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import version

from repomind.config import Settings
from repomind.errors import RepoMindError
from repomind.issues import IssueId, fetch_open_issues
from repomind.ranking import Place
from repomind.server import PORT, serve
from repomind.service import Answer, Guide, Overview, RepoMind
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
    parser = argparse.ArgumentParser(
        prog="repomind", description="Find the code behind a GitHub issue."
    )
    parser.add_argument("--version", action="version", version=f"RepoMind {version('repomind')}")
    commands = parser.add_subparsers(dest="command")
    parser.set_defaults(command="open", port=PORT, no_browser=False)
    page = commands.add_parser("open", help="open the web page (default)")
    page.add_argument("--port", type=_port, default=PORT)
    page.add_argument("--no-browser", action="store_true", help="only print the address")
    issue = commands.add_parser("issue", help="show the code that a GitHub issue is about")
    issue.add_argument("link", help="such as psf/requests#3829, or a GitHub link")
    for name, text in {
        "about": "show what a project is, and how it is organised",
        "issues": "list open issues that nobody is assigned to",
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


def _port(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError("must be a number from 1 to 65535")
    return int(text)


def _run(options: argparse.Namespace, mind: RepoMind) -> None:
    if options.command == "open":
        serve(mind, options.port, browser=not options.no_browser)
        return
    if options.command == "issue":
        for step in mind.open_issue(IssueId.parse(options.link)):
            if isinstance(step, Guide):
                _print_guide(step)
            else:
                print(f"{step}...", file=sys.stderr)
        return
    if options.command == "about":
        for found in mind.open_project(RepoId.parse(options.repo)):
            if isinstance(found, Overview):
                _print_overview(found)
            else:
                print(f"{found}...", file=sys.stderr)
        return
    if options.command == "issues":
        for issue in fetch_open_issues(RepoId.parse(options.repo), mind.settings.github_token):
            mark = "  (good for beginners)" if issue.is_for_beginners else ""
            print(f"#{issue.number}  {issue.title}{mark}")
        return
    if options.command == "list":
        for info in mind.indexes.all():
            print(f"{info.repo}  {info.commit[:7]}  {info.files} files  {info.created:%Y-%m-%d}")
        return
    repo = RepoId.parse(options.repo)
    if options.command in ("find", "ask") and not mind.indexes.get(repo):
        print(f"Downloading {repo} and reading its code...", file=sys.stderr)
        mind.add(repo)
    match options.command:
        case "add":
            info = mind.add(repo)
            print(f"Indexed {info.chunks} pieces of code from {info.files} files in {repo}.")
        case "find":
            for chunk in mind.find(repo, options.question, tests=options.tests):
                print(f"{chunk.location}  {chunk.name}")
        case "ask":
            for part in mind.ask(repo, options.question):
                if isinstance(part, str):
                    print(part, end="", flush=True)
                else:
                    _print_sources(part)
        case "remove":
            print(f"Removed {repo}." if mind.indexes.remove(repo) else f"{repo} was not indexed.")


def _print_guide(guide: Guide) -> None:
    print(f"\n{guide.issue.title}\n{guide.issue.id.url}\n")
    _print_places("Likely places, best first:", guide.results.places)
    _print_places("Tests to look at:", guide.results.tests)
    for pull in guide.discussion.pull_requests:
        print(f"Mentioned by pull request #{pull.number} ({pull.state}): {pull.title}")


def _print_places(heading: str, places: list[Place]) -> None:
    print(heading)
    for number, place in enumerate(places, start=1):
        print(f"  {number}. {place.chunk.location}  {place.chunk.name}")
    if not places:
        print("  none found")


def _print_sources(answer: Answer) -> None:
    print("\n")
    if answer.check.unknown:
        print(f"Not found in this project: {', '.join(answer.check.unknown)}\n")
    for mention in answer.check.mentions:
        print(f"  {mention.text}: {mention.chunk.path}:{mention.line}")
    if not answer.check.mentions:
        for chunk in answer.sources:
            print(f"  {chunk.location}  {chunk.name}")


def _print_overview(overview: Overview) -> None:
    project = overview.project
    print(f"\n{overview.info.repo}: {project.description if project else ''}\n")
    for heading, counts in (("Languages", overview.languages), ("Folders", overview.folders)):
        print(f"{heading}, with their number of files:")
        for name, count in counts:
            print(f"  {name}: {count}")
    if overview.documents.contributing_path:
        print(f"How to contribute: {overview.documents.contributing_path}")
