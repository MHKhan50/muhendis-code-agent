"""Where is the bug when there is no traceback? Spectrum-based fault localisation.

Every test is run once with a line tracer. A line run by the failing tests and rarely by the passing ones is a
likely home of the bug; Ochiai's formula turns that into a score:

    score(line) = failed(line) / sqrt(total_failed * (failed(line) + passed(line)))

This is the standard technique in the fault-localisation literature (Abreu et al. 2007; Jones and Harrold 2005).
It needs only the project's own tests and the standard library: a small pytest plugin records which project lines
each test runs (``sys.settrace``), so there is no dependency on coverage.py. Results on seeded bugs:
eval/localise_bench.py.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

PLUGIN = r"""
import json, os, sys, threading
ROOT = os.path.realpath(os.environ["MUHENDIS_ROOT"])
SKIP = ("/tests/", "/test_", "conftest.py", "/.venv/", "/site-packages/")
_cov, _cur, _out = {}, [None], {}

def _inside(path):
    if not path or path.startswith("<"):
        return False
    p = os.path.realpath(path)
    return p.startswith(ROOT + os.sep) and not any(s in p for s in SKIP)

_keep = {}
def _tracer(frame, event, arg):
    code = frame.f_code
    k = _keep.get(code.co_filename)
    if k is None:
        k = _keep[code.co_filename] = _inside(code.co_filename)
    if not k:
        return None
    if event == "line" and _cur[0] is not None:
        _cov[_cur[0]].add((os.path.relpath(os.path.realpath(code.co_filename), ROOT), frame.f_lineno))
    return _tracer

def pytest_runtest_setup(item):
    _cur[0] = item.nodeid
    _cov.setdefault(item.nodeid, set())
    sys.settrace(_tracer); threading.settrace(_tracer)

def pytest_runtest_teardown(item):
    sys.settrace(None); threading.settrace(None)

def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        _out[report.nodeid] = report.outcome

def pytest_sessionfinish(session):
    with open(os.environ["MUHENDIS_SPECTRUM"], "w") as f:
        json.dump({"outcomes": _out, "lines": {t: sorted(v) for t, v in _cov.items()}}, f)
"""


@dataclass
class Ranked:
    file: str
    line: int
    score: float
    failed: int
    passed: int


def spectrum(root: Path, timeout: int = 600) -> tuple[dict[str, str], dict[str, set]]:
    """Runs the tests once; returns (test -> passed/failed, test -> set of (file, line) it ran)."""
    root = Path(root).resolve()
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "muhendis_spectrum.py").write_text(PLUGIN)
        out = Path(d) / "spectrum.json"
        env = {
            **_env(),
            "MUHENDIS_ROOT": str(root),
            "MUHENDIS_SPECTRUM": str(out),
            "PYTHONPATH": d + (":" + _env().get("PYTHONPATH", "") if _env().get("PYTHONPATH") else ""),
        }
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "-p",
                "muhendis_spectrum",
                f"--rootdir={root}",
            ],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if not out.exists():
            return {}, {}
        data = json.loads(out.read_text())
    return data["outcomes"], {t: {tuple(x) for x in v} for t, v in data["lines"].items()}


def _env() -> dict:
    import os

    return dict(os.environ)


def rank(outcomes: dict[str, str], lines: dict[str, set]) -> list[Ranked]:
    failed_tests = [t for t, o in outcomes.items() if o == "failed"]
    nf = len(failed_tests)
    if not nf:
        return []
    ef, ep = defaultdict(int), defaultdict(int)
    for t, o in outcomes.items():
        for ln in lines.get(t, ()):
            if o == "failed":
                ef[ln] += 1
            elif o == "passed":
                ep[ln] += 1
    out = [
        Ranked(f, n, ef[(f, n)] / math.sqrt(nf * (ef[(f, n)] + ep[(f, n)])), ef[(f, n)], ep[(f, n)]) for (f, n) in ef
    ]
    return sorted(out, key=lambda r: (-r.score, r.passed, r.file, r.line))


def position(ranked: list[Ranked], file: str, line: int) -> float | None:
    """1-based rank of a line, ties counted at their average position (the usual, fair convention)."""
    for r in ranked:
        if (r.file, r.line) == (file, line):
            same = [j for j, q in enumerate(ranked) if q.score == r.score]
            return (same[0] + same[-1]) / 2 + 1
    return None


def locate(root: Path, top: int = 10) -> list[Ranked]:
    return rank(*spectrum(root))[:top]


def enclosing(root: Path, file: str, line: int, _cache: dict = {}) -> str:  # noqa: B006 - a deliberate cache
    """Name of the innermost function or method containing a line ('<module>' outside any)."""
    import ast

    key = (str(root), file)
    if key not in _cache:
        spans = []
        try:
            tree = ast.parse((Path(root) / file).read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    spans.append((node.lineno, node.end_lineno or node.lineno, node.name))
        _cache[key] = spans
    inside = [s for s in _cache[key] if s[0] <= line <= s[1]]
    return f"{file}:{min(inside, key=lambda s: s[1] - s[0])[2]}" if inside else f"{file}:<module>"


def rank_functions(root: Path, ranked: list[Ranked]) -> list[tuple[str, float]]:
    """Functions ordered by their most suspicious line: usually the more useful answer for a person."""
    best: dict[str, float] = {}
    for r in ranked:
        f = enclosing(root, r.file, r.line)
        best[f] = max(best.get(f, 0.0), r.score)
    return sorted(best.items(), key=lambda kv: -kv[1])


def function_position(funcs: list[tuple[str, float]], name: str) -> float | None:
    for f, s in funcs:
        if f == name:
            same = [j for j, (_, q) in enumerate(funcs) if q == s]
            return (same[0] + same[-1]) / 2 + 1
    return None
