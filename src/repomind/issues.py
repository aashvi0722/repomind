"""Reads issues and projects from GitHub. This works without an account."""

import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import requests

from repomind.errors import RepoMindError
from repomind.source import RepoId

API = "https://api.github.com"
MAX_REPLY_BYTES = 2_000_000
MAX_BODY_CHARS = 20_000
MAX_REDIRECTS = 2
MAX_COMMENT_CHARS = 2_000
MAX_LISTED = 20  # Open issues of each kind.
UNREADABLE = "GitHub sent an answer that could not be read."

_LINK = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:github\.com/)?"
    r"(?P<repo>[^/\s]+/[^/\s#]+)(?:/issues/|#)(?P<number>[0-9]{1,9})(?:[/?#].*)?$"
)
_STRANGE = (LookupError, TypeError, ValueError, AttributeError, RepoMindError)

_MAINTAINERS = ("OWNER", "MEMBER", "COLLABORATOR")
# Projects use different names for the same thing. A comma means "or".
_BEGINNER_LABELS = '"good first issue","good-first-issue","beginner","easy","help wanted"'

# Issue templates use these for instructions that readers never see.
_HIDDEN = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)


@dataclass(frozen=True)
class IssueId:
    repo: RepoId
    number: int

    @classmethod
    def parse(cls, text: str) -> "IssueId":
        """Accept a GitHub link, or just owner/name#123."""
        match = _LINK.match(text.strip())
        if not match:
            raise RepoMindError(
                "Enter a link to a GitHub issue, such as https://github.com/psf/requests/issues/3829"
            )
        return cls(RepoId.parse(match["repo"]), int(match["number"]))

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repo}/issues/{self.number}"

    def __str__(self) -> str:
        return f"{self.repo}#{self.number}"


@dataclass(frozen=True)
class Issue:
    id: IssueId
    title: str
    body: str
    is_open: bool
    is_assigned: bool
    comments: int
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comment:
    author: str
    is_maintainer: bool
    text: str


@dataclass(frozen=True)
class PullRequest:
    """A change that mentions an issue, so it may already fix it."""

    number: int
    title: str
    url: str
    state: str  # open, merged or closed


@dataclass(frozen=True)
class Discussion:
    comments: tuple[Comment, ...] = ()
    pull_requests: tuple[PullRequest, ...] = ()


@dataclass(frozen=True)
class OpenIssue:
    """An issue in a list, without its text."""

    number: int
    title: str
    comments: int
    labels: tuple[str, ...]
    is_for_beginners: bool


@dataclass(frozen=True)
class Project:
    """What GitHub knows about a repository."""

    repo: RepoId
    description: str
    homepage: str
    license: str
    stars: int
    topics: tuple[str, ...]
    is_archived: bool


def parse_link(text: str) -> IssueId | RepoId:
    """Accept a link to an issue or to a repository."""
    try:
        return IssueId.parse(text)
    except RepoMindError:
        try:
            return RepoId.parse(text)
        except RepoMindError:
            raise RepoMindError(
                "Enter a link to a GitHub project or issue, such as "
                "https://github.com/psf/requests or https://github.com/psf/requests/issues/3829"
            ) from None


def fetch_issue(id: IssueId, token: str = "") -> Issue:
    data = _get(f"{API}/repos/{id.repo}/issues/{id.number}", str(id), token)
    if isinstance(data, dict) and "pull_request" in data:
        raise RepoMindError(f"{id} is a pull request, not an issue.")
    try:
        # Different from the link if the issue has moved to another repository.
        repo = RepoId.parse(data["repository_url"].removeprefix(f"{API}/repos/"))
        return Issue(
            id=IssueId(repo, int(data["number"])),
            title=str(data["title"]).strip(),
            body=_HIDDEN.sub("", data["body"] or "").strip()[:MAX_BODY_CHARS],
            is_open=data["state"] == "open",
            is_assigned=bool(data["assignees"]),
            comments=int(data["comments"]),
            labels=tuple(str(label["name"]) for label in data["labels"]),
        )
    except _STRANGE:
        raise RepoMindError(UNREADABLE) from None


def fetch_discussion(id: IssueId, token: str = "") -> Discussion:
    """Read what people said, and which pull requests mention the issue."""
    url = f"{API}/repos/{id.repo}/issues/{id.number}/timeline?per_page=100"
    events = _get(url, str(id), token)
    comments, pulls = [], {}
    try:
        for event in events:
            if event.get("event") == "commented":
                text = _HIDDEN.sub("", event["body"] or "").strip()[:MAX_COMMENT_CHARS]
                author = (event.get("user") or {}).get("login") or "ghost"
                if text and not author.endswith("[bot]"):
                    role = event.get("author_association")
                    comments.append(Comment(author, role in _MAINTAINERS, text))
            elif event.get("event") == "cross-referenced":
                source = event["source"]["issue"]
                if "pull_request" in source and source["repository"]["full_name"] == str(id.repo):
                    merged = source["pull_request"].get("merged_at")
                    pull = PullRequest(
                        number=int(source["number"]),
                        title=str(source["title"]),
                        url=f"{id.repo.url}/pull/{int(source['number'])}",
                        state="merged" if merged else str(source["state"]),
                    )
                    pulls[pull.number] = pull
    except _STRANGE:
        raise RepoMindError(UNREADABLE) from None
    return Discussion(tuple(comments), tuple(pulls.values()))


def fetch_open_issues(repo: RepoId, token: str = "") -> list[OpenIssue]:
    """List issues that nobody is assigned to: the ones for beginners, then the newest."""
    found: dict[int, OpenIssue] = {}
    for labels in (f" label:{_BEGINNER_LABELS}", ""):
        query = f"repo:{repo} is:issue is:open no:assignee{labels}"
        url = f"{API}/search/issues?{urlencode({'q': query, 'per_page': MAX_LISTED})}"
        try:
            for item in _get(url, str(repo), token)["items"]:
                issue = OpenIssue(
                    number=int(item["number"]),
                    title=str(item["title"]),
                    comments=int(item["comments"]),
                    labels=tuple(str(label["name"]) for label in item["labels"]),
                    is_for_beginners=bool(labels),
                )
                found.setdefault(issue.number, issue)
        except _STRANGE:
            raise RepoMindError(UNREADABLE) from None
    return list(found.values())


def fetch_project(repo: RepoId, token: str = "") -> Project:
    data = _get(f"{API}/repos/{repo}", str(repo), token)
    try:
        license = data.get("license") or {}
        name = license.get("spdx_id") or ""
        homepage = str(data.get("homepage") or "")
        return Project(
            repo=RepoId.parse(data["full_name"]),
            description=str(data.get("description") or ""),
            homepage=homepage if homepage.startswith("https://") else "",
            license="" if name == "NOASSERTION" else str(name),
            stars=int(data["stargazers_count"]),
            topics=tuple(map(str, data.get("topics") or ())),
            is_archived=bool(data.get("archived")),
        )
    except _STRANGE:
        raise RepoMindError(UNREADABLE) from None


def _get(url: str, subject: str, token: str) -> Any:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        for _ in range(MAX_REDIRECTS + 1):
            with requests.get(
                url, headers=headers, timeout=(5, 20), stream=True, allow_redirects=False
            ) as response:
                if response.is_redirect:  # The repository was renamed, or the issue moved.
                    url = response.headers["Location"]
                    if not url.startswith(f"{API}/"):  # The token goes nowhere else.
                        break
                elif response.status_code == requests.codes.ok:
                    return _read(response)
                else:
                    raise RepoMindError(_explain(response, subject))
    except requests.RequestException:
        raise RepoMindError("Could not reach GitHub. Check your internet connection.") from None
    raise RepoMindError(UNREADABLE)


def _read(response: requests.Response) -> Any:
    content = b""
    for part in response.iter_content(65_536):
        content += part
        if len(content) > MAX_REPLY_BYTES:
            raise RepoMindError("This issue is too long to read.")
    try:
        return json.loads(content)
    except ValueError:
        raise RepoMindError(UNREADABLE) from None


def _explain(response: requests.Response, subject: str) -> str:
    match response.status_code:
        case 401:
            return "GitHub refused the token in REPOMIND_GITHUB_TOKEN."
        case 403 | 429:
            reset = response.headers.get("X-RateLimit-Reset", "")
            seconds = int(reset) - time.time() if reset.isdigit() else 3600
            minutes = max(1, math.ceil(seconds / 60))
            return (
                "GitHub limits how much can be read without an account, and this is used up. "
                f"Try again in {minutes} min, or set REPOMIND_GITHUB_TOKEN."
            )
        case 404 | 410:
            return f"{subject} was not found. It may be private, deleted, or a typing mistake."
        case status:
            return f"GitHub answered with an error (status {status}). Please try again later."
