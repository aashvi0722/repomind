import socket

import pytest
import requests
from conftest import SHOP, Reply

from repomind.cli import main
from repomind.errors import RepoMindError
from repomind.server import serve
from repomind.service import RepoMind


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("REPOMIND_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("REPOMIND_AI_URL", "http://127.0.0.1:1/v1")


def test_command_line(github, capsys) -> None:
    github({"shop.py": SHOP, "test_shop.py": "def test_discount(): pass"})
    assert main(["add", "me/shop"]) == 0
    assert main(["find", "me/shop", "discount"]) == 0
    assert main(["find", "me/shop", "discount", "--tests"]) == 0
    assert main(["list"]) == 0
    assert main(["remove", "me/shop"]) == 0
    out = capsys.readouterr().out
    assert "Indexed 5 pieces of code from 2 files" in out
    assert "shop.py:6-9  apply_discount" in out
    assert "test_shop.py:1-1  test_discount" in out


def test_command_line_answers(github, capsys, monkeypatch) -> None:
    text = "Because of `MAX_DISCOUNT` and `made_up`."
    monkeypatch.setattr("repomind.ai.ChatModel.answer", lambda *_: iter([text[:9], text[9:]]))
    github({"shop.py": SHOP})
    main(["add", "me/shop"])
    assert main(["ask", "me/shop", "discount"]) == 0
    out = capsys.readouterr().out
    assert f"{text}\n\nNot found in this project: made_up\n\n  MAX_DISCOUNT: shop.py:" in out


def test_command_line_errors_are_short(capsys) -> None:
    assert main(["find", "https://example.com/me/shop", "discount"]) == 1
    error = capsys.readouterr().err
    assert error.count("\n") == 1 and "Traceback" not in error


def test_command_line_shows_an_issue(github, github_issue, capsys) -> None:
    github({"shop.py": SHOP})
    github_issue(title="Wrong discount")
    assert main(["issue", "https://github.com/me/shop/issues/7"]) == 0
    out, err = capsys.readouterr()
    assert "Wrong discount\nhttps://github.com/me/shop/issues/7" in out
    assert "1. shop.py:6-9  apply_discount" in out
    assert "Tests to look at:\n  none found" in out
    assert "Reading issue #7 and its discussion..." in err


def test_opens_the_page_without_a_command(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        "repomind.cli.serve", lambda _, port, browser: calls.append((port, browser))
    )
    assert main([]) == 0
    assert main(["open", "--port", "9000", "--no-browser"]) == 0
    assert calls == [(8321, True), (9000, False)]


@pytest.mark.parametrize("port", ["0", "70000", "http"])
def test_refuses_impossible_ports(port) -> None:
    with pytest.raises(SystemExit):
        main(["open", "--port", port])


def test_a_used_port_is_explained(settings) -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        with pytest.raises(RepoMindError, match="is in use"):
            serve(RepoMind(settings), other.getsockname()[1], browser=False)


def test_downloads_a_project_when_it_is_needed(github, capsys) -> None:
    github({"shop.py": SHOP})
    assert main(["find", "me/shop", "discount"]) == 0
    first = capsys.readouterr()
    assert "apply_discount" in first.out and "Downloading me/shop" in first.err
    assert main(["find", "me/shop", "discount"]) == 0
    assert capsys.readouterr() == (first.out, "")


def test_command_line_shows_a_project(github, replies, capsys) -> None:
    github({"src/shop.py": SHOP, "CONTRIBUTING.md": "Hi"})
    replies.append(requests.ConnectionError())
    assert main(["about", "me/shop"]) == 0
    out = capsys.readouterr().out
    assert "Python: 1\n" in out and "src: 1\n" in out and "CONTRIBUTING.md" in out


def test_command_line_lists_issues(replies, capsys) -> None:
    item = {"number": 3, "title": "Help", "labels": [], "comments": 0}
    replies += [Reply({"items": [item]}), Reply({"items": [item | {"number": 4}]})]
    assert main(["issues", "me/shop"]) == 0
    assert capsys.readouterr().out == "#3  Help  (good for beginners)\n#4  Help\n"
