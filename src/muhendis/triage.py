"""Reads a bug report and test output: the exception, the frames inside the project (file, line, function), the
reproduction snippet if the reporter gave one, and the expected/actual values."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

FRAME = re.compile(
    r'File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<func>\S+)'
    r"|^(?P<pfile>[^\s:\"]+\.py):(?P<pline>\d+): (?:in (?P<pfunc>\S+)|(?P<pexc>\w+))",
    re.M,
)
# The first form is Python's own traceback; the second is pytest's ("src/app.py:46: in run", "src/app.py:46: KeyError")
EXC = re.compile(r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Interrupt))(?::\s*(?P<msg>.*))?$", re.M)
CODE = re.compile(r"```(?:python|py)?\n(.*?)```", re.S)


@dataclass
class Frame:
    file: str
    line: int
    func: str


@dataclass
class Bug:
    title: str
    exception: str = ""
    message: str = ""
    frames: list[Frame] = field(default_factory=list)
    snippet: str = ""
    expected: str = ""
    actual: str = ""

    @property
    def top(self) -> Frame | None:
        return self.frames[-1] if self.frames else None


def project_frames(text: str, root: Path) -> list[Frame]:
    """Traceback frames inside the project, in call order; library frames are dropped."""
    root = Path(root).resolve()
    out = []
    for m in FRAME.finditer(text):
        file, line, func = (
            (m["file"], m["line"], m["func"]) if m["file"] else (m["pfile"], m["pline"], m["pfunc"] or "?")
        )
        f = Path(file)
        p = f if f.is_absolute() else root / f
        try:
            rel = p.resolve().relative_to(root)
        except ValueError:
            continue
        if any(part in ("site-packages", ".venv", "venv") for part in rel.parts):
            continue
        fr = Frame(str(rel), int(line), func)
        if not out or (out[-1].file, out[-1].line) != (fr.file, fr.line):
            out.append(fr)
    return out


def parse(report: str, root: Path) -> Bug:
    lines = [ln for ln in report.strip().splitlines() if ln.strip()]
    bug = Bug(lines[0].lstrip("# ").strip() if lines else "bug")
    exc = list(EXC.finditer(report))
    if exc:
        bug.exception, bug.message = exc[-1]["type"], (exc[-1]["msg"] or "").strip()
    bug.frames = project_frames(report, root)
    code = CODE.findall(report)
    bug.snippet = next((c.strip() for c in code if "Traceback" not in c), "")
    for key in ("expected", "actual"):
        m = re.search(rf"^\s*{key}\s*[:=]\s*(.+)$", report, re.I | re.M)
        if m:
            setattr(bug, key, m.group(1).strip())
    return bug
