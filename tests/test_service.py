from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import requests
from conftest import SHOP, FakeModel, Reply, ask, issue_data

from repomind.config import Settings
from repomind.errors import RepoMindError
from repomind.issues import IssueId
from repomind.service import (
    ANSWER_TOKENS,
    CHARS_PER_TOKEN,
    FOLLOW_UP,
    MAX_PIECES,
    NOTHING_FOUND,
    Exchange,
    RepoMind,
    _folders,
)
from repomind.source import RepoId

REPO = RepoId("me", "shop")


def test_from_repository_to_answer(settings: Settings, github) -> None:
    commit = github({"shop.py": SHOP, "README.md": "x"})
    model = FakeModel()
    mind = RepoMind(settings, model)
    info = mind.add(REPO)
    assert (info.commit, info.files, info.chunks) == (commit, 1, 4)
    answer = ask(mind, REPO, " How is a discount applied? ")
    assert answer.text == "An answer."
    assert answer.sources[0].location == "shop.py:6-9"
    prompt = model.asked[0][-1]["content"]
    assert prompt.startswith("### shop.py:6-9 (function apply_discount)")
    assert "\n\nQuestion: How is a discount applied?\n\nAnswer in" in prompt


def test_adding_again_updates(settings: Settings, github) -> None:
    mind = RepoMind(settings, FakeModel())
    github({"a.py": "def old(): pass"})
    mind.add(REPO)
    github({"a.py": "def new(): pass"})
    mind.add(REPO)
    assert mind.find(REPO, "old") == []
    assert [c.name for c in mind.find(REPO, "new")] == ["new"]


def test_repository_without_code(settings: Settings, github) -> None:
    github({"notes.md": "# Hi", "empty.py": "\n"})
    mind = RepoMind(settings, FakeModel())
    with pytest.raises(RepoMindError, match="no code in a language"):
        mind.add(REPO)
    assert mind.indexes.all() == []


def test_prompt_always_fits(settings: Settings, github) -> None:
    long = "\n".join(f"def discount_{i}():\n" + "    discount()\n" * 90 for i in range(20))
    github({"a.py": long})
    model = FakeModel()
    mind = RepoMind(settings, model)
    mind.add(REPO)
    answer = ask(mind, REPO, "discount " * 200)
    assert answer.sources
    assert model.size <= (model.context - ANSWER_TOKENS) * CHARS_PER_TOKEN


def test_does_not_ask_the_ai_without_code(settings: Settings, github) -> None:
    github({"a.py": "x = 1"})
    model = FakeModel()
    mind = RepoMind(settings, model)
    mind.add(REPO)
    assert ask(mind, REPO, "quantum physics").text == NOTHING_FOUND
    assert model.asked == []


@pytest.mark.parametrize(
    ("question", "message"), [("  ", "enter a question"), ("x" * 2001, "2000")]
)
def test_refuses_bad_questions(settings: Settings, question: str, message: str) -> None:
    with pytest.raises(RepoMindError, match=message):
        ask(RepoMind(settings, FakeModel()), REPO, question)


@pytest.mark.parametrize(
    "env",
    [{"REPOMIND_AI_URL": "localhost:11434"}, {"REPOMIND_AI_URL": "file:///x"},
     {"REPOMIND_AI_CONTEXT": "many"}, {"REPOMIND_AI_CONTEXT": "10"}],
)  # fmt: skip
def test_refuses_bad_settings(env: dict[str, str]) -> None:
    with pytest.raises(RepoMindError, match=next(iter(env))):
        Settings.from_env(env)


def test_settings_do_not_show_the_key() -> None:
    assert "gw_secret" not in repr(Settings.from_env({"REPOMIND_AI_KEY": "gw_secret"}))


class FixedNow(datetime):
    """A clock that is one minute ahead, so that the index is older than the question."""

    @classmethod
    def now(cls, tz=None) -> datetime:
        return datetime.now(tz) + timedelta(minutes=1)


def steps(mind: RepoMind) -> list[str]:
    return [step for step in mind.open_issue(IssueId(REPO, 7)) if isinstance(step, str)]


def test_a_recent_index_is_used_again(settings, github, github_issue, monkeypatch) -> None:
    github({"shop.py": SHOP})
    mind = RepoMind(settings)
    github_issue()
    assert any("Downloading" in step for step in steps(mind))
    monkeypatch.setattr("repomind.service.latest_commit", None)  # Would fail if it was used.
    github_issue()
    assert len(steps(mind)) == 2


def test_an_older_index_is_updated_only_after_changes(
    settings, github, github_issue, monkeypatch
) -> None:
    monkeypatch.setattr("repomind.service.UPDATE_AFTER", timedelta(seconds=-1))
    first = github({"shop.py": SHOP})
    mind = RepoMind(settings)
    mind.add(REPO)
    github_issue()
    assert not any("Downloading" in step for step in steps(mind))

    second = github({"shop.py": SHOP + "\n\ndef new():\n    pass\n"})
    old = datetime.now(UTC) - timedelta(hours=2)
    monkeypatch.setattr("repomind.service.datetime", FixedNow)
    github_issue()
    assert any("Downloading" in step for step in steps(mind))
    assert mind.indexes.get(REPO).commit == second != first
    assert mind.indexes.get(REPO).created > old


def test_an_older_index_is_used_while_offline(settings, github, github_issue, monkeypatch) -> None:
    monkeypatch.setattr("repomind.service.UPDATE_AFTER", timedelta(seconds=-1))
    github({"shop.py": SHOP})
    mind = RepoMind(settings)
    mind.add(REPO)
    monkeypatch.setattr("repomind.source.RepoId.url", property(lambda _: "file:///missing"))
    github_issue()
    *_, guide = mind.open_issue(IssueId(REPO, 7))
    assert guide.results.places


def test_people_who_ask_together_share_one_download(settings, github, monkeypatch) -> None:
    github({"shop.py": SHOP})
    mind = RepoMind(settings)
    add, downloads = mind.add, []
    monkeypatch.setattr(mind, "add", lambda repo: downloads.append(repo) or add(repo))
    with ThreadPoolExecutor(5) as pool:
        infos = list(pool.map(mind._add_once, [REPO] * 5))
    assert len(downloads) == 1
    assert len({info.commit for info in infos}) == 1


def test_the_open_code_is_used_once_and_first(settings, github) -> None:
    github({"shop.py": SHOP})
    mind = RepoMind(settings, FakeModel())
    mind.add(REPO)
    code = mind.indexes.at(REPO, "shop.py", 8)
    assert code.name == "apply_discount"
    sources = ask(mind, REPO, "cart item discount", title="Issue", about=code).sources
    assert sources[0] == code and sources.count(code) == 1 and len(sources) > 1


@pytest.mark.parametrize("context", [2048, 4096, 32768])
def test_everything_fits_with_a_long_issue_and_conversation(settings, github, context) -> None:
    github({"a.py": "def discount():\n" + "    price = price - discount\n" * 98})
    model = FakeModel(context=context)
    mind = RepoMind(settings, model)
    mind.add(REPO)
    answer = ask(
        mind,
        REPO,
        "Why? " * 100,
        title="t" * 5_000,
        body="b" * 50_000,
        about=mind.indexes.at(REPO, "a.py", 1),
        history=[Exchange("q" * 9_000, "a" * 9_000)] * 5,
    )
    assert model.size <= (context - ANSWER_TOKENS) * CHARS_PER_TOKEN
    assert answer.sources[0].start == 1
    assert answer.sources[0].code.count("\n") == answer.sources[0].end - 1


def test_a_follow_up_remembers_the_conversation(settings, github) -> None:
    github({"shop.py": SHOP})
    model = FakeModel()
    mind = RepoMind(settings, model)
    mind.add(REPO)
    past = [Exchange(f"What is discount {i}?", f"Number {i}.") for i in range(4)]
    answer = ask(mind, REPO, "Why?", history=past)
    assert answer.sources  # Found with the words of the question before.
    assert [message["role"] for message in model.asked[0]] == [
        "system", "user", "assistant", "user", "assistant", "user",
    ]  # fmt: skip
    assert model.asked[0][3]["content"] == "What is discount 3?"
    assert model.asked[0][-1]["content"].endswith(FOLLOW_UP)
    assert "Question: Why?" in model.asked[0][-1]["content"]


def test_explains_an_issue_without_code(settings) -> None:
    model = FakeModel("It is\nsimple.")
    mind = RepoMind(settings, model)
    assert list(mind.explain("Wrong price", "x" * 90_000)) == ["It is\n", "simple."]
    assert model.asked[0][1]["content"].startswith("Issue: Wrong price\nxxx")
    assert model.size <= (model.context - ANSWER_TOKENS) * CHARS_PER_TOKEN
    list(mind.explain("Wrong price", ""))
    assert "no description" in model.asked[1][1]["content"]


def test_a_made_up_name_does_not_become_true_by_repeating_it(settings, github) -> None:
    github({"shop.py": SHOP})
    mind = RepoMind(settings, FakeModel("`magic_fix` uses `my_cart`."))
    mind.add(REPO)
    past = [Exchange("What about my_cart?", "Call `magic_fix`.")]
    assert ask(mind, REPO, "discount?", history=past).check.unknown == ("magic_fix",)


def test_the_ai_gets_only_the_best_code(settings, github) -> None:
    github({"a.py": "\n\n".join(f"def discount_{i}():\n    pass" for i in range(9))})
    mind = RepoMind(settings, FakeModel())
    mind.add(REPO)
    assert len(ask(mind, REPO, "discount").sources) == MAX_PIECES


def test_the_ai_gets_the_functions_that_the_code_calls(settings, github) -> None:
    github(
        {
            "a.go": "func open() {\n  get(); get(); get(); merge(); merge(); check(); open()\n}\n"
            "func check() {}\n",
            "b.go": "func merge() {}\nfunc get() {}\nfunc unrelated() { open() }",
            "c.go": "func get() {}\nfunc check() {}\n",
        }
    )
    mind = RepoMind(settings, FakeModel())
    mind.add(REPO)
    sources = ask(mind, REPO, "open", about=mind.indexes.at(REPO, "a.go", 1)).sources
    assert [(chunk.path, chunk.name) for chunk in sources[:3]] == [
        ("a.go", "open"),
        ("b.go", "merge"),
        ("a.go", "check"),  # The one in the same file.
    ]
    assert len(sources) == len(set(sources))
    assert "get" not in [chunk.name for chunk in sources]  # It is unclear which one is meant.


def test_calls_on_other_objects_are_not_in_the_same_file(settings, github) -> None:
    github(
        {
            "a.py": "class A:\n    def run(self):\n        os.environ.get(1).get()\n"
            "        self.stop()\n"
            "    def get(self): pass\n    def stop(self): pass\n",
            "b.py": "def get(): pass\ndef stop(): pass",
        }
    )
    mind = RepoMind(settings, FakeModel())
    mind.add(REPO)
    code = mind.indexes.at(REPO, "a.py", 3)
    assert [chunk.name for chunk in mind._called_by(REPO, code)] == ["A.stop"]


README = "# Shop\nA shop for students."


def prompt_for(mind: RepoMind, question: str, **options: object) -> str:
    ask(mind, REPO, question, **options)
    return mind._model.asked[-1][-1]["content"]


@pytest.fixture
def shop(settings, github) -> RepoMind:
    files = {"src/shop/shop.py": SHOP, "README.md": README, "CONTRIBUTING.md": "Say hello first."}
    github(files)
    mind = RepoMind(settings, FakeModel("To fix this, call `apply_discount`."))
    mind.add(REPO)
    return mind


@pytest.mark.parametrize(
    "question",
    ["What does this project do?", "How is this project organised?", "Tell me about the repo",
     "How do I start contributing?", "Summarise the README",
     "What is this project used for, a shopping cart?"],
)  # fmt: skip
def test_general_questions_use_the_readme_and_no_code(shop, question) -> None:
    prompt = prompt_for(shop, question, about=shop.indexes.at(REPO, "src/shop/shop.py", 1))
    assert README in prompt and "Languages: Python (1 files)" in prompt
    assert "src" in prompt and "###" not in prompt
    assert ("Say hello first." in prompt) == ("contributing" in question)


def test_questions_about_code_in_a_project(shop) -> None:
    code = shop.indexes.at(REPO, "src/shop/shop.py", 12)
    assert code.name == "ShoppingCart"
    unrelated = prompt_for(shop, "How does the discount work?", about=code)
    assert unrelated.startswith("### src/shop/shop.py:6-9") and README in unrelated
    assert prompt_for(shop, "What does this do?", about=code).startswith("### src/shop/shop.py:12")
    assert prompt_for(shop, "What is ShoppingCart?", about=code).startswith(
        "### src/shop/shop.py:12"
    )


def test_answers_about_a_project_are_not_stopped(shop) -> None:
    text = "First line.\nTo fix this, call `apply_discount`."
    shop._model.text = text
    assert ask(shop, REPO, "How do I use the discount?").text == text
    assert ask(shop, REPO, "How do I use the discount?", title="Issue").text != text


def test_the_discussion_gets_a_fair_share_of_the_prompt(shop) -> None:
    prompt = prompt_for(shop, "discount?", title="Wrong", body="b" * 9_000, discussion="d" * 9_000)
    assert 0.7 < prompt.count("ddd") / prompt.count("bbb") < 1.4
    assert "Discussion:\nddd" in prompt
    short = prompt_for(shop, "discount?", title="Wrong", body="Short.", discussion="d" * 9_000)
    assert "Short.\n\nDiscussion:" in short and short.count("d") > prompt.count("d")
    list(shop.explain("Wrong", "Short.", "boss: No."))
    explained = shop._model.asked[-1][-1]["content"]
    assert "boss: No." in explained and "**What people said:**" in explained


def test_opens_projects_and_issues(settings, github, github_issue, replies) -> None:
    github({"shop.py": SHOP})
    mind = RepoMind(settings)
    replies.append(requests.ConnectionError())  # Details from GitHub are not essential.
    *_, overview = mind.open("https://github.com/me/shop")
    assert (overview.info.repo, overview.project) == (REPO, None)
    comment = {"event": "commented", "body": "Hi", "user": {"login": "a"}}
    github_issue([comment])
    *_, guide = mind.open("https://github.com/me/shop/issues/7")
    assert guide.discussion.comments[0].text == "Hi"
    replies += [Reply(issue_data()), Reply({}, 500)]
    *_, guide = mind.open("me/shop#7")
    assert guide.discussion.comments == () and guide.results.places


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        ([], []),
        (["a.py", "b.py"], [("(top level)", 2)]),
        (["src/x/a/1", "src/x/a/2", "src/x/a/3", "src/x/b/1", "src/x/b/2", "t/1", "s"],
         [("src/x/a", 3), ("src/x/b", 2), ("t", 1), ("(top level)", 1)]),
        (["src/1", "src/2", "src/3", "src/x/1", "t/1"], [("src", 4), ("t", 1)]),
        ([f"{n}/a" for n in range(20)], [(str(n), 1) for n in range(8)]),
        (["a/x/1", "a/x/2", "b/1", "b/2"], [("a", 2), ("b", 2)]),
        (["a/b/c/d/e/f"], [("a/b/c/d/e", 1)]),
    ],
)  # fmt: skip
def test_counts_files_in_folders(paths, expected) -> None:
    assert _folders(paths) == expected
