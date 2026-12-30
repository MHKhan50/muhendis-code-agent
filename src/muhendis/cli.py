"""muhendis triage BUG.md [--root .]                 bug, failing tests and suspect code
muhendis regression-test BUG.md --id ISSUE-12      a failing test from the reporter's snippet
muhendis check-fix FIX.diff [--root .]             accept or reject a fix by running the tests
muhendis propose BUG.md [--root .] [--model M]     a local model proposes a fix; only a checked fix is reported
muhendis migrate [--root .] [--apply]              deprecated APIs, and mechanical rewrites
muhendis locate [--root .] [--top 5]               no traceback? rank functions and lines from the tests
"""

from __future__ import annotations

import argparse
from pathlib import Path

from . import fixcheck, migrate, repro, sbfl, suspects, triage


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="muhendis", description="Bug reproduction, fix checking and migration audit")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("triage", "regression-test", "check-fix", "propose", "migrate", "locate"):
        s = sub.add_parser(name)
        if name == "locate":
            s.add_argument("--top", type=int, default=5)
        if name not in ("migrate", "locate"):
            s.add_argument("file", type=Path)
        s.add_argument("--root", type=Path, default=Path("."))
        if name == "regression-test":
            s.add_argument("--id", required=True)
        if name == "propose":
            s.add_argument("--model", default="qwen2.5-coder:7b")
        if name == "migrate":
            s.add_argument("--apply", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "locate":
        return _locate(a.root, a.top)
    if a.cmd == "migrate":
        found = migrate.audit(a.root)
        for f in found:
            print(f"{f.file}:{f.line} [{f.rule}{', automatic' if f.automatic else ''}] {f.message}\n    {f.text}")
        if a.apply:
            print("changed:", ", ".join(migrate.apply(a.root, found)) or "nothing", "- now run the tests")
        print(f"{len(found)} finding(s)")
        return 0
    if a.cmd == "check-fix":
        v = fixcheck.check_fix(a.root, a.file.read_text())
        print(("ACCEPTED: " if v.accepted else "REJECTED: ") + v.reason)
        return 0 if v.accepted else 1
    bug = triage.parse(a.file.read_text(), a.root)
    if a.cmd == "regression-test":
        path = repro.write_regression_test(a.root, a.id, bug.snippet, bug.expected)
        print(f"wrote {path}: run the tests, it should fail until the bug is fixed")
        return 0
    run = repro.run_tests(a.root)
    sus = suspects.find(a.root, bug.frames)
    if a.cmd == "triage":
        print(f"{bug.title}\n{bug.exception}: {bug.message}\nexpected {bug.expected!r}, actual {bug.actual!r}")
        print(f"tests: {len(run.passed)} pass, {len(run.failed)} fail, {len(run.errors)} error")
        for t in run.failed:
            print("  failing:", t)
        for s in sus:
            print(f"\n{s.frame.file}:{s.frame.line} in {s.frame.func}\n{s.context}")
            for c in s.commits:
                print("  last changed:", c)
        if not sus and not run.ok:
            print("\nno project line in the traceback; ranking code by the tests instead:")
            _locate(a.root, 5)
        return 0
    from .llm import Ollama
    from .propose import pr_text, propose

    diff, v = propose(Ollama(a.model), a.root, bug, run, sus)
    print(("ACCEPTED: " if v.accepted else "NO CHECKED FIX: ") + v.reason)
    if v.accepted:
        (a.root / "muhendis_fix.diff").write_text(diff)
        print(pr_text(bug, v))
    return 0 if v.accepted else 1


def _locate(root: Path, top: int) -> int:
    ranked = sbfl.rank(*sbfl.spectrum(root))
    if not ranked:
        print("no failing test: nothing to locate")
        return 1
    print("most suspicious functions (spectrum-based, Ochiai):")
    for name, score in sbfl.rank_functions(root, ranked)[:top]:
        print(f"  {score:.2f}  {name}")
    print("most suspicious lines:")
    for r in ranked[:top]:
        print(f"  {r.score:.2f}  {r.file}:{r.line}  (run by {r.failed} failing, {r.passed} passing tests)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
