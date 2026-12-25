import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from repomind import ai
from repomind.ai import ChatModel
from repomind.config import Settings
from repomind.errors import RepoMindError


class FakeService(HTTPServer):
    status = 200
    reply = b'{"choices": [{"message": {"content": " Hello "}}]}'
    seen: dict

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen = {"path": self.path, "key": self.headers["Authorization"], **body}
        self.send_response(self.server.status)
        self.send_header("Location", "http://127.0.0.1:1/elsewhere")
        self.send_header("Content-Length", str(len(self.server.reply)))
        self.end_headers()
        self.wfile.write(self.server.reply)

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def service():
    server = FakeService()
    yield server
    server.shutdown()
    server.server_close()


def ask(service: FakeService, key: str = "") -> str:
    url = f"http://127.0.0.1:{service.server_port}/v1"
    settings = Settings(data_dir=Path(), ai_url=url, ai_model="m", ai_key=key)
    return ChatModel(settings).ask("be nice", "hi", 50)


def test_sends_an_openai_request(service: FakeService) -> None:
    assert ask(service, key="gw_1") == "Hello"
    assert service.seen["path"] == "/v1/chat/completions"
    assert service.seen["key"] == "Bearer gw_1"
    assert (service.seen["model"], service.seen["max_tokens"]) == ("m", 50)
    ask(service)
    assert service.seen["key"] is None


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "REPOMIND_AI_KEY"), (404, "ollama pull m"), (429, "budget"), (500, "status 500"),
     (302, "status 302")],
)  # fmt: skip
def test_explains_errors(service: FakeService, status: int, message: str) -> None:
    service.status, service.reply = status, b"secret details"
    with pytest.raises(RepoMindError, match=message) as error:
        ask(service)
    assert "secret" not in str(error.value)


@pytest.mark.parametrize(
    "reply",
    [b"", b"[]", b"{}", b'{"choices": []}', b'{"choices": [{"message": {"content": null}}]}',
     b'{"choices": [{"message": {"content": "  "}}]}'],
)  # fmt: skip
def test_strange_answers(service: FakeService, reply: bytes) -> None:
    service.reply = reply
    with pytest.raises(RepoMindError, match=r"could not be read|empty answer"):
        ask(service)


def test_service_that_is_not_running(tmp_path) -> None:
    model = ChatModel(Settings(data_dir=tmp_path, ai_url="http://127.0.0.1:1/v1"))
    with pytest.raises(RepoMindError, match="is it running"):
        model.ask("", "", 1)


def test_slow_service(service: FakeService, monkeypatch) -> None:
    monkeypatch.setattr(ai, "ANSWER_SECONDS", 0.05)
    monkeypatch.setattr(_Handler, "do_POST", lambda self: threading.Event().wait(0.5))
    with pytest.raises(RepoMindError, match="too long"):
        ask(service)
