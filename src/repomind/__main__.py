"""Lets "python -m repomind" do the same as "repomind"."""

import sys

from repomind.cli import main

if __name__ == "__main__":
    sys.exit(main())
