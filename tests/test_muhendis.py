import shutil
from pathlib import Path

import pytest

from muhendis import fixcheck, migrate, repro, suspects, triage
from muhendis.cli import main
from muhendis.propose import propose, touches_tests

EX = Path(__file__).resolve().parents[1] / "examples"
BUGGY = EX / "buggy"


@pytest.fixture(scope="module")
def before():
    return repro.run_tests(BUGGY)


def test_triage_reads_the_report():
    bug = triage.parse((BUGGY / "BUG.md").read_text(), BUGGY)
    assert bug.exception == "ValueError" and bug.expected == "18.0" and bug.actual == "-180.0"
    assert bug.top.file == "shop/pricing.py" and bug.top.line == 10 and bug.top.func == "discount"
    assert bug.snippet.endswith("basket_total([(10.0, 2)], percent=10)")


def test_library_frames_are_dropped(tmp_path):
    tb = 'File "/usr/lib/python3.12/site-packages/x.py", line 3, in f\nFile "app.py", line 2, in g\n'
    assert [(f.file, f.line) for f in triage.project_frames(tb, tmp_path)] == [("app.py", 2)]


def test_tests_are_read_from_junit(before):
    assert before.failed.keys() == {"tests.test_pricing::test_ten_percent_off"}
    assert len(before.passed) == 2


def test_suspect_context_marks_the_line():
    bug = triage.parse((BUGGY / "BUG.md").read_text(), BUGGY)
    s = suspects.find(BUGGY, bug.frames)[0]
    assert s.frame.line == 10 and ">   10      return round(total * percent, 2)" in s.context


def test_good_fix_accepted_bad_fix_rejected(before):
    good = fixcheck.check_fix(BUGGY, (BUGGY / "fix.diff").read_text(), before)
    bad = fixcheck.check_fix(BUGGY, (BUGGY / "bad_fix.diff").read_text(), before)
    assert good.accepted and good.fixed == ["tests.test_pricing::test_ten_percent_off"]
    assert not bad.accepted and len(bad.broken) == 2
    junk = fixcheck.check_fix(BUGGY, "--- a/nope.py\n+++ b/nope.py\n@@ -1 +1 @@\n-x\n+y\n", before)
    assert not junk.accepted and "does not apply" in junk.reason


def test_original_tree_is_untouched(before):
    src = (BUGGY / "shop/pricing.py").read_text()
    fixcheck.check_fix(BUGGY, (BUGGY / "fix.diff").read_text(), before)
    assert (BUGGY / "shop/pricing.py").read_text() == src


def test_regression_test_from_snippet(tmp_path):
    root = tmp_path / "p"
    shutil.copytree(BUGGY, root)
    bug = triage.parse((root / "BUG.md").read_text(), root)
    path = repro.write_regression_test(root, "ISSUE-7", bug.snippet, bug.expected)
    run = repro.run_tests(root)
    assert "tests.test_regression_issue_7::test_issue_7" in run.failed and path.exists()


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    def chat(self, system, user, max_tokens=800):
        return self.replies.pop(0)


def test_propose_rejects_test_edits_then_accepts_a_checked_fix(before):
    bug = triage.parse((BUGGY / "BUG.md").read_text(), BUGGY)
    sus = suspects.find(BUGGY, bug.frames)
    cheat = "--- a/tests/test_pricing.py\n+++ b/tests/test_pricing.py\n@@ -1 +1 @@\n-x\n+y\n"
    assert touches_tests(cheat)
    llm = FakeLLM([f"```diff\n{cheat}```", "```diff\n" + (BUGGY / "fix.diff").read_text() + "```"])
    diff, v = propose(llm, BUGGY, bug, before, sus)
    assert v.accepted and "percent / 100" in diff


def test_migration_audit_and_mechanical_rewrites(tmp_path):
    root = tmp_path / "legacy"
    shutil.copytree(EX / "legacy", root)
    found = migrate.audit(root)
    rules = {f.rule for f in found}
    assert {"py-utcnow", "py-imp", "py-assertEquals", "java-javax", "java-boxed-ctor"} <= rules
    changed = migrate.apply(root, found)
    assert set(changed) == {"app.py", "Patient.java"}
    java = (root / "Patient.java").read_text()
    assert "import jakarta.persistence.Entity;" in java and "javax" not in java
    py = (root / "app.py").read_text()
    assert ".assertEqual(1, 1)" in py and "utcnow" in py          # behaviour-changing rewrite left for a person


def test_cli(capsys):
    assert main(["triage", str(BUGGY / "BUG.md"), "--root", str(BUGGY)]) == 0
    assert "pricing.py:10 in discount" in capsys.readouterr().out
    assert main(["check-fix", str(BUGGY / "fix.diff"), "--root", str(BUGGY)]) == 0
    assert main(["check-fix", str(BUGGY / "bad_fix.diff"), "--root", str(BUGGY)]) == 1
