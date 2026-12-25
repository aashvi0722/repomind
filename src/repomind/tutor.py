"""Keeps the AI from doing the user's work.

People learn little from a finished fix, and those of small models are often wrong. Asking a
small model not to write one is not enough, so its answer ends here as soon as it does.
"""

import re
from collections.abc import Iterator

STOPPED = (
    "RepoMind stopped the AI here, because it began to write the fix. That part is yours. "
    "Read the code it mentions, and ask about any line that is unclear."
)

MAX_CODE_LINES = 5  # Enough for an example, but not for a rewritten function.
MAX_START = 60  # How much of a line is needed to see where it is going.

_FIX = re.compile(
    r"[\W\d]*(?:"
    r"(?:in order )?to (?:fix|solve|resolve|address)\b"
    r"|(?:the|a|one|possible|suggested)?\s*(?:possible |simple )?(?:fix|solution)\b"
    r"|here\W?(?:s| is)\b.*\b(?:how|fix|modif|updated|corrected|solution)"
    r"|(?:you|we) (?:can|could|should|need to) (?:then )?(?:fix|modify|change|add|update)\b"
    r"|(?:add|modify|update|change|replace) (?:a|an|the)\b"
    r")",
    re.IGNORECASE,
)


def without_fix(parts: Iterator[str]) -> Iterator[str]:
    """Pass an answer on while it is written, up to the point where it becomes a fix."""
    has_text = False
    for piece in _pieces(parts):
        is_long_code = piece.startswith("```") and piece.count("\n") > MAX_CODE_LINES + 1
        # If the answer starts like this, the user has asked for it. Hints are fine then.
        if is_long_code or (has_text and _FIX.match(piece)):
            yield f"\n\n{STOPPED}" if has_text else STOPPED
            return
        has_text = has_text or bool(piece.strip())
        yield piece


def _pieces(parts: Iterator[str]) -> Iterator[str]:
    """Cut an answer so that the start of every line, and all code, stays in one piece."""
    waiting = ""
    is_start = True
    for part in parts:
        waiting += part
        while waiting:
            if is_start and waiting.lstrip(" ").startswith("```"):
                waiting = waiting.lstrip(" ")
                end = waiting.find("\n```", 3)
                is_whole = end >= 0
                if not is_whole and waiting.count("\n") <= MAX_CODE_LINES + 1:
                    break
                cut = end + 4 if is_whole else len(waiting)
                yield waiting[:cut]
                waiting = waiting[cut:]
                is_start = False
                continue
            end = waiting.find("\n")
            if is_start and end < 0 and len(waiting) < MAX_START:
                break
            cut = end + 1 if end >= 0 else len(waiting)
            yield waiting[:cut]
            waiting = waiting[cut:]
            is_start = end >= 0
    if waiting:
        yield waiting
