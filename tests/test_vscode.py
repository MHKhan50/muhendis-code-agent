"""The VS Code extension declares every command it registers, and each one maps to a real MÜHENDİS command."""
import json
import re
from pathlib import Path

VS = Path(__file__).resolve().parents[1] / "vscode"


def test_commands_match():
    pkg = json.loads((VS / "package.json").read_text(encoding="utf-8"))
    declared = {c["command"] for c in pkg["contributes"]["commands"]}
    js = (VS / "extension.js").read_text(encoding="utf-8")
    registered = set(re.findall(r'"(muhendis\.[A-Za-z]+)"', js))
    assert declared == registered
    cli = (VS.parent / "src" / "muhendis" / "cli.py").read_text(encoding="utf-8")
    for sub in re.findall(r'"muhendis\.\w+": \["([a-z-]+)"', js) + ["suggest-tests"]:
        assert f'"{sub}"' in cli, sub
