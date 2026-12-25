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
    reply = b""
    kind = "text/event-stream"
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
        self.send_header("Content-Type", self.server.kind)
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


def event(text: str | None = None, **choice: object) -> bytes:
    data = {"choices": [{"delta": {"content": text}, **choice}]}
    return b"data: " + json.dumps(data).encode() + b"\n\n"


DONE = b"data: [DONE]\n\n"
HELLO = event("") + event(" Hel") + event("lo\n") + event("wörld") + event() + DONE


def model(service: FakeService, key: str = "") -> ChatModel:
    url = f"http://127.0.0.1:{service.server_port}/v1"
    return ChatModel(Settings(data_dir=Path(), ai_url=url, ai_model="m", ai_key=key))


def ask(service: FakeService, key: str = "") -> list[str]:
    return list(model(service, key).answer([{"role": "user", "content": "hi"}], 50))


def test_sends_an_openai_request(service: FakeService) -> None:
    service.reply = HELLO
    assert ask(service, key="gw_1") == ["Hel", "lo\n", "wörld"]
    assert service.seen["path"] == "/v1/chat/completions"
    assert service.seen["key"] == "Bearer gw_1"
    assert (service.seen["model"], service.seen["max_tokens"]) == ("m", 50)
    assert service.seen["stream"] is True
    assert service.seen["messages"] == [{"role": "user", "content": "hi"}]
    ask(service)
    assert service.seen["key"] is None


def test_words_arrive_one_by_one(service: FakeService, monkeypatch) -> None:
    more = threading.Event()

    def slowly(self: _Handler) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        self.wfile.write(event("first"))
        self.wfile.flush()
        more.wait(5)
        self.wfile.write(event("second") + DONE)

    monkeypatch.setattr(_Handler, "do_POST", slowly)
    parts = model(service).answer([], 50)
    assert next(parts) == "first"  # Would wait for "second" if anything held it back.
    more.set()
    assert list(parts) == ["second"]


def test_stopping_closes_the_connection(service: FakeService, monkeypatch) -> None:
    closed = threading.Event()

    def endless(self: _Handler) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            while True:
                self.wfile.write(event("word " * 1_000))
        except OSError:
            closed.set()

    monkeypatch.setattr(_Handler, "do_POST", endless)
    parts = model(service).answer([], 50)
    next(parts)
    parts.close()
    assert closed.wait(5)
    closed.clear()
    assert sum(len(part) for part in model(service).answer([], 50)) <= ai.MAX_ANSWER_CHARS
    assert closed.wait(5)


def test_understands_other_forms_of_streams(service: FakeService) -> None:
    statistics = b'data: {"choices": [], "usage": {}}\n\n'
    service.reply = (
        b": comment\r\n\r\nevent: x\n" + event("Hi", finish_reason="length") + statistics + DONE
    )
    assert ask(service) == ["Hi ..."]


def test_services_that_cannot_stream(service: FakeService) -> None:
    service.kind = "application/json"
    service.reply = b'{"choices": [{"message": {"content": " Hello "}}]}'
    assert ask(service) == ["Hello "]


@pytest.mark.parametrize("end", [b"", b'data: {"error": {"message": "secret"}}\n\n' + DONE])
def test_an_interrupted_answer(service: FakeService, end: bytes) -> None:
    service.reply = event("Half") + end
    parts = model(service).answer([], 50)
    assert next(parts) == "Half"
    with pytest.raises(RepoMindError, match="in the middle of its answer"):
        next(parts)


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "REPOMIND_AI_KEY"), (404, "ollama pull m"), (429, "budget"), (503, "not available"),
     (500, "status 500"), (302, "status 302")],
)  # fmt: skip
def test_explains_errors(service: FakeService, status: int, message: str) -> None:
    service.status, service.reply = status, b"secret details"
    with pytest.raises(RepoMindError, match=message) as error:
        ask(service)
    assert "secret" not in str(error.value)


@pytest.mark.parametrize(
    ("reply", "message"),
    [(b"CUDA error: shared object initialization failed", "graphics card"),
     (b"model requires more system memory (5.5 GiB) than is available", "free memory"),
     (b"\xff" * 5_000, "status 500")],
)  # fmt: skip
def test_explains_why_a_model_does_not_run(service: FakeService, reply, message) -> None:
    service.status, service.reply = 500, reply
    with pytest.raises(RepoMindError, match=message) as error:
        ask(service)
    assert "GiB" not in str(error.value)


@pytest.mark.parametrize("kind", ["application/json", "text/event-stream"])
@pytest.mark.parametrize(
    "reply",
    ["", "[]", "{}", '{"choices": 1}', '{"choices": [1]}', '{"choices": [{"message": 1}]}',
     '{"choices": [{"message": {"content": 1}, "delta": {"content": 1}}]}',
     '{"choices": [{"message": {"content": null}, "delta": {"content": " "}}]}'],
)  # fmt: skip
def test_strange_answers(service: FakeService, kind: str, reply: str) -> None:
    is_stream = kind == "text/event-stream"
    service.kind = kind
    service.reply = f"data: {reply}\n\n".encode() + DONE if is_stream else reply.encode()
    with pytest.raises(RepoMindError, match=r"could not be read|empty answer"):
        ask(service)


def test_service_that_is_not_running(tmp_path) -> None:
    stopped = ChatModel(Settings(data_dir=tmp_path, ai_url="http://127.0.0.1:1/v1"))
    with pytest.raises(RepoMindError, match="is it running"):
        next(stopped.answer([], 1))


@pytest.mark.parametrize("start", [b"", event("Half")])
def test_slow_service(service: FakeService, monkeypatch, start: bytes) -> None:
    def hang(self: _Handler) -> None:
        if start:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(start)
            self.wfile.flush()
        threading.Event().wait(0.5)

    monkeypatch.setattr(ai, "SILENT_SECONDS", 0.05)
    monkeypatch.setattr(_Handler, "do_POST", hang)
    with pytest.raises(RepoMindError, match="too long"):
        ask(service)
