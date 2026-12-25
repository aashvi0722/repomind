"""Reads issues from GitHub. This works without an account."""

import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any

import requests

from repomind.errors import RepoMindError
from repomind.source import RepoId

API = "https://api.github.com"
MAX_REPLY_BYTES = 2_000_000
MAX_BODY_CHARS = 20_000
MAX_REDIRECTS = 2
UNREADABLE = "GitHub sent an answer that could not be read."

_LINK = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:github\.com/)?"
    r"(?P<repo>[^/\s]+/[^/\s#]+)(?:/issues/|#)(?P<number>[0-9]{1,9})(?:[/?#].*)?$"
)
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


def fetch_issue(id: IssueId, token: str = "") -> Issue:
    data = _get(f"{API}/repos/{id.repo}/issues/{id.number}", id, token)
    if "pull_request" in data:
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
    except (LookupError, TypeError, ValueError, AttributeError):
        raise RepoMindError(UNREADABLE) from None


def _get(url: str, id: IssueId, token: str) -> dict[str, Any]:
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
                    raise RepoMindError(_explain(response, id))
    except requests.RequestException:
        raise RepoMindError("Could not reach GitHub. Check your internet connection.") from None
    raise RepoMindError(UNREADABLE)


def _read(response: requests.Response) -> dict[str, Any]:
    content = b""
    for part in response.iter_content(65_536):
        content += part
        if len(content) > MAX_REPLY_BYTES:
            raise RepoMindError("This issue is too long to read.")
    try:
        data = json.loads(content)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise RepoMindError(UNREADABLE)
    return data


def _explain(response: requests.Response, id: IssueId) -> str:
    match response.status_code:
        case 401:
            return "GitHub refused the token in REPOMIND_GITHUB_TOKEN."
        case 403 | 429:
            reset = response.headers.get("X-RateLimit-Reset", "")
            seconds = int(reset) - time.time() if reset.isdigit() else 3600
            minutes = max(1, math.ceil(seconds / 60))
            return (
                "GitHub allows 60 issues an hour without an account, and they are used up. "
                f"Try again in {minutes} min, or set REPOMIND_GITHUB_TOKEN."
            )
        case 404 | 410:
            return f"{id} was not found. It may be private, deleted, or a typing mistake."
        case status:
            return f"GitHub answered with an error (status {status}). Please try again later."
