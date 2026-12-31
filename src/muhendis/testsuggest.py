"""Tests to add after a fix: reads a unified diff of Python changes and proposes test cases for each changed
function, from what the changed lines do: both sides of every comparison with a number, None and empty inputs that
the fix now handles, every exception it raises, and each branch it added. It also says whether the existing tests
call the function at all. The output is a pytest skeleton for a person to finish; nothing is run or committed.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass
class Suggestion:
    file: str
    function: str
    cases: list[str] = field(default_factory=list)
    tested_by: list[str] = field(default_factory=list)


def changed_lines(diff: str) -> dict[str, set[int]]:
    """New-file line numbers added or changed, per .py file."""
    out: dict[str, set[int]] = {}
    cur, line = None, 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            name = raw[4:].strip()
            name = name[2:] if name.startswith("b/") else name
            cur = name if name.endswith(".py") and name != "/dev/null" else None
            continue
        m = HUNK.match(raw)
        if m:
            line = int(m.group(1))
            continue
        if cur is None or raw.startswith("--- "):
            continue
        if raw.startswith("+"):
            out.setdefault(cur, set()).add(line)
            line += 1
        elif raw.startswith("-"):
            out.setdefault(cur, set()).add(line)          # a deletion touches the line now in its place
        else:
            line += 1
    return out


def _functions(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def _name(n: ast.AST) -> str:
    try:
        return ast.unparse(n)
    except Exception:  # pragma: no cover - ast.unparse handles every node the parser makes
        return "value"


def _cases(fn: ast.AST, lines: set[int]) -> list[str]:
    cases: list[str] = []

    def touched(n: ast.AST) -> bool:
        return getattr(n, "lineno", -1) in lines

    for n in ast.walk(fn):
        if not touched(n):
            continue
        if isinstance(n, ast.Compare):
            left = _name(n.left)
            for op, right in zip(n.ops, n.comparators, strict=True):
                if isinstance(right, ast.Constant) and isinstance(right.value, (int, float)) \
                        and not isinstance(right.value, bool):
                    v = right.value
                    step = 1 if isinstance(v, int) else 0.01
                    sym = {ast.Gt: ">", ast.GtE: ">=", ast.Lt: "<", ast.LtE: "<=", ast.Eq: "==", ast.NotEq: "!="}
                    s = sym.get(type(op), "?")
                    cases.append(f"boundary of `{left} {s} {v}`: {left} = {v - step}, {v} and {v + step}")
                elif isinstance(right, ast.Constant) and right.value is None:
                    cases.append(f"`{left}` is None (the fix checks for it)")
                elif isinstance(op, (ast.In, ast.NotIn)):
                    cases.append(f"`{left}` both inside and outside `{_name(right)}`")
        elif isinstance(n, ast.Raise) and n.exc is not None:
            exc = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
            cases.append(f"raises {_name(exc)}: `with pytest.raises({_name(exc)})` for the input that reaches it")
        elif isinstance(n, ast.If):
            test = _name(n.test)
            if isinstance(n.test, ast.UnaryOp) and isinstance(n.test.op, ast.Not):
                cases.append(f"empty or falsy `{_name(n.test.operand)}` (\"\", [], 0, None)")
            else:
                cases.append(f"branch taken and not taken: `if {test}`")
        elif isinstance(n, ast.ExceptHandler):
            err = _name(n.type) if n.type else "an error"
            cases.append(f"the error path: make the call inside the try raise {err}")
        elif isinstance(n, ast.Call) and _name(n.func) in ("len", "min", "max", "sum", "sorted"):
            cases.append(f"`{_name(n)}` with an empty collection and with one item")
    seen: list[str] = []
    for c in cases:
        if c not in seen:
            seen.append(c)
    return seen


def tests_calling(root: Path, func: str) -> list[str]:
    out = []
    rx = re.compile(rf"\b{re.escape(func)}\s*\(")
    for f in sorted(Path(root).rglob("test*.py")):
        if any(p in (".git", ".venv", "node_modules") for p in f.parts):
            continue
        if rx.search(f.read_text(encoding="utf-8", errors="ignore")):
            out.append(str(f.relative_to(root)))
    return out


def suggest(root: Path, diff: str) -> list[Suggestion]:
    root = Path(root)
    out = []
    for rel, lines in changed_lines(diff).items():
        path = root / rel
        if not path.exists() or "test" in Path(rel).name:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in _functions(tree):
            span = set(range(fn.lineno, (fn.end_lineno or fn.lineno) + 1))
            hit = lines & span
            if not hit:
                continue
            cases = _cases(fn, hit) or ["the input that showed the bug, and one normal input"]
            out.append(Suggestion(rel, fn.name, cases, tests_calling(root, fn.name)))
    return out


def skeleton(suggestions: list[Suggestion]) -> str:
    out = ["import pytest", ""]
    for s in suggestions:
        mod = s.file[:-3].replace("/", ".").removeprefix("src.")
        out += [f"from {mod} import {s.function}  # noqa: E402", ""]
    for s in suggestions:
        out.append("")
        out.append(f"# {s.file}: {s.function} - "
                   + (f"already called in {', '.join(s.tested_by)}" if s.tested_by else "no test calls it yet"))
        for k, c in enumerate(s.cases, 1):
            out += [f"def test_{s.function}_{k}():", f'    """{c}"""', "    pytest.skip(\"write this case\")", ""]
    return "\n".join(out).rstrip() + "\n"


def report(suggestions: list[Suggestion]) -> str:
    if not suggestions:
        return "No changed Python functions in the diff.\n"
    out = []
    for s in suggestions:
        out.append(f"{s.file}::{s.function}  "
                   + (f"(called in {', '.join(s.tested_by)})" if s.tested_by else "(no test calls it)"))
        out += [f"  - {c}" for c in s.cases]
    return "\n".join(out) + "\n"
