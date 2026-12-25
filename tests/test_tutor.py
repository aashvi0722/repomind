import pytest

from repomind.tutor import MAX_CODE_LINES, STOPPED, without_fix


def run(text: str, size: int = 4) -> str:
    return "".join(without_fix(text[i : i + size] for i in range(0, len(text), size)))


# The first four come from real answers of a small model.
@pytest.mark.parametrize(
    "fix",
    [
        "To fix, you should unset REQUESTS_CA_BUNDLE or ensure it doesn't point to a file.",
        "To fix this, you could add a check to ensure verify is not None.",
        "Here\u2019s how you can modify the merge_environment_settings function:",
        "Add a check before setting verify:",
        "**Solution:** use `x`.",
        "2. You should change the order.",
        "```python\n" + "x = 1\n" * (MAX_CODE_LINES + 1) + "```\nDone.",
        "```\n" + "x = 1\n" * 500,
    ],
)
@pytest.mark.parametrize("size", [1, 7, 10_000])
def test_stops_before_a_fix(fix: str, size: int) -> None:
    assert run(f"The value is replaced.\n\n{fix}\nMore.", size) == (
        f"The value is replaced.\n\n\n\n{STOPPED}"
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Short",
        "First, `verify` is read.\nThen the fixed value is added to the list.\n\n- Yes\n- No\n",
        "A normal line that is much longer than sixty characters, to fix nothing at all.\nEnd",
        "Like this:\n```python\nsession.verify = False\n```\nThen it is ignored.",
        "Like this:\n```\n" + "x\n" * MAX_CODE_LINES + "```",
        "Unfinished:\n```\nx = 1",
        "To fix this yourself, look at line 855 first.\nThen at line 865.",
    ],
)
@pytest.mark.parametrize("size", [1, 7, 10_000])
def test_leaves_explanations_alone(text: str, size: int) -> None:
    assert run(text, size) == text


def test_a_rewritten_function_is_never_the_whole_answer() -> None:
    assert run("```\n" + "x\n" * 50 + "```") == STOPPED


def test_words_still_arrive_early() -> None:
    parts = without_fix(iter(["This line says something, and it is long enough. " * 2, "a", "b"]))
    assert next(parts).startswith("This line")
    assert list(parts) == ["a", "b"]


def test_stops_the_ai_as_well() -> None:
    def answer():
        yield "Because.\nTo fix this, do something that takes the AI another long minute.\n"
        raise AssertionError("The AI was asked for more.")

    assert "".join(without_fix(answer())).endswith(STOPPED)
