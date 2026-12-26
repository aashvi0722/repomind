"""The web page, and the small API behind it.

It only listens on this computer. Other websites that are open in the same browser must not
be able to use it, so requests have to come from the page itself.
"""

import json
import logging
import mimetypes
import os
import socket
import webbrowser
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import asdict
from importlib import resources
from typing import Annotated, Any
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from repomind.chunking import Chunk
from repomind.errors import RepoMindError
from repomind.issues import Discussion, Issue, fetch_open_issues
from repomind.ranking import Place
from repomind.service import (
    MAX_QUESTION_CHARS,
    Answer,
    Exchange,
    Guide,
    Overview,
    RepoMind,
    Results,
)
from repomind.source import RepoId

HOST = "127.0.0.1"
PORT = 8321
MAX_REQUEST_BYTES = 100_000
LOCAL_NAMES = {"localhost", "127.0.0.1"}

SECURITY_HEADERS = {
    # The page can only load its own files, and never shows HTML from a repository or an AI.
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-cache",
}

# Windows can be set up to call these something else, and browsers would then refuse them.
FILE_TYPES = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}

log = logging.getLogger(__name__)

Text = Annotated[str, Field(max_length=500)]
LongText = Annotated[str, Field(max_length=8_000)]


class LinkRequest(BaseModel):
    link: Text


class Position(BaseModel):
    path: Text
    line: int = Field(ge=1, le=10_000_000)


class SearchRequest(BaseModel):
    repo: Text
    words: Text


class PastExchange(BaseModel):
    question: LongText
    answer: LongText


class Question(BaseModel):
    repo: Text
    question: Annotated[str, Field(max_length=MAX_QUESTION_CHARS)]
    title: Text = ""
    body: LongText = ""
    discussion: LongText = ""
    description: Text = ""
    about: Position | None = None
    history: Annotated[list[PastExchange], Field(max_length=5)] = []


class ExplainRequest(BaseModel):
    title: Text
    body: LongText
    discussion: LongText = ""


def create_app(mind: RepoMind) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    web = resources.files("repomind") / "web"
    for suffix, kind in FILE_TYPES.items():
        mimetypes.add_type(kind, suffix)

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        problem = _problem(request)
        if problem:
            response: Response = JSONResponse({"error": problem}, status_code=403)
        else:
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.exception_handler(RepoMindError)
    async def show_error(_: Request, error: Exception) -> Response:
        return JSONResponse({"error": str(error)}, status_code=422)

    @app.get("/")
    @app.get("/{owner}/{name}/issues/{number}")
    def page() -> Response:
        return FileResponse(str(web / "index.html"))

    @app.get("/api/about")
    def about() -> dict[str, str]:
        url = urlsplit(mind.settings.ai_url)
        local = url.hostname in LOCAL_NAMES
        return {"model": mind.settings.ai_model, "place": "this computer" if local else url.netloc}

    @app.post("/api/open")
    def open(request: LinkRequest) -> Response:
        return _stream(_opened(step) for step in mind.open(request.link))

    @app.get("/api/issues")
    def issues(repo: str) -> dict[str, Any]:
        found = fetch_open_issues(RepoId.parse(repo), mind.settings.github_token)
        return {"issues": [asdict(issue) for issue in found]}

    @app.post("/api/search")
    def search(request: SearchRequest) -> dict[str, Any]:
        return _results(mind.search(RepoId.parse(request.repo), request.words))

    @app.get("/api/file")
    def file(repo: str, path: str) -> dict[str, str]:
        text = mind.indexes.file(RepoId.parse(repo), path)
        if text is None:
            raise HTTPException(404)
        return {"text": text}

    @app.post("/api/ask")
    def ask(request: Question) -> Response:
        repo = RepoId.parse(request.repo)
        place = request.about
        parts = mind.ask(
            repo,
            request.question,
            title=request.title,
            body=request.body,
            discussion=request.discussion,
            description=request.description,
            about=mind.indexes.at(repo, place.path, place.line) if place else None,
            history=[Exchange(past.question, past.answer) for past in request.history],
        )
        return _stream(_answer(p) if isinstance(p, Answer) else {"text": p} for p in parts)

    @app.post("/api/explain")
    def explain(request: ExplainRequest) -> Response:
        parts = mind.explain(request.title, request.body, request.discussion)
        return _stream({"text": part} for part in parts)

    app.mount("/web", StaticFiles(directory=str(web)))
    # After everything else, because /api/about looks like a project as well.
    app.get("/{owner}/{name}")(page)
    return app


def _problem(request: Request) -> str:
    """Refuse requests that other websites could send through the browser."""
    host = request.headers.get("host", "")
    # A website could point its own name at this computer. Its name is still in the request.
    if urlsplit(f"//{host}").hostname not in LOCAL_NAMES:
        return "RepoMind can only be opened on this computer."
    if request.method not in ("GET", "HEAD"):
        if request.headers.get("origin", f"http://{host}") != f"http://{host}":
            return "Another website tried to use RepoMind."
        if request.headers.get("content-type", "").partition(";")[0] != "application/json":
            return "Requests must be JSON."
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > MAX_REQUEST_BYTES:
            return "This request is too large."
    return ""


def _stream(messages: Iterator[dict[str, Any]]) -> Response:
    """Send one JSON object per line, as soon as it is there. The last one can be an error."""

    def lines() -> Iterator[str]:
        try:
            for message in messages:
                yield json.dumps(message) + "\n"
        except RepoMindError as error:
            yield json.dumps({"error": str(error)}) + "\n"
        except Exception:
            log.exception("A request failed")
            text = "Something went wrong in RepoMind. The terminal shows the details."
            yield json.dumps({"error": text}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


def _opened(step: str | Guide | Overview) -> dict[str, Any]:
    if isinstance(step, str):
        return {"step": step}
    info = step.info
    result: dict[str, Any] = {
        "repo": str(info.repo),
        "code": {"commit": info.commit, "files": info.files, "url": info.repo.url},
    }
    if isinstance(step, Guide):
        result |= {"issue": _issue(step.issue, step.discussion), "results": _results(step.results)}
    else:
        result |= {"overview": _overview(step)}
    return {"opened": result}


def _issue(issue: Issue, discussion: Discussion) -> dict[str, Any]:
    return {
        "number": issue.id.number,
        "url": issue.id.url,
        "title": issue.title,
        "body": issue.body,
        "open": issue.is_open,
        "assigned": issue.is_assigned,
        "labels": issue.labels,
        "comments": [asdict(comment) for comment in discussion.comments],
        "pulls": [asdict(pull) for pull in discussion.pull_requests],
    }


def _overview(overview: Overview) -> dict[str, Any]:
    project, documents = overview.project, overview.documents
    return {
        "readme": documents.readme,
        "contributing": documents.contributing_path,
        "languages": overview.languages,
        "folders": overview.folders,
        "project": project and asdict(project) | {"repo": str(project.repo)},
    }


def _results(results: Results) -> dict[str, Any]:
    return {
        "places": [_place(place) for place in results.places],
        "tests": [_place(place) for place in results.tests],
    }


def _place(place: Place) -> dict[str, Any]:
    return _chunk(place.chunk) | {
        "reason": place.reason,
        "terms": place.terms,
        "lines": place.lines,
    }


def _answer(answer: Answer) -> dict[str, Any]:
    mentions = answer.check.mentions
    return {
        "answer": {
            "sources": [_chunk(chunk) for chunk in answer.sources],
            "mentions": [_chunk(m.chunk) | {"text": m.text, "lines": [m.line]} for m in mentions],
            "unknown": answer.check.unknown,
        }
    }


def _chunk(chunk: Chunk) -> dict[str, Any]:
    return {"path": chunk.path, "name": chunk.name, "start": chunk.start, "end": chunk.end}


def serve(mind: RepoMind, port: int = PORT, *, browser: bool = True) -> None:
    """Show the web page until Ctrl+C is pressed."""
    listener = socket.socket()
    if os.name == "posix":  # Allows a restart right away. On Windows, this would share the port.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind((HOST, port))
        listener.listen()  # The browser can connect from now on, and waits for the server.
    except OSError:
        listener.close()
        raise RepoMindError(
            f"Port {port} is in use. RepoMind may already be open at http://localhost:{port}. "
            "If not, choose another port with --port."
        ) from None
    url = f"http://localhost:{port}"
    print(f"RepoMind is open at {url}\nPress Ctrl+C to stop it.")
    if browser:
        webbrowser.open(url)
    config = uvicorn.Config(create_app(mind), log_level="warning", server_header=False)
    with listener:
        uvicorn.Server(config).run(sockets=[listener])
