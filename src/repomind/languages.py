"""Finds the functions and classes in source files.

Python files are read with Python's own parser, and other languages with tree-sitter, which
editors use as well. It copes with broken code, and never runs any of it.
"""

import ast
import importlib
import logging
import re
import warnings
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import PurePosixPath

from tree_sitter import Language, Node, Parser

# Functions stay whole, unless they are too long. Then the functions inside are found, too.
MAX_LINES = 100
MAX_DEPTH = 150  # Of nested code, before the rest is treated as text.

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Definition:
    """A function or class, and the ones inside it."""

    name: str
    kind: str  # function, method or class
    start: int  # Line numbers start at 1, and end is included.
    end: int
    inner: "tuple[Definition, ...]" = ()


@dataclass(frozen=True)
class Grammar:
    """How the syntax tree of a language names its parts."""

    module: str
    function: str = "language"
    functions: frozenset[str] = frozenset()
    classes: frozenset[str] = frozenset()
    # Parts that belong to the definition inside them, such as "export" or "template <...>".
    wrappers: frozenset[str] = frozenset()
    # Finds the name if the definition has no part called "name".
    find_name: Callable[[Node], str] = field(default=lambda _: "")


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


def _text(node: Node | None) -> str:
    return (node.text or b"").decode(errors="replace") if node else ""


# ---- JavaScript and TypeScript ----

_FUNCTION_VALUES = _words("arrow_function function_expression function generator_function class")
_TEST_CALLS = _words("describe it test suite context")


def _script_name(node: Node) -> str:
    """Find names that are not part of the function itself, such as "add = () => ..."."""
    match node.type:
        case "variable_declarator" | "public_field_definition" | "field_definition":
            name, value = node.child_by_field_name("name"), node.child_by_field_name("value")
            name = name or node.child_by_field_name("property")
        case "assignment_expression":
            name, value = node.child_by_field_name("left"), node.child_by_field_name("right")
        case "pair":
            name, value = node.child_by_field_name("key"), node.child_by_field_name("value")
        case "call_expression":
            return _test_name(node)
        case _:
            return ""
    if not value or value.type not in _FUNCTION_VALUES:
        return ""
    path = _text(name).strip("\"'#").removeprefix("module.").removeprefix("exports.")
    return path.replace(".prototype.", ".") if re.fullmatch(r"[\w$.]+", path) else ""


def _test_name(node: Node) -> str:
    """Tests are calls with a description: it("adds numbers", () => ...)."""
    called = _text(node.child_by_field_name("function")).partition(".")[0]
    arguments = node.child_by_field_name("arguments")
    if called not in _TEST_CALLS or not arguments or len(arguments.named_children) < 2:
        return ""
    title = arguments.named_children[0]
    if title.type not in ("string", "template_string"):
        return ""
    return " ".join(_text(title).strip("\"'`").split())[:80].replace(".", " ")


_JAVASCRIPT = Grammar(
    module="tree_sitter_javascript",
    functions=_words(
        "function_declaration generator_function_declaration method_definition "
        "variable_declarator field_definition assignment_expression pair call_expression"
    ),
    classes=_words("class_declaration"),
    wrappers=_words(
        "export_statement lexical_declaration variable_declaration expression_statement"
    ),
    find_name=_script_name,
)


def _typescript(function: str) -> Grammar:
    return Grammar(
        module="tree_sitter_typescript",
        function=function,
        functions=_JAVASCRIPT.functions | {"public_field_definition"},
        classes=_JAVASCRIPT.classes
        | _words(
            "abstract_class_declaration interface_declaration enum_declaration "
            "type_alias_declaration internal_module module"
        ),
        wrappers=_JAVASCRIPT.wrappers | {"ambient_declaration"},
        find_name=_script_name,
    )


# ---- Java ----

_JAVA = Grammar(
    module="tree_sitter_java",
    functions=_words("method_declaration constructor_declaration compact_constructor_declaration"),
    classes=_words(
        "class_declaration interface_declaration enum_declaration record_declaration "
        "annotation_type_declaration"
    ),
)

# ---- Go ----


def _go_name(node: Node) -> str:
    """Put the type in front of a method: func (s *Server) Run() becomes Server.Run."""
    receiver = re.search(
        r"([A-Za-z_]\w*)\s*(?:\[.*\])?\s*\)$", _text(node.child_by_field_name("receiver"))
    )
    name = _text(node.child_by_field_name("name"))
    return f"{receiver[1]}.{name}" if receiver else name


_GO = Grammar(
    module="tree_sitter_go",
    functions=_words("function_declaration method_declaration"),
    classes=_words("type_spec type_alias"),
    wrappers=_words("type_declaration"),
    find_name=_go_name,
)

# ---- C and C++ ----


_CPP_TESTS = _words("TEST TEST_F TEST_P TYPED_TEST TYPED_TEST_P")


def _cpp_name(node: Node) -> str:
    """The name is inside of pointers and parameters: int *Shop::total(int tax)."""
    if node.type.endswith("_specifier") and not node.child_by_field_name("body"):
        return ""  # Only mentions a type, such as "struct shop *open".
    inside: Node | None = node
    for _ in range(MAX_DEPTH):
        following = inside.child_by_field_name("declarator") if inside else None
        if not following and inside and inside.type.endswith("reference_declarator"):
            following = inside.named_children[-1] if inside.named_children else None
        if not following:
            break
        inside = following
    if node.type == "function_definition" and inside is not node:
        name = _text(inside)
    else:
        name = _text(node.child_by_field_name("name"))
    if name in _CPP_TESTS and inside and inside.parent:
        # TEST(ShopTest, AddsTax) { ... } looks like a function with two parameters.
        return ".".join(re.findall(r"\w+", _text(inside.parent.child_by_field_name("parameters"))))
    while "operator" not in name and name != (shorter := re.sub(r"<[^<>]*>", "", name)):
        name = shorter
    name = re.sub(r"\s*::\s*", ".", name).strip()
    # Macros can make other code look like a function. What is inside is still found.
    if "NAMESPACE" in name and node.type != "preproc_function_def":
        return ""
    is_name = re.fullmatch(r"[\w.]*~?\w+|[\w.]*\boperator.*", name) and name != "namespace"
    return name if is_name else ""


_CPP = Grammar(
    module="tree_sitter_cpp",
    functions=_words("function_definition preproc_function_def"),
    classes=_words("class_specifier struct_specifier union_specifier enum_specifier"),
    wrappers=_words("template_declaration type_definition"),
    find_name=_cpp_name,
)

_GRAMMARS = {
    ".js": _JAVASCRIPT, ".jsx": _JAVASCRIPT, ".mjs": _JAVASCRIPT, ".cjs": _JAVASCRIPT,
    ".ts": _typescript("language_typescript"), ".mts": _typescript("language_typescript"),
    ".cts": _typescript("language_typescript"), ".tsx": _typescript("language_tsx"),
    ".java": _JAVA,
    ".go": _GO,
    ".c": _CPP, ".h": _CPP, ".cc": _CPP, ".cpp": _CPP, ".cxx": _CPP,
    ".hh": _CPP, ".hpp": _CPP, ".hxx": _CPP,
}  # fmt: skip

SUFFIXES = (".py", *_GRAMMARS)

_NAMES = {
    "Python": ".py", "JavaScript": ".js .jsx .mjs .cjs", "TypeScript": ".ts .mts .cts .tsx",
    "Java": ".java", "Go": ".go", "C": ".c .h", "C++": ".cc .cpp .cxx .hh .hpp .hxx",
}  # fmt: skip
_LANGUAGES = {suffix: name for name, suffixes in _NAMES.items() for suffix in suffixes.split()}


def language_of(path: str) -> str:
    return _LANGUAGES[PurePosixPath(path).suffix]


# Words that are so common in code that they explain nothing.
KEYWORDS = _words(
    "abstract async await bool boolean break case catch char class const continue def default "
    "define defer delete double elif else enum err except export extends extern false final "
    "finally float func function implements import include inline int interface lambda let long "
    "namespace new nil none null number object override package private protected public raise "
    "range return self short signed size_t static std string struct super switch template this "
    "throw throws true try type typedef typename typeof undefined union unsigned using var "
    "virtual void volatile yield"
)

_TEST_FOLDERS = _words("test tests __tests__ spec specs e2e testdata unittests")
_TEST_FILE = re.compile(
    r"test_.*|conftest\.py|.*[._-](?:test|tests|spec|unittest)\.\w+|(?:.*[a-z0-9])?(?:Test|Tests|TestCase|IT)\.java"
)


def is_test(path: str) -> bool:
    *folders, name = path.split("/")
    return not _TEST_FOLDERS.isdisjoint(folders) or bool(_TEST_FILE.fullmatch(name))


def definitions(path: str, text: str) -> tuple[Definition, ...] | None:
    """Find what a file defines. Returns None if it can only be read as text."""
    suffix = PurePosixPath(path).suffix
    if suffix == ".py":
        return _python(text)
    grammar = _GRAMMARS[suffix]
    parser = _parser(grammar.module, grammar.function)
    if not parser:
        return None
    lines = text.split("\n")
    root = parser.parse(text.encode()).root_node
    return tuple(_walk(root, grammar, lines, "", 0))


@cache
def _parser(module: str, function: str) -> Parser | None:
    try:
        return Parser(Language(getattr(importlib.import_module(module), function)()))
    except ImportError as error:  # Some computers block parts that they do not know.
        log.warning("%s cannot be used, so its files are read as text: %s", module, error)
        return None


def _walk(
    node: Node, grammar: Grammar, lines: list[str], owner: str, depth: int
) -> Iterator[Definition]:
    if depth > MAX_DEPTH:
        return
    for child in node.named_children:
        is_class = child.type in grammar.classes
        name = ""
        if is_class or child.type in grammar.functions:
            name = grammar.find_name(child) or _plain_name(child, grammar)
        if not name:
            yield from _walk(child, grammar, lines, owner, depth + 1)
            continue
        start, end = _span(child, grammar, lines)
        inner: tuple[Definition, ...] = ()
        if is_class or end - start >= MAX_LINES:
            inner = tuple(_walk(child, grammar, lines, f"{owner}{name}.", depth + 1))
        kind = "class" if is_class else "method" if owner or "." in name else "function"
        yield Definition(owner + name, kind, start, end, inner)


def _plain_name(node: Node, grammar: Grammar) -> str:
    # The special parts of a language only count if find_name accepts them.
    if node.type in ("variable_declarator", "pair", "field_definition", "public_field_definition"):
        return ""
    return "" if grammar is _CPP else _text(node.child_by_field_name("name")).strip("\"'#")


def _span(node: Node, grammar: Grammar, lines: list[str]) -> tuple[int, int]:
    """Include wrappers, and the comments and annotations directly above."""
    while node.parent and node.parent.type in grammar.wrappers:
        node = node.parent
    start = node.start_point[0] + 1
    while start > 1 and lines[start - 2].lstrip().startswith(("//", "/*", "*", "@")):
        start -= 1
    # Some parts end at the start of the next line.
    end = node.end_point[0] + (1 if node.end_point[1] else 0)
    return start, max(start, end)


# ---- Python ----


def _python(text: str) -> tuple[Definition, ...] | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # Such as odd escapes in the project's code.
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None  # Python 2, templates and broken files.
    return tuple(_python_body(tree.body, text.split("\n"), ""))


def _python_body(body: list[ast.stmt], lines: list[str], owner: str) -> Iterator[Definition]:
    """Find functions and classes, also inside blocks such as "if" and "try"."""
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            kind = "method" if owner else "function"
            yield Definition(owner + node.name, kind, *_python_span(node, lines))
        elif isinstance(node, ast.ClassDef):
            name = owner + node.name
            inner = tuple(_python_body(node.body, lines, f"{name}."))
            yield Definition(name, "class", *_python_span(node, lines), inner)
        else:
            for part in ("body", "orelse", "finalbody"):
                yield from _python_body(getattr(node, part, []), lines, owner)
            for part in [*getattr(node, "handlers", []), *getattr(node, "cases", [])]:
                yield from _python_body(part.body, lines, owner)


def _python_span(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, lines: list[str]
) -> tuple[int, int]:
    """Include decorators, and the comment directly above."""
    start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    while start > 1 and lines[start - 2].lstrip().startswith("#"):
        start -= 1
    return start, node.end_lineno or node.lineno
