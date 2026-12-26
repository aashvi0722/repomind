# 🧠 RepoMind

[![CI](https://github.com/aashvi0722/repomind/actions/workflows/ci.yml/badge.svg)](https://github.com/aashvi0722/repomind/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/aashvi0722/repomind)](https://github.com/aashvi0722/repomind/releases)

**Paste a GitHub link, and find your way into the code.** RepoMind is for everyone who wants to
make their first open source contribution. It is free, needs no account, and runs on your own
computer.

![An open issue of the Go project gin, with the five most likely places in the code on the left, the code in the middle, and an explanation in simple words on the right](docs/screenshot.png)

**Paste a project** to see what it is, how it is built and how to contribute. Search its code in
your own words, and pick one of the open issues that nobody is assigned to.

**Paste an issue** to see the five most likely places in the code, with the important lines marked,
and the tests that belong to them. RepoMind also shows what people said, and whether somebody
already opened a pull request.

**Ask anything** about both. A free AI on your own computer explains issues and code in simple
words. This is optional. Click a name in an answer to see it in the code: RepoMind checks every
name, and warns you if the AI mentions something that does not exist.

RepoMind shows you where to look. Understanding and fixing the code is up to you. It reads
**Python, JavaScript, TypeScript, Java, Go, C and C++**.

## Quick start

You need [Python](https://www.python.org) 3.11 or newer, and [Git](https://git-scm.com).

```sh
python -m pip install https://github.com/aashvi0722/repomind/releases/download/v1.1.0/repomind-1.1.0-py3-none-any.whl
python -m repomind
```

If your system refuses to install packages with pip, as many Linux systems and Homebrew do, use
[pipx](https://pipx.pypa.io): `pipx install` with the same address, and then `repomind`.

> Please do not install "repomind" by its name alone. The package with that name on PyPI is a
> different project.

Your browser opens the page. A large project takes a few seconds the first time, and is saved
for the next issue.

**Shortcut:** replace `github.com` with `localhost:8321` in the address of any project or issue.
**Keys:** `1` to `5` open the places, and `/` starts a new search.

For answers to your questions, install [Ollama](https://ollama.com) and download a model:

```sh
ollama pull qwen2.5-coder:3b
```

### On the command line

```sh
python -m repomind about psf/requests                             # what a project is
python -m repomind issues psf/requests                            # what you could work on
python -m repomind issue psf/requests#3829                        # where to look
python -m repomind find psf/requests "how are redirects handled"  # search with your own words
python -m repomind ask psf/requests "how are redirects handled"   # get a written answer
python -m repomind --help                                      # everything else
```

## How it works

```mermaid
flowchart LR
    link([Issue link]) --> issue[Read the issue<br/>from GitHub] --> rank[Rank the code]
    issue --> download[Download<br/>the project] --> split[Split into functions<br/>and classes] --> index[(Search index<br/>on your disk)]
    index --> rank --> page([Places, reasons<br/>and tests])
    page -. a question .-> ai[AI, optional] -.-> check[Check every name<br/>against the code] -.-> page
```

- **Splitting by meaning.** Real parsers find the functions and classes, so results are complete
  pieces of code with exact line numbers: Python's own, and
  [tree-sitter](https://tree-sitter.github.io), which many editors use, for other languages.
- **Search that understands code.** `HTTPAdapter` and `max_retries` match "http adapter" and
  "retry". Tests are listed separately, because they would hide the code they check.
- **Rules for issues.** The title and the description are searched separately and added up, so a
  long description cannot drown the title. Functions count more if the issue names them, or if
  they are part of its error trace. Traces of all these languages are understood.
- **The right context for the AI.** Questions about a whole project are answered from its README,
  its folders and its guide for contributors. For questions about code, the AI also gets the
  functions that the code calls.
- **Answers you can check.** Small AI models do not cite their sources reliably, so RepoMind
  looks up every function, variable and line number of an answer itself.
- **A teacher, not a ghostwriter.** If the AI starts to write the fix, RepoMind ends the answer
  there. Finding it is how you learn, and small models often get it wrong.
- **Always up to date.** After an hour, RepoMind asks GitHub whether the project has changed.
- **Fast.** Django, with 2,900 files, is indexed in 12 seconds and searched in 0.2.

## How good is it?

`python benchmarks/issues.py` takes 81 real issues from 12 projects, such as Django, matplotlib
and pytest, and searches the code as it was before the fix. A result is right if the project's
own fix changed that function or file. These issues were not used to choose the rules.

| | Right function first | Right function in the first 5 | Right file in the first 5 |
|---|---|---|---|
| Searching for the title | 16% | 41% | 64% |
| **RepoMind** | **27%** | **54%** | **75%** |

So the right place is often in the list, but not always. Many misses are one function away from
the right one, which is why RepoMind shows whole files. The issues are part of
[SWE-bench Lite](https://github.com/SWE-bench/SWE-bench) (MIT license).

There is no such collection for the other languages, so `python benchmarks/issues.py --set fixes`
uses 234 bugs from 16 projects, such as Vue, Mockito, Prometheus and Redis. They are described by
the commit that fixed them, without the ones that name the function:

| | Right function in the first 5 | Right file in the first 5 |
|---|---|---|
| C | 88% | 94% |
| Go | 69% | 81% |
| TypeScript | 56% | 79% |
| Java | 54% | 71% |
| C++ | 42% | 81% |
| JavaScript | 35% | 69% |

Commits are written by people who know the solution, and some languages have few examples (C has
16, JavaScript 26), so take these numbers as a rough guide.

`python benchmarks/run.py` does the same for 40 questions in plain English: 72% have the right
code in the first 5. CI fails if one of these scores drops.

## Settings

| Environment variable | Default | Meaning |
|---|---|---|
| `REPOMIND_AI_URL` | `http://localhost:11434/v1` | Any OpenAI-compatible service |
| `REPOMIND_AI_MODEL` | `qwen2.5-coder:3b` | Name of the model |
| `REPOMIND_AI_KEY` | none | Key, if the service needs one |
| `REPOMIND_AI_CONTEXT` | `4096` | Longest prompt plus answer, in tokens |
| `REPOMIND_GITHUB_TOKEN` | none | Read more from GitHub than visitors can, about 30 issues an hour. The token needs no permissions |
| `REPOMIND_DATA` | `.repomind` in your home folder | Where indexes are kept |

To share one AI with a group, put [api-gateway](https://github.com/aashvi0722/api-gateway) in
front of it. Every member then gets a key with a budget:

```sh
REPOMIND_AI_URL=http://localhost:8080/v1
REPOMIND_AI_KEY=gw_...
```

If the AI does not run on your computer, the code that fits a question is sent to it.

### If the AI does not run on your graphics card

Ollama can use only the processor instead. This is slower, but works on every computer:

```sh
ollama run qwen2.5-coder:3b
>>> /set parameter num_gpu 0
>>> /save coder-cpu
>>> /bye
```

Then set `REPOMIND_AI_MODEL` to `coder-cpu`.

## Safety

A repository can contain anything, so RepoMind treats it as untrusted:

- Its code is only read, and never run.
- Only `https://github.com` can be downloaded from. Your GitHub login is never used.
- Links inside a repository cannot reach your own files.
- Downloads have a time and size limit, and are deleted after indexing.
- Issues, code and answers are shown as plain text, never as HTML. The page loads nothing from
  other websites, so hidden instructions in the code cannot send your data away.
- The page can only be opened on your own computer, and other websites that are open in your
  browser cannot use it.

AI answers can be wrong, even if every name in them exists. In our tests, small models explained
issues well, but made mistakes when they followed code over several steps. Always check them in
the code. If your computer has 16 GB of memory, a larger model such as `qwen2.5-coder:7b` may do
better: set it with `REPOMIND_AI_MODEL`.

## Project layout

```
src/repomind/issues.py     reads issues and projects from GitHub
src/repomind/source.py     downloads projects and reads files
src/repomind/languages.py  finds the functions and classes of every language
src/repomind/chunking.py   splits files into pieces for the search
src/repomind/index.py      saves and searches the index
src/repomind/ranking.py    decides which code an issue is about
src/repomind/ai.py         talks to the AI
src/repomind/citations.py  checks answers against the code
src/repomind/tutor.py      keeps answers from giving the fix away
src/repomind/service.py    combines the parts above
src/repomind/server.py     web server, only for this computer
src/repomind/web/          web page, in plain HTML, CSS and JavaScript
src/repomind/cli.py        command line
benchmarks/                measures the results
```

## Contributing

Contributions are welcome, also if this is your first one: see [CONTRIBUTING.md](CONTRIBUTING.md).
If RepoMind showed the wrong code for an issue, please
[tell me](https://github.com/aashvi0722/repomind/issues/new/choose). Such examples make it better.

## License

[MIT](LICENSE). The fonts [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) and
[IBM Plex Sans](https://github.com/IBM/plex) are included under the SIL Open Font License.
