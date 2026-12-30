"""Runs the project's tests and reads the result from pytest's JUnit XML, so "which tests fail, where and why" comes
from the run itself rather than from screen output."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TestRun:
    passed: set[str] = field(default_factory=set)
    failed: dict[str, str] = field(default_factory=dict)  # test id -> failure text
    errors: dict[str, str] = field(default_factory=dict)
    returncode: int = 0

    @property
    def ok(self) -> bool:
        return not self.failed and not self.errors


def run_tests(root: Path, args: list[str] | None = None, timeout: int = 600) -> TestRun:
    with tempfile.TemporaryDirectory() as d:
        xml = Path(d) / "junit.xml"
        root = Path(root).resolve()
        own = next(
            (root / n for n in ("pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg") if (root / n).exists()), None
        )
        if own is None:  # never pick up a config from a parent folder: ids must be stable
            own = Path(d) / "pytest.ini"
            own.write_text("[pytest]\n")
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--rootdir={root}",
            "-c",
            str(own),
            f"--junitxml={xml}",
            *(args or []),
        ]
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=timeout)
        run = TestRun(returncode=proc.returncode)
        if not xml.exists():
            run.errors["<collection>"] = (proc.stdout + proc.stderr)[-4000:]
            return run
        for case in ET.parse(xml).getroot().iter("testcase"):
            tid = f"{case.get('classname')}::{case.get('name')}"
            fail = case.find("failure")
            err = case.find("error")
            if fail is not None:
                run.failed[tid] = (fail.get("message") or "") + "\n" + (fail.text or "")
            elif err is not None:
                run.errors[tid] = (err.get("message") or "") + "\n" + (err.text or "")
            elif case.find("skipped") is None:
                run.passed.add(tid)
        return run


def write_regression_test(root: Path, bug_id: str, snippet: str, expected: str) -> Path:
    """A regression test from the reporter's own snippet: the last line is the call, `expected` its value. Written
    only when both are given; it should fail before the fix and pass after."""
    lines = [ln for ln in snippet.strip().splitlines() if ln.strip() and not ln.lstrip().startswith(">>>")]
    if not lines or not expected:
        raise ValueError("need a reproduction snippet and an expected value")
    body = "\n    ".join(lines[:-1])
    call = lines[-1].strip()
    name = bug_id.lower().replace("-", "_")
    test = (
        f'"""Regression test for {bug_id}, from the bug report."""\n\n\ndef test_{name}():\n'
        + (f"    {body}\n" if body else "")
        + f"    assert ({call}) == {expected}\n"
    )
    path = Path(root) / "tests" / f"test_regression_{bug_id.lower().replace('-', '_')}.py"
    path.parent.mkdir(exist_ok=True)
    path.write_text(test, encoding="utf-8")
    return path
