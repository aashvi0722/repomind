import time

import pytest
import requests
from conftest import Reply, issue_data

from repomind.errors import RepoMindError
from repomind.issues import API, MAX_BODY_CHARS, MAX_REPLY_BYTES, IssueId, fetch_issue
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
        (Reply([]), "could not be read"),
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
