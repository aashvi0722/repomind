import time
from urllib.parse import unquote_plus

import pytest
import requests
from conftest import Reply, issue_data

from repomind.errors import RepoMindError
from repomind.issues import (
    API,
    MAX_BODY_CHARS,
    MAX_REPLY_BYTES,
    IssueId,
    fetch_discussion,
    fetch_issue,
    fetch_open_issues,
    fetch_project,
    parse_link,
)
from repomind.source import RepoId

ISSUE = IssueId(RepoId("me", "shop"), 7)


@pytest.mark.parametrize(
    "link",
    [
        "https://github.com/me/shop/issues/7",
        "http://www.github.com/me/shop/issues/7/",
        "github.com/me/shop/issues/7#issuecomment-1",
        "https://github.com/me/shop/issues/7?a=b",
        "me/shop/issues/7",
        "  me/shop#7 ",
    ],
)
def test_reads_links(link) -> None:
    assert IssueId.parse(link) == ISSUE


@pytest.mark.parametrize(
    "link",
    [
        "",
        "me/shop",
        "https://github.com/me/shop/pull/7",
        "https://github.com/me/shop/issues",
        "https://github.com/me/shop/issues/new",
        "https://evil.example/me/shop/issues/7",
        "https://github.com.evil.example/me/shop/issues/7",
        "https://github.com/../shop/issues/7",
        "https://github.com/me/../issues/7",
        "me/shop#7a",
        "me/shop#9999999999",
        "me/shop\n#7",
    ],
)
def test_refuses_other_links(link) -> None:
    with pytest.raises(RepoMindError):
        IssueId.parse(link)


def test_reads_an_issue(replies) -> None:
    replies.append(Reply(issue_data()))
    issue = fetch_issue(ISSUE)
    assert (issue.id, issue.title, issue.body) == (ISSUE, "Wrong discount", "The price is wrong.")
    assert (issue.is_open, issue.is_assigned) == (True, False)
    assert (issue.comments, issue.labels) == (2, ("bug",))
    (url, options), *_ = requests.get.sent
    assert url == "https://api.github.com/repos/me/shop/issues/7"
    assert "Authorization" not in options["headers"]


def test_the_text_is_cleaned(replies) -> None:
    replies.append(Reply(issue_data(body="<!-- Read the\nrules --> Real <!-- never closed")))
    assert fetch_issue(ISSUE).body == "Real"
    replies.append(Reply(issue_data(body=None)))
    assert fetch_issue(ISSUE).body == ""
    replies.append(Reply(issue_data(body="x" * (MAX_BODY_CHARS + 1))))
    assert len(fetch_issue(ISSUE).body) == MAX_BODY_CHARS


def test_follows_moved_issues_but_only_on_github(replies) -> None:
    moved = issue_data(repository_url=f"{API}/repos/me/store", number=9)
    replies += [Reply(status=301, Location=f"{API}/repositories/1/issues/9"), Reply(moved)]
    assert fetch_issue(ISSUE, "secret").id == IssueId(RepoId("me", "store"), 9)

    for target in (
        "https://evil.example/x",
        "https://api.github.com.evil.example/",
        "http://api.github.com/",
    ):
        requests.get.sent.clear()
        replies.append(Reply(status=302, Location=target))
        with pytest.raises(RepoMindError, match="could not be read"):
            fetch_issue(ISSUE, "secret")
        assert len(requests.get.sent) == 1


def test_endless_redirects_stop(replies) -> None:
    replies += [Reply(status=301, Location=f"{API}/x")] * 5
    with pytest.raises(RepoMindError, match="could not be read"):
        fetch_issue(ISSUE)


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (Reply({}, 404), "me/shop#7 was not found"),
        (Reply({}, 410), "was not found"),
        (Reply({}, 401), "refused the token"),
        (Reply({}, 429), "Try again in 60 min"),
        (Reply({}, 500), "status 500"),
        (Reply(issue_data(pull_request={})), "is a pull request"),
        (Reply(b"<html>"), "could not be read"),
        (Reply([1]), "could not be read"),
        (Reply({}), "could not be read"),
        (Reply(issue_data(labels=None)), "could not be read"),
        (Reply(b"x" * (MAX_REPLY_BYTES + 1)), "too long"),
        (requests.ConnectionError(), "Could not reach GitHub"),
        (requests.Timeout(), "Could not reach GitHub"),
    ],
)
def test_errors_are_explained(replies, reply, message) -> None:
    replies.append(reply)
    with pytest.raises(RepoMindError, match=message):
        fetch_issue(ISSUE)


def test_says_when_the_limit_ends(replies) -> None:
    replies.append(Reply({}, 403, X_RateLimit_Reset=str(int(time.time()) + 590)))
    with pytest.raises(RepoMindError, match="Try again in 10 min"):
        fetch_issue(ISSUE)


def test_the_token_is_sent_to_github(replies) -> None:
    replies.append(Reply(issue_data()))
    fetch_issue(ISSUE, "secret")
    assert requests.get.sent[0][1]["headers"]["Authorization"] == "Bearer secret"


def test_links_lead_to_issues_or_projects() -> None:
    assert parse_link("https://github.com/me/shop/issues/7") == ISSUE
    assert parse_link("me/shop#7") == ISSUE
    for link in ("me/shop", "https://github.com/me/shop/", "github.com/me/shop/tree/main/src"):
        assert parse_link(link) == ISSUE.repo
    for link in ("", "shop", "https://evil.example/me/shop"):
        with pytest.raises(RepoMindError, match="project or issue"):
            parse_link(link)


def pull(number: int, state: str = "open", merged: str | None = None, repo: str = "me/shop"):
    issue = {
        "number": number,
        "title": "Fix",
        "state": state,
        "html_url": "https://evil.example",
        "pull_request": {"merged_at": merged},
        "repository": {"full_name": repo},
    }
    return {"event": "cross-referenced", "source": {"issue": issue}}


def comment(login: str, body: str | None, role: str = "NONE"):
    return {
        "event": "commented",
        "user": {"login": login},
        "body": body,
        "author_association": role,
    }


def test_reads_a_discussion(replies) -> None:
    other_issue = {"event": "cross-referenced", "source": {"issue": {"number": 1}}}
    events = [
        {"event": "labeled"},
        comment("ana", " Same here <!-- hidden -->"),
        comment("boss", "x" * 9_000, "MEMBER"),
        comment("ci[bot]", "Passed"),
        comment("ben", None),
        comment("ghosted", "Hi") | {"user": None},
        pull(8),
        pull(8),
        pull(9, "closed", "2026-01-01"),
        pull(10, "closed"),
        pull(11, repo="you/fork"),
        other_issue,
    ]
    replies.append(Reply(events))
    found = fetch_discussion(ISSUE)
    assert [(c.author, c.is_maintainer, c.text[:9]) for c in found.comments] == [
        ("ana", False, "Same here"),
        ("boss", True, "xxxxxxxxx"),
        ("ghost", False, "Hi"),
    ]
    assert len(found.comments[1].text) == 2_000
    assert [(p.number, p.state) for p in found.pull_requests] == [
        (8, "open"),
        (9, "merged"),
        (10, "closed"),
    ]
    assert found.pull_requests[0].url == "https://github.com/me/shop/pull/8"


def test_lists_open_issues(replies) -> None:
    def item(number: int) -> dict[str, object]:
        return {"number": number, "title": "T", "labels": [{"name": "easy"}], "comments": 0}

    replies += [Reply({"items": [item(1)]}), Reply({"items": [item(2), item(1)]})]
    found = fetch_open_issues(ISSUE.repo, "secret")
    assert [(issue.number, issue.is_for_beginners) for issue in found] == [(1, True), (2, False)]
    urls = [unquote_plus(url) for url, _ in requests.get.sent]
    assert all("q=repo:me/shop is:issue is:open no:assignee" in url for url in urls)
    assert ["good first issue" in url for url in urls] == [True, False]


def test_reads_a_project(replies) -> None:
    replies.append(
        Reply({"full_name": "me/Shop", "stargazers_count": 1, "license": None, "homepage": None})
    )
    project = fetch_project(ISSUE.repo)
    assert project.repo == RepoId("me", "Shop")
    assert (project.description, project.homepage, project.license) == ("", "", "")
    replies.append(
        Reply(
            {
                "full_name": "me/shop",
                "stargazers_count": 1,
                "license": {"spdx_id": "NOASSERTION"},
                "homepage": "javascript:alert(1)",
            }
        )
    )
    project = fetch_project(ISSUE.repo)
    assert (project.homepage, project.license) == ("", "")


@pytest.mark.parametrize("fetch", [fetch_discussion, fetch_open_issues, fetch_project])
@pytest.mark.parametrize("data", [1, [1], {"items": [1]}, {"items": 1}, {"full_name": "x"}])
def test_strange_answers_are_errors(replies, fetch, data) -> None:
    replies.append(Reply(data))
    with pytest.raises(RepoMindError, match="could not be read"):
        fetch(ISSUE if fetch is fetch_discussion else ISSUE.repo)
