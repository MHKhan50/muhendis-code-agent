import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from muhendis import more
from muhendis.cli import main
from muhendis.repro import TestRun

EX = Path(__file__).resolve().parents[1] / "examples"


class Resp:
    def __init__(self, data):
        self.data = json.dumps(data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


def test_github_issue_without_network():
    calls = []

    def opener(req):
        calls.append((req.full_url, req.headers.get("Authorization")))
        if req.full_url.endswith("/comments?per_page=50"):
            return Resp([{"user": {"login": "sara"}, "body": "Same on 3.12"}])
        return Resp({"title": "Discount wrong", "body": "```python\nprice(100, 10)\n```", "comments": 1})
    text = more.github_issue("https://github.com/acme/shop/issues/7", token="t", opener=opener)
    assert text.startswith("# Discount wrong") and "sara wrote" in text and "Same on 3.12" in text
    assert calls[0][0] == "https://api.github.com/repos/acme/shop/issues/7" and calls[0][1] == "Bearer t"


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=A", *a], cwd=cwd, check=True, capture_output=True)


def test_bisect_finds_first_bad_commit(tmp_path):
    repo = tmp_path / "r"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_m.py").write_text("from m import f\n\ndef test_f():\n    assert f() == 1\n")
    (repo / "conftest.py").write_text("")
    _git(repo, "init", "-q")
    for i, val in enumerate([1, 1, 2, 2]):
        (repo / "m.py").write_text(f"def f():\n    return {val}  # v{i}\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", f"step {i}")
    first = subprocess.run(["git", "rev-list", "--max-parents=0", "HEAD"], cwd=repo, capture_output=True,
                           text=True).stdout.strip()
    r = more.bisect(repo, first, "HEAD", "tests/test_m.py")
    assert r["found"], r.get("log")
    assert r["subject"] == "step 2" and r["files"] == ["m.py"]
    assert subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout == ""


def test_map_docs_scan(tmp_path):
    mods = more.code_map(EX / "buggy")
    assert any(m.path == "shop/pricing.py" for m in mods)
    assert "```mermaid" in more.map_markdown(mods) and "API reference" in more.docs_draft(mods)
    (tmp_path / "bad.py").write_text(
        'import pickle, subprocess, yaml\nAPI_KEY = "abcdefghijklmnop1234"\n'
        'def go(x, cur):\n    eval(x)\n    subprocess.run(x, shell=True)\n'
        '    cur.execute(f"select * from t where id={x}")\n    yaml.load(x)\n    pickle.loads(x)\n'
        '    try:\n        pass\n    except:\n        pass\n    ast.literal_eval(x)\n')
    found = more.scan(tmp_path)
    rules = {f.rule for f in found}
    assert {"S-eval", "S-shell", "S-sql", "S-yaml", "S-pickle", "S-secret", "L-except"} <= rules
    assert sum(f.rule == "S-eval" for f in found) == 1  # literal_eval is fine
    assert found[0].severity == "high" and "::error file=bad.py" in more.annotations(found)


def test_junit_and_detect(tmp_path):
    (tmp_path / "pom.xml").write_text("<project/>")
    assert more.detect(tmp_path) == "maven"
    rep = tmp_path / "TEST-x.xml"
    rep.write_text('<testsuite><testcase classname="a.B" name="ok"/><testcase classname="a.B" name="bad">'
                   '<failure message="boom">trace</failure></testcase><testcase classname="a.B" name="s">'
                   '<skipped/></testcase></testsuite>')
    run = more.junit_dir([rep])
    assert run.passed == {"a.B::ok"} and "a.B::bad" in run.failed


def test_coverage_of_example():
    cov = more.coverage(EX / "buggy")
    assert cov["shop/pricing.py"]["pct"] > 50


def test_flaky_with_a_fake_runner():
    runs = iter([TestRun(passed={"t1", "t2"}), TestRun(passed={"t1"}, failed={"t2": "x"}),
                 TestRun(passed={"t1", "t2"})])
    bad = more.flaky(Path("."), 3, runner=lambda root: next(runs))
    assert list(bad) == ["t2"] and bad["t2"] == Counter({"pass": 2, "fail": 1})


def test_fix_options_keeps_only_checked_fixes():
    from muhendis import triage
    root = EX / "buggy"
    bug = triage.parse((root / "BUG.md").read_text(), root)
    from muhendis.repro import run_tests
    run = run_tests(root)
    good, bad = (root / "fix.diff").read_text(), (root / "bad_fix.diff").read_text()

    class LLM:
        replies = iter([f"```diff\n{bad}```", f"```diff\n{good}```", "no idea"])

        def chat(self, system, user, max_tokens=800):
            return next(self.replies)
    opts = more.fix_options(LLM(), root, bug, run, [], n=3)
    assert len(opts) == 1 and opts[0][1].accepted


def test_review_commit_upgrades_and_ci(tmp_path):
    diff = ("--- a/app/db.py\n+++ b/app/db.py\n@@ -1,1 +1,2 @@\n x = 1\n"
            '+cur.execute(f"select {x}")\n')
    rv = more.review(diff)
    assert "no test changes" in rv and "app/db.py:2" in rv
    assert more.commit_message(diff).startswith("Update db")
    (tmp_path / "requirements.txt").write_text("requests==2.0.0\nflask>=3.0\n")
    (tmp_path / "package.json").write_text('{"dependencies": {"left-pad": "^1.0.0"}}')

    def opener(req):
        if "pypi" in req.full_url:
            return Resp({"info": {"version": "3.1.0" if "flask" in req.full_url else "2.32.3"}})
        return Resp({"version": "1.3.0"})
    ups = {u["name"]: u for u in more.upgrades(tmp_path, opener)}
    assert ups["requests"]["latest"] == "2.32.3" and ups["requests"]["note"] == ""
    assert ups["left-pad"]["latest"] == "1.3.0" and "flask" in ups
    (tmp_path / "ok.py").write_text("x = 1\n")
    code, text = more.ci(tmp_path, runner=lambda r: TestRun(passed={"a"}))
    assert code == 0 and "PASS" in text
    code, text = more.ci(tmp_path, runner=lambda r: TestRun(failed={"a": "x"}))
    assert code == 1 and "`a`" in text


def test_cli_commands(tmp_path, capsys):
    root = tmp_path / "buggy"
    import shutil
    shutil.copytree(EX / "buggy", root, ignore=shutil.ignore_patterns("__pycache__"))
    assert main(["map", "--root", str(root)]) == 0 and (root / "CODEMAP.md").exists()
    assert main(["scan", "--root", str(root)]) == 0
    assert main(["ci", "--root", str(root), "--summary", str(tmp_path / "s.md")]) == 1
    assert "FAIL" in (tmp_path / "s.md").read_text()
    assert main(["review", str(root / "fix.diff")]) == 0 and "Review (draft)" in capsys.readouterr().out
    assert sys.executable
