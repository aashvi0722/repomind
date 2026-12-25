# 🧠 RepoMind

[![CI](https://github.com/aashvi0722/repomind/actions/workflows/ci.yml/badge.svg)](https://github.com/aashvi0722/repomind/actions/workflows/ci.yml)

**Find your way around any GitHub repository.** Ask a question in plain English, and see the
exact code that answers it. Free, and private: with a local AI, nothing leaves your computer.

> RepoMind is becoming a guide for new open source contributors: paste a GitHub issue, and see
> which code it is about. This version is the foundation, and reads Python projects.

## Quick start

You need [Python](https://www.python.org) 3.11 or newer, and [Git](https://git-scm.com).

```sh
git clone https://github.com/aashvi0722/repomind.git
cd repomind
python -m venv .venv
.venv\Scripts\activate          # Linux and macOS: source .venv/bin/activate
pip install -e .
python -m streamlit run src/repomind/app.py
```

Finding code works right away. For written answers, install [Ollama](https://ollama.com),
which runs an AI on your own computer for free, and download a model:

```sh
ollama pull qwen2.5:3b
```

### On the command line

If Windows blocks the `repomind` command, use `python -m repomind` instead.

```sh
repomind add psf/requests                            # download and index
repomind find psf/requests "how are redirects handled"  # show the code, no AI needed
repomind find psf/requests "redirects" --tests       # show the tests
repomind ask psf/requests "how are redirects handled"   # get a written answer
repomind list
repomind remove psf/requests
```

## How it works

```mermaid
flowchart LR
    link([GitHub link]) --> download[Download<br/>one version] --> split[Split into functions<br/>and classes] --> index[(Search index<br/>on your disk)]
    question([Question]) --> search[Find the<br/>best code] --> prompt[Fit it into<br/>the prompt] --> ai[AI] --> answer([Answer and<br/>sources])
    index --> search
```

- **Splitting by meaning.** Python's own parser finds the functions and classes, so results
  are complete pieces of code with exact line numbers. Every line can be found.
- **Search that understands code.** `HTTPAdapter` and `max_retries` match "http adapter" and
  "retry". Tests are listed separately, because they would hide the code they check.
- **Fast.** Django, with 2,900 files, is indexed in 12 seconds and searched in 0.2.

## How good is the search?

`python benchmarks/run.py` asks 40 questions about two well-known projects, and checks whether
the right function is found. CI fails if the score drops.

| | First result is right | Right code in the first 5 |
|---|---|---|
| First version (TF-IDF, mixed with tests) | 20% | 50% |
| **Now** (BM25, tests kept apart) | **45%** | **72%** |

40 questions are a small sample, written by the makers of RepoMind. Most misses are questions
that share no words with the code. Searching by meaning is the next step.

## Settings

| Environment variable | Default | Meaning |
|---|---|---|
| `REPOMIND_AI_URL` | `http://localhost:11434/v1` | Any OpenAI-compatible service |
| `REPOMIND_AI_MODEL` | `qwen2.5:3b` | Name of the model |
| `REPOMIND_AI_KEY` | none | Key, if the service needs one |
| `REPOMIND_AI_CONTEXT` | `4096` | Longest prompt plus answer, in tokens |
| `REPOMIND_DATA` | `.repomind` in your home folder | Where indexes are kept |

To share one AI with a group, put [api-gateway](https://github.com/aashvi0722/api-gateway) in
front of it. Every member then gets a key with a budget:

```sh
REPOMIND_AI_URL=http://localhost:8080/v1
REPOMIND_AI_KEY=gw_...
```

If the AI does not run on your computer, the code that fits a question is sent to it.

## Safety

A repository can contain anything, so RepoMind treats it as untrusted:

- Its code is only read, and never run.
- Only `https://github.com` can be downloaded from. Your GitHub login is never used.
- Links inside a repository cannot reach your own files.
- Downloads have a time and size limit, and are deleted after indexing.
- Images in answers are not loaded, because hidden instructions in the code could use them to
  send data away.
- The web page can only be opened on your own computer.

AI answers can be wrong. Always check them against the code that is shown below them.

## Project layout

```
src/repomind/source.py     downloads repositories and reads files
src/repomind/chunking.py   splits files into functions and classes
src/repomind/index.py      saves and searches the index
src/repomind/ai.py         talks to the AI
src/repomind/service.py    combines the parts above
src/repomind/cli.py        command line
src/repomind/app.py        web page
benchmarks/                measures the search
```

## Development

```sh
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
python benchmarks/run.py --misses
```
