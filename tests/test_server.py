import json
import mimetypes

import pytest
from conftest import SHOP, Reply
from fastapi.testclient import TestClient

from repomind.server import MAX_REQUEST_BYTES, create_app
from repomind.service import RepoMind

HOST = "http://localhost:8321"


class FakeModel:
    context = 4096

    def ask(self, instructions, message, max_tokens) -> str:
        self.message = message
        return "Because <b>of</b> this."


@pytest.fixture
def model() -> FakeModel:
    return FakeModel()


@pytest.fixture
def client(settings, model) -> TestClient:
    return TestClient(create_app(RepoMind(settings, model)), base_url=HOST)


def open_issue(client, link="me/shop#7") -> list[dict]:
    response = client.post("/api/issue", json={"link": link})
    assert response.status_code == 200
    return [json.loads(line) for line in response.text.splitlines()]


def test_page_and_its_files(client) -> None:
    for path in ("/", "/psf/requests/issues/3829"):
        page = client.get(path)
        assert page.status_code == 200 and "<title>RepoMind</title>" in page.text
        assert "default-src 'none'" in page.headers["content-security-policy"]
    for name in ("app.js", "api.js", "highlight.js", "theme.js", "style.css", "icon.svg"):
        assert client.get(f"/web/{name}").status_code == 200
    assert client.get("/web/../server.py").status_code == 404
    assert client.get("/web/%2e%2e/server.py").status_code == 404


def test_files_have_the_right_type_on_every_computer(settings, monkeypatch) -> None:
    monkeypatch.setitem(mimetypes.types_map, ".js", "text/plain")
    client = TestClient(create_app(RepoMind(settings)), base_url=HOST)
    assert client.get("/web/app.js").headers["content-type"].startswith("text/javascript")


def test_the_page_loads_nothing_from_elsewhere(client) -> None:
    for name in ("/", "/web/style.css", "/web/theme.js"):
        assert "http" not in client.get(name).text.replace("http://www.w3.org", "")


def test_from_issue_to_code(client, github, github_issue) -> None:
    commit = github({"shop.py": SHOP, "test_shop.py": "def test_discount(): pass"})
    github_issue()
    *steps, last = open_issue(client)
    assert [s["step"] for s in steps] == [
        "Reading issue #7",
        "Downloading me/shop and reading its code",
        "Comparing the issue with 5 pieces of code",
    ]
    guide = last["guide"]
    assert guide["issue"]["title"] == "Wrong discount"
    assert guide["issue"]["url"] == "https://github.com/me/shop/issues/7"
    assert (guide["code"]["commit"], guide["code"]["files"]) == (commit, 2)
    best = guide["places"][0]
    assert (best["path"], best["name"], best["start"]) == ("shop.py", "apply_discount", 6)
    assert (best["reason"], best["lines"]) == ("words", [8, 9])
    assert guide["tests"][0]["name"] == "test_discount"

    text = client.get("/api/file", params={"repo": "me/shop", "path": "shop.py"}).json()["text"]
    assert text == SHOP.rstrip("\n")


def test_errors_are_shown(client, replies, github, github_issue, caplog) -> None:
    bad = client.post("/api/issue", json={"link": "nonsense"})
    assert bad.status_code == 422 and "Enter a link" in bad.json()["error"]
    replies.append(Reply({}, 404))
    assert "was not found" in open_issue(client)[-1]["error"]
    github({"readme.md": "Hi"})
    github_issue()
    assert "no Python code" in open_issue(client)[-1]["error"]


def test_unexpected_errors_reveal_nothing(client, monkeypatch, caplog) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("secret path")

    monkeypatch.setattr("repomind.service.fetch_issue", fail)
    message = open_issue(client)[-1]["error"]
    assert "Something went wrong" in message and "secret" not in message
    assert "secret path" in caplog.text


def test_files_come_only_from_the_index(client, github, github_issue) -> None:
    github({"shop.py": SHOP})
    github_issue()
    open_issue(client)
    for path in ("/etc/passwd", "../shop.py", "missing.py", "%"):
        assert client.get("/api/file", params={"repo": "me/shop", "path": path}).status_code == 404
    assert client.get("/api/file", params={"repo": "me/other", "path": "x"}).status_code == 422


def test_answers_use_the_open_code_first(client, model, github, github_issue) -> None:
    github({"shop.py": SHOP})
    github_issue()
    open_issue(client)
    question = {
        "repo": "me/shop",
        "question": "What does this do about the discount?",
        "issue": "Wrong discount",
        "about": {"path": "shop.py", "line": 12},
    }
    answer = client.post("/api/ask", json=question).json()
    assert answer["text"] == "Because <b>of</b> this."
    names = [source["name"] for source in answer["sources"]]
    assert names[0] == "ShoppingCart" and "apply_discount" in names
    assert len(names) == len(set(names))
    assert model.message.startswith("### shop.py:12-")
    assert model.message.endswith(
        "Issue: Wrong discount\nQuestion: What does this do about the discount?"
    )


def test_says_where_the_ai_runs(settings) -> None:
    def place(url: str) -> str:
        changed = type(settings)(data_dir=settings.data_dir, ai_url=url, ai_key="gw_secret")
        reply = TestClient(create_app(RepoMind(changed)), base_url=HOST).get("/api/about")
        assert "gw_secret" not in reply.text
        return reply.json()["place"]

    assert place("http://localhost:11434/v1") == "this computer"
    assert place("https://ai.example/v1") == "ai.example"


@pytest.mark.parametrize("host", ["evil.example", "localhost.evil.example", "192.168.0.2:8321", ""])
def test_other_names_are_refused(client, host) -> None:
    assert client.get("/", headers={"Host": host}).status_code == 403


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://localhost:9999"])
def test_other_websites_cannot_use_it(client, origin) -> None:
    response = client.post("/api/issue", json={"link": "me/shop#7"}, headers={"Origin": origin})
    assert response.status_code == 403


def test_only_small_json_requests(client) -> None:
    form = client.post("/api/issue", content="{}", headers={"Content-Type": "text/plain"})
    assert form.status_code == 403
    large = client.post("/api/issue", json={"link": "x" * MAX_REQUEST_BYTES})
    assert large.status_code == 403
    chunked = client.post(
        "/api/issue", content=iter([b"{}"]), headers={"Content-Type": "application/json"}
    )
    assert chunked.status_code == 403
    assert client.post("/api/issue", json={"link": "x" * 501}).status_code == 422


def test_the_same_page_may_use_it(client, replies) -> None:
    replies.append(Reply({}, 404))
    response = client.post("/api/issue", json={"link": "me/shop#7"}, headers={"Origin": HOST})
    assert response.status_code == 200
