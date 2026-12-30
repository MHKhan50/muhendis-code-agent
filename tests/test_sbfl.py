from pathlib import Path

from muhendis import sbfl, triage
from muhendis.cli import main

BUGGY = Path(__file__).resolve().parents[1] / "examples" / "buggy"


def test_ochiai_prefers_lines_only_failing_tests_run():
    outcomes = {"a": "failed", "b": "passed", "c": "passed"}
    lines = {"a": {("m.py", 1), ("m.py", 2)}, "b": {("m.py", 1)}, "c": {("m.py", 1), ("m.py", 3)}}
    r = sbfl.rank(outcomes, lines)
    assert (r[0].file, r[0].line, r[0].score) == ("m.py", 2, 1.0)
    assert ("m.py", 3) not in {(x.file, x.line) for x in r}  # never run by a failing test


def test_ties_take_their_average_position():
    outcomes = {"a": "failed"}
    lines = {"a": {("m.py", 1), ("m.py", 2), ("m.py", 3)}}
    r = sbfl.rank(outcomes, lines)
    assert sbfl.position(r, "m.py", 3) == 2.0


def test_spectrum_on_the_example_puts_the_bug_in_the_top_tier():
    outcomes, lines = sbfl.spectrum(BUGGY)
    assert list(outcomes.values()).count("failed") == 1
    r = sbfl.rank(outcomes, lines)
    top = {(x.file, x.line) for x in r if x.score == r[0].score}
    assert ("shop/pricing.py", 10) in top
    assert all(not f.startswith("tests") for f, _ in top)
    assert sbfl.enclosing(BUGGY, "shop/pricing.py", 10) == "shop/pricing.py:discount"


def test_pytest_style_frames_are_read(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n")
    fr = triage.project_frames("src/app.py:46: in run\nsrc/app.py:46: KeyError\n", tmp_path)
    assert [(f.file, f.line, f.func) for f in fr] == [("src/app.py", 46, "run")]


def test_locate_command(capsys):
    assert main(["locate", "--root", str(BUGGY), "--top", "2"]) == 0
    assert "shop/pricing.py:discount" in capsys.readouterr().out
