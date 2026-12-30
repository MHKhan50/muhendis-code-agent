"""Checks a proposed fix (a unified diff, written by a person or a model) the way a reviewer would: apply it to a
throw-away copy on a new branch, run the tests, and accept it only if every test that failed because of the bug now
passes and no test that passed before now fails. The original working tree is never touched and nothing is pushed.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .repro import TestRun, run_tests


@dataclass
class Verdict:
    accepted: bool
    fixed: list[str] = field(default_factory=list)
    still_failing: list[str] = field(default_factory=list)
    broken: list[str] = field(default_factory=list)          # passed before, fail after
    reason: str = ""


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)


def check_fix(root: Path, diff: str, before: TestRun | None = None, branch: str = "muhendis/fix") -> Verdict:
    root = Path(root)
    before = before or run_tests(root)
    with tempfile.TemporaryDirectory() as d:
        work = Path(d) / "work"
        shutil.copytree(root, work, ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache"))
        if not (work / ".git").exists():
            _git(work, "init", "-q")
            _git(work, "add", "-A")
            _git(work, "-c", "user.email=m@local", "-c", "user.name=muhendis", "commit", "-qm", "base")
        _git(work, "checkout", "-q", "-b", branch)
        patch = Path(d) / "fix.diff"
        patch.write_text(diff if diff.endswith("\n") else diff + "\n", encoding="utf-8")
        ok = _git(work, "apply", "--check", str(patch))
        if ok.returncode != 0:
            return Verdict(False, reason="the diff does not apply: " + ok.stderr.strip().splitlines()[0])
        _git(work, "apply", str(patch))
        after = run_tests(work)
    was_bad = set(before.failed) | set(before.errors)
    now_bad = set(after.failed) | set(after.errors)
    v = Verdict(False, sorted(was_bad - now_bad), sorted(was_bad & now_bad), sorted(before.passed & now_bad))
    if not was_bad:
        v.reason = "nothing was failing before the fix: write a failing test for the bug first"
    elif v.broken:
        v.reason = f"breaks {len(v.broken)} test(s) that passed before"
    elif v.still_failing:
        v.reason = f"{len(v.still_failing)} failing test(s) still fail"
    else:
        v.accepted, v.reason = True, f"fixes {len(v.fixed)} failing test(s) and breaks none"
    return v
