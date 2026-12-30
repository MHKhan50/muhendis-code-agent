"""Asks a local model for a fix as a unified diff, given the bug, the failing tests and the suspect code, then hands
the diff to fixcheck. The model's diff is never applied to the real tree; only a fix that passes the check is
reported, with the branch name and a pull-request description for a person to open."""

from __future__ import annotations

import re

from .fixcheck import Verdict, check_fix
from .repro import TestRun
from .suspects import Suspect
from .triage import Bug

SYSTEM = """You fix bugs. Reply with one unified diff (--- a/path, +++ b/path, @@ hunks) and nothing else.
Change as little as possible. Do not edit tests."""


def prompt(bug: Bug, run: TestRun, sus: list[Suspect]) -> str:
    fails = "\n".join(
        f"- {t}: {msg.strip().splitlines()[0] if msg.strip() else ''}" for t, msg in list(run.failed.items())[:5]
    )
    code = "\n\n".join(f"{s.frame.file} (in {s.frame.func}):\n{s.context}" for s in sus[:3])
    return (
        f"Bug: {bug.title}\nException: {bug.exception} {bug.message}\nExpected: {bug.expected}\n"
        f"Actual: {bug.actual}\n\nFailing tests:\n{fails}\n\nSuspect code (line numbers on the left):\n{code}"
    )


def extract_diff(reply: str) -> str:
    m = re.search(r"```(?:diff|patch)?\n(.*?)```", reply, re.S)
    text = m.group(1) if m else reply
    start = text.find("--- ")
    return text[start:] if start >= 0 else ""


def touches_tests(diff: str) -> bool:
    return any(
        re.match(r"^\+\+\+ b/(.*/)?tests?/", ln) or re.match(r"^\+\+\+ b/(.*/)?test_", ln) for ln in diff.splitlines()
    )


def propose(llm, root, bug: Bug, run: TestRun, sus: list[Suspect], tries: int = 2) -> tuple[str, Verdict]:
    user = prompt(bug, run, sus)
    last = Verdict(False, reason="no diff returned")
    diff = ""
    for _ in range(tries):
        diff = extract_diff(llm.chat(SYSTEM, user, max_tokens=800))
        if not diff:
            continue
        if touches_tests(diff):
            last = Verdict(False, reason="the fix edits tests; refused")
            user += "\n\nYour diff edited tests. Fix the code, not the tests."
            continue
        last = check_fix(root, diff, run)
        if last.accepted:
            break
        user += f"\n\nYour diff was rejected: {last.reason}. Try again."
    return diff, last


def pr_text(bug: Bug, v: Verdict, branch: str = "muhendis/fix") -> str:
    return (
        f"## Fix: {bug.title}\n\nBranch `{branch}`.\n\n- Fixes: {', '.join(v.fixed)}\n- Broken: none\n"
        f"- Checked by running the full test suite before and after the change.\n"
    )
