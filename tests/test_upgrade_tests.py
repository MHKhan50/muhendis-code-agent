import subprocess

from muhendis import migrate, testsuggest
from muhendis.cli import main

OLD = '''import imghdr
from collections import Mapping, OrderedDict
import unittest
import locale


class T(unittest.TestCase):
    def test_a(self):
        self.assertEquals(1, 1)
        self.assertRegexpMatches("ab", "a")


lang = locale.getdefaultlocale()
'''


def test_python_313_rules_and_apply(tmp_path):
    (tmp_path / "old.py").write_text(OLD)
    found = migrate.audit(tmp_path)
    rules = {f.rule for f in found}
    assert {"py313-imghdr", "py310-collections-abc", "py312-assert-equals", "py312-assert-regexp",
            "py315-getdefaultlocale"} <= rules
    rep = migrate.python_upgrade_report(found, "3.13")
    assert "| 3.13 | breaks | old.py | 1 |" in rep and "| 3.15 | warns |" in rep
    migrate.apply(tmp_path, found)
    new = (tmp_path / "old.py").read_text()
    assert "assertEqual(1, 1)" in new and "assertRegex(" in new and "import imghdr" in new  # no safe rewrite


def test_migrate_cli_report(tmp_path, capsys):
    (tmp_path / "a.py").write_text("import telnetlib\n")
    assert main(["migrate", "--root", str(tmp_path), "--python", "3.12"]) == 0
    assert "| 3.13 | warns |" in (tmp_path / "PYTHON_3.12_UPGRADE.md").read_text()


CODE_BEFORE = '''def price(qty, unit):
    return qty * unit
'''
CODE_AFTER = '''def price(qty, unit):
    if qty is None:
        raise ValueError("qty is required")
    if qty > 100:
        return qty * unit * 0.9
    return qty * unit


def other():
    return 1
'''


def _git(tmp, *args):
    subprocess.run(["git", *args], cwd=tmp, check=True, capture_output=True)


def test_suggest_tests(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "shop.py").write_text(CODE_BEFORE)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
    (tmp_path / "shop.py").write_text(CODE_AFTER)
    (tmp_path / "test_shop.py").write_text("from shop import price\n\ndef test_p():\n    assert price(2, 3) == 6\n")
    diff = subprocess.run(["git", "diff"], cwd=tmp_path, capture_output=True, text=True).stdout
    sug = testsuggest.suggest(tmp_path, diff)
    assert [s.function for s in sug] == ["price", "other"]
    assert sug[1].cases == ["the input that showed the bug, and one normal input"] and sug[1].tested_by == []
    cases = " ".join(sug[0].cases)
    assert "qty = 99, 100 and 101" in cases and "None" in cases and "pytest.raises(ValueError)" in cases
    assert sug[0].tested_by == ["test_shop.py"]
    sk = testsuggest.skeleton(sug)
    compile(sk, "skeleton", "exec")
    assert "from shop import price" in sk and sk.count("def test_price_") == len(sug[0].cases)
    assert "no test calls it yet" in sk
    d = tmp_path / "fix.diff"
    d.write_text(diff)
    assert main(["suggest-tests", str(d), "--root", str(tmp_path), "--out", str(tmp_path / "t.py")]) == 0


def test_changed_lines_ignores_non_python():
    diff = "+++ b/README.md\n@@ -1 +1 @@\n+x\n+++ b/a.py\n@@ -3,2 +3,3 @@\n ctx\n+new\n ctx\n"
    assert testsuggest.changed_lines(diff) == {"a.py": {4}}
