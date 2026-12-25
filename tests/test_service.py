from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from conftest import SHOP

from repomind.config import Settings
from repomind.errors import RepoMindError
from repomind.issues import IssueId
from repomind.service import ANSWER_TOKENS, CHARS_PER_TOKEN, NOTHING_FOUND, RepoMind
from repomind.source import RepoId

REPO = RepoId("me", "shop")


class FakeModel:
    context = 4096

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def ask(self, instructions: str, message: str, max_tokens: int) -> str:
        self.prompts.append(instructions + message)
        return "An answer."


def test_from_repository_to_answer(settings: Settings, github) -> None:
    commit = github({"shop.py": SHOP, "README.md": "x"})
    model = FakeModel()
    mind = RepoMind(settings, model)
    info = mind.add(REPO)
    assert (info.commit, info.files, info.chunks) == (commit, 1, 4)
    answer = mind.ask(REPO, " How is a discount applied? ")
    assert answer.text == "An answer."
    assert answer.sources[0].location == "shop.py:6-9"
    assert "### shop.py:6-9 (function apply_discount)" in model.prompts[0]
    assert model.prompts[0].endswith("Question: How is a discount applied?")


def test_adding_again_updates(settings: Settings, github) -> None:
    mind = RepoMind(settings, FakeModel())
    github({"a.py": "def old(): pass"})
    mind.add(REPO)
    github({"a.py": "def new(): pass"})
    mind.add(REPO)
    assert mind.find(REPO, "old") == []
    assert [c.name for c in mind.find(REPO, "new")] == ["new"]


def test_repository_without_python(settings: Settings, github) -> None:
    github({"main.c": "int main;", "empty.py": "\n"})
    mind = RepoMind(settings, FakeModel())
    with pytest.raises(RepoMindError, match="no Python code"):
        mind.add(REPO)
    assert mind.indexes.all() == []


def test_prompt_always_fits(settings: Settings, github) -> None:
    long = "\n".join(f"def discount_{i}():\n" + "    discount()\n" * 90 for i in range(20))
    github({"a.py": long})
    model = FakeModel()
    mind = RepoMind(settings, model)
    mind.add(REPO)
    answer = mind.ask(REPO, "discount " * 200)
    assert answer.sources
    assert len(model.prompts[0]) <= (model.context - ANSWER_TOKENS) * CHARS_PER_TOKEN


def test_does_not_ask_the_ai_without_code(settings: Settings, github) -> None:
    github({"a.py": "x = 1"})
    model = FakeModel()
    mind = RepoMind(settings, model)
    mind.add(REPO)
    assert mind.ask(REPO, "quantum physics").text == NOTHING_FOUND
    assert model.prompts == []


@pytest.mark.parametrize(
    ("question", "message"), [("  ", "enter a question"), ("x" * 2001, "2000")]
)
def test_refuses_bad_questions(settings: Settings, question: str, message: str) -> None:
    with pytest.raises(RepoMindError, match=message):
        RepoMind(settings, FakeModel()).ask(REPO, question)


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
    assert guide.places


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
    sources = mind.ask(REPO, "cart item discount", about=code).sources
    assert sources[0] == code and sources.count(code) == 1 and len(sources) > 1
