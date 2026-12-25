# Contributing

Contributions are welcome, also if this is your first one. RepoMind is made for people who are
new to open source, so questions are fine as well: open an issue and ask.

## Set up

You need Python 3.11 or newer, Git, and Node.js for the tests of the web page.

```sh
git clone https://github.com/aashvi0722/repomind.git
cd repomind
python -m venv .venv
.venv\Scripts\activate          # Linux and macOS: source .venv/bin/activate
pip install -e ".[dev]"
```

## Before you open a pull request

```sh
ruff check . && ruff format --check . && mypy && pytest
node --test tests/*.test.mjs
```

- For anything larger than a small fix, open an issue first, so that no work is wasted.
- Add a test that fails without your change.
- Changes to the search need numbers. Run both benchmarks before and after, and put the results
  into the pull request:

  ```sh
  python benchmarks/issues.py --every 3
  python benchmarks/issues.py --set fixes --every 12
  ```

## Good places to start

- **A new language.** Languages with a tree-sitter package need one `Grammar` in
  `src/repomind/languages.py`, colours in `src/repomind/web/highlight.js`, and tests for both.
- **Better results for JavaScript and C++,** which are the weakest languages. `--misses` shows
  what was not found.
