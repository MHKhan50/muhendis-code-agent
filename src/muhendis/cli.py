"""muhendis triage BUG.md [--root .]                 bug, failing tests and suspect code
muhendis regression-test BUG.md --id ISSUE-12      a failing test from the reporter's snippet
muhendis check-fix FIX.diff [--root .]             accept or reject a fix by running the tests
muhendis propose BUG.md [--root .] [--model M]     a local model proposes a fix; only a checked fix is reported
muhendis migrate [--root .] [--apply]              deprecated APIs, and mechanical rewrites
muhendis locate [--root .] [--top 5]               no traceback? rank functions and lines from the tests
muhendis issue owner/repo#12 [--out BUG.md]        a GitHub issue as a bug report
muhendis bisect --good v1.2 [--test tests/x.py]    the commit where a test started failing
muhendis map | docs | scan | coverage | flaky | test | upgrades | ci [--root .]
muhendis options BUG.md [-n 3]                     several fixes, each checked by the tests
muhendis review FIX.diff | commit-msg FIX.diff     drafts for a person to post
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
            s.add_argument("--python", help="write a report for moving to this Python version, e.g. 3.13")
    s = sub.add_parser("suggest-tests", help="test cases to add for the functions a fix changed (pytest skeleton)")
    s.add_argument("diff", type=Path, help="the fix as a unified diff (git diff > fix.diff)")
    s.add_argument("--root", type=Path, default=Path("."))
    s.add_argument("--out", type=Path, help="write the pytest skeleton here")
    _more_parsers(sub)
    a = p.parse_args(argv)
    if a.cmd in MORE:
        return _more(a)
    if a.cmd == "locate":
        return _locate(a.root, a.top)
    if a.cmd == "suggest-tests":
        from . import testsuggest

        sug = testsuggest.suggest(a.root, a.diff.read_text(encoding="utf-8"))
        print(testsuggest.report(sug), end="")
        if a.out and sug:
            a.out.write_text(testsuggest.skeleton(sug), encoding="utf-8")
            print(f"skeleton written to {a.out}")
        return 0
    if a.cmd == "migrate":
        found = migrate.audit(a.root)
        if a.python:
            rep = migrate.python_upgrade_report(found, a.python)
            (a.root / f"PYTHON_{a.python}_UPGRADE.md").write_text(rep, encoding="utf-8")
            print(rep.splitlines()[2])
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


MORE = {"issue", "bisect", "map", "docs", "scan", "coverage", "flaky", "test", "upgrades", "ci", "options",
        "review", "commit-msg"}


def _more_parsers(sub) -> None:
    s = sub.add_parser("issue", help="a GitHub issue and its comments as a bug report (GITHUB_TOKEN for private)")
    s.add_argument("ref", help="owner/repo#12 or the issue URL")
    s.add_argument("--out", type=Path, default=Path("BUG.md"))
    s = sub.add_parser("bisect", help="the first commit where a test fails (runs in a temporary worktree)")
    s.add_argument("--good", required=True, help="a commit or tag where it worked")
    s.add_argument("--bad", default="HEAD")
    s.add_argument("--test", help="pytest node id or a shell command (default: all tests)")
    s.add_argument("--root", type=Path, default=Path("."))
    for name, hlp in (("map", "modules, classes, functions and who imports whom (CODEMAP.md)"),
                      ("docs", "API reference draft and missing docstrings (API.md)"),
                      ("scan", "security and lint findings; --github for pull-request annotations"),
                      ("coverage", "line coverage per file, lowest first"),
                      ("flaky", "run the tests several times and list tests that both pass and fail"),
                      ("test", "run the tests for Python, Maven, Gradle (Java/Kotlin), Android (Kotlin), Swift packages, Node (Jest) or Go"),
                      ("upgrades", "dependencies with newer releases (PyPI, npm, Maven Central)"),
                      ("ci", "tests + security (+ coverage) for a pipeline; exit 1 on failure")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--root", type=Path, default=Path("."))
        if name == "scan":
            s.add_argument("--github", action="store_true")
            s.add_argument("--json", action="store_true", help="findings as JSON (for LogTriage --code-scan)")
        if name == "flaky":
            s.add_argument("--runs", type=int, default=5)
        if name == "ci":
            s.add_argument("--min-coverage", type=float)
            s.add_argument("--summary", type=Path, help="also write the Markdown summary here "
                           "(e.g. $GITHUB_STEP_SUMMARY)")
    s = sub.add_parser("options", help="ask a local model for several fixes; keep each one the tests accept")
    s.add_argument("file", type=Path)
    s.add_argument("--root", type=Path, default=Path("."))
    s.add_argument("-n", type=int, default=3)
    s.add_argument("--model", default="qwen2.5-coder:7b")
    for name in ("review", "commit-msg"):
        s = sub.add_parser(name, help="review draft for a diff" if name == "review" else "commit message draft")
        s.add_argument("file", type=Path)
        s.add_argument("--model", help="add a local model's notes (Ollama)")


def _more(a) -> int:
    from . import more

    llm = None
    if getattr(a, "model", None) and a.cmd in ("review", "commit-msg"):
        from .llm import Ollama
        llm = Ollama(a.model)
    if a.cmd == "issue":
        a.out.write_text(more.github_issue(a.ref), encoding="utf-8")
        print(f"written to {a.out}; next: muhendis triage {a.out}")
    elif a.cmd == "bisect":
        r = more.bisect(a.root, a.good, a.bad, a.test)
        if not r["found"]:
            print("no first bad commit found:\n" + r["log"])
            return 1
        print(f"first bad commit {r['commit']} ({r['date']}, {r['author']}): {r['subject']}")
        print("files:", ", ".join(r["files"]))
    elif a.cmd in ("map", "docs"):
        mods = more.code_map(a.root)
        out = a.root / ("CODEMAP.md" if a.cmd == "map" else "API.md")
        out.write_text(more.map_markdown(mods) if a.cmd == "map" else more.docs_draft(mods), encoding="utf-8")
        print(f"{len(mods)} modules; written to {out}")
    elif a.cmd == "scan":
        found = more.scan(a.root)
        if a.json:
            import json
            from dataclasses import asdict
            print(json.dumps([asdict(f) for f in found], indent=1))
            return 1 if any(f.severity == "high" for f in found) else 0
        print(more.annotations(found) if a.github else
              "\n".join(f"{f.file}:{f.line} [{f.severity} {f.rule}] {f.message}" for f in found) or "nothing found")
        return 1 if any(f.severity == "high" for f in found) else 0
    elif a.cmd == "coverage":
        cov = more.coverage(a.root)
        for f, v in cov.items():
            print(f"{v['pct']:5.1f}%  {f}  ({v['covered']}/{v['lines']})"
                  + (f"  missing {v['missing'][:8]}" if v["missing"] else ""))
    elif a.cmd == "flaky":
        bad = more.flaky(a.root, a.runs)
        for t, c in bad.items():
            print(f"FLAKY {t}: passed {c['pass']}, failed {c['fail']} of {a.runs}")
        print(f"{len(bad)} flaky test(s)")
        return 1 if bad else 0
    elif a.cmd == "test":
        run = more.run_any(a.root)
        print(f"{more.detect(a.root)}: {len(run.passed)} pass, {len(run.failed)} fail, {len(run.errors)} error")
        for t in list(run.failed) + list(run.errors):
            print("  failing:", t)
        return 0 if run.ok else 1
    elif a.cmd == "upgrades":
        ups = more.upgrades(a.root)
        for u in ups:
            print(f"{u['ecosystem']:6} {u['name']}: {u['have']} -> {u['latest']}  {u['note']}")
        print(f"{len(ups)} dependencies to look at")
    elif a.cmd == "ci":
        code, text = more.ci(a.root, a.min_coverage)
        print(text)
        if a.summary:
            with open(a.summary, "a", encoding="utf-8") as f:
                f.write(text)
        return code
    elif a.cmd == "options":
        from .llm import Ollama
        bug = triage.parse(a.file.read_text(), a.root)
        run = repro.run_tests(a.root)
        opts = more.fix_options(Ollama(a.model), a.root, bug, run, suspects.find(a.root, bug.frames), a.n)
        for i, (diff, v) in enumerate(opts, 1):
            (a.root / f"muhendis_fix_{i}.diff").write_text(diff)
            print(f"option {i}: {v.reason} -> muhendis_fix_{i}.diff")
        print(f"{len(opts)} checked fix(es)")
        return 0 if opts else 1
    elif a.cmd == "review":
        print(more.review(a.file.read_text(), llm))
    elif a.cmd == "commit-msg":
        print(more.commit_message(a.file.read_text(), llm))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
