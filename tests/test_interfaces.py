import pytest
from conftest import SHOP
from streamlit.testing.v1 import AppTest

from repomind.app import without_images
from repomind.cli import main
from repomind.service import RepoMind
from repomind.source import RepoId


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("REPOMIND_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("REPOMIND_AI_URL", "http://127.0.0.1:1/v1")


def run_app() -> AppTest:
    app = AppTest.from_file("../src/repomind/app.py", default_timeout=30).run()
    assert not app.exception
    return app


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
    monkeypatch.setattr("repomind.ai.ChatModel.ask", lambda *_: "Because.")
    github({"shop.py": SHOP})
    main(["add", "me/shop"])
    assert main(["ask", "me/shop", "discount"]) == 0
    assert "Because.\n\nSources:\n  shop.py:6-9  apply_discount" in capsys.readouterr().out


def test_command_line_errors_are_short(capsys) -> None:
    assert main(["find", "me/shop", "discount"]) == 1
    assert capsys.readouterr().err == "me/shop has not been indexed yet.\n"


def test_page_without_repositories() -> None:
    assert "Add a GitHub repository" in run_app().info[0].value


def test_page_shows_errors_and_answers(github, monkeypatch) -> None:
    github({"shop.py": SHOP})
    app = run_app()
    app.text_input[0].input("nonsense")
    app.button[0].click().run()
    assert "Enter a GitHub repository" in app.error[0].value

    app.text_input[0].input("me/shop")
    app.button[0].click().run()
    assert not app.exception and app.subheader[0].value == "me/shop"
    app.chat_input[0].set_value("discount?").run()
    assert "Could not reach the AI" in app.error[0].value

    monkeypatch.setattr("repomind.ai.ChatModel.ask", lambda *_: "See ![x](http://evil/?code)")
    app.chat_input[0].set_value("discount?").run()
    assert not app.exception
    shown = [m.value for m in app.markdown]
    assert any("See" in text for text in shown) and not any("![" in text for text in shown)
    assert "shop.py:6-9  apply_discount" in [t.value for t in app.text]


def test_history_is_kept_per_repository(github, settings, monkeypatch) -> None:
    monkeypatch.setattr("repomind.ai.ChatModel.ask", lambda *_: "Because.")
    github({"shop.py": SHOP})
    for name in ("one", "two"):
        RepoMind(settings).add(RepoId("me", name))
    app = run_app()
    app.chat_input[0].set_value("discount?").run()
    app.radio[0].set_value("me/two").run()
    assert not app.chat_message
    app.radio[0].set_value("me/one").run()
    assert len(app.chat_message) == 2


def test_images_and_html_are_disabled() -> None:
    assert "![" not in without_images("![a](http://x) <img src=http://x>")
    assert "<" not in without_images("<img src=http://x>")
