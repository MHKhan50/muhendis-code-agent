"""Kotlin (Android) and Swift projects: detected, run with their own test command, results read from JUnit XML."""
import subprocess

import pytest

from muhendis import more

XML = """<testsuite><testcase classname="QiblaTests" name="testBearing"/>
<testcase classname="QiblaTests" name="testNorth"><failure message="expected 293.0">at line 12</failure></testcase>
</testsuite>"""


def test_detect(tmp_path):
    (tmp_path / "Package.swift").write_text("// swift-tools-version:5.9")
    assert more.detect(tmp_path) == "swift"
    a = tmp_path / "android"
    (a / "app").mkdir(parents=True)
    (a / "build.gradle.kts").write_text("plugins {}")
    (a / "app" / "build.gradle.kts").write_text('plugins { id("com.android.application") }')
    assert more.detect(a) == "android"
    k = tmp_path / "kotlin"
    k.mkdir()
    (k / "build.gradle.kts").write_text('plugins { kotlin("jvm") }')
    assert more.detect(k) == "gradle"
    x = tmp_path / "ios"
    (x / "App.xcodeproj").mkdir(parents=True)
    assert more.detect(x) == "xcode"
    with pytest.raises(RuntimeError, match="Swift package"):
        more.run_any(x)


@pytest.mark.parametrize("kind,setup,report", [
    ("swift", {"Package.swift": "// swift"}, "report.xml"),
    ("android", {"build.gradle": "", "app/build.gradle": "apply plugin: 'com.android.application'", "gradlew": ""},
     "app/build/test-results/testDebugUnitTest/TEST-x.xml"),
])
def test_run_reads_results(tmp_path, monkeypatch, kind, setup, report):
    for name, text in setup.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    seen = []

    def fake_run(cmd, cwd, capture_output, text, timeout, env):
        seen.append(cmd)
        out = tmp_path / report
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(XML)
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(more.subprocess, "run", fake_run)
    monkeypatch.setattr(more.shutil, "which", lambda n: "/usr/bin/" + n)
    run = more.run_any(tmp_path)
    assert "QiblaTests::testBearing" in run.passed and "QiblaTests::testNorth" in run.failed
    assert ("testDebugUnitTest" in seen[0]) if kind == "android" else seen[0][:2] == ["swift", "test"]


def test_scan_json(tmp_path, capsys):
    import json

    from muhendis.cli import main
    (tmp_path / "db.py").write_text("def q(c, x):\n    c.execute(f\"select * from t where id={x}\")\n")
    main(["scan", "--root", str(tmp_path), "--json"])
    rows = json.loads(capsys.readouterr().out)
    assert any(r["rule"] == "S-sql" and r["line"] == 2 for r in rows)
