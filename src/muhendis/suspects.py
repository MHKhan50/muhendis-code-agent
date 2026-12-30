"""Where to look: the code around each project frame of the failure, and the recent commits that touched those
lines (git log -L), newest first."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .triage import Frame


@dataclass
class Suspect:
    frame: Frame
    context: str
    commits: list[str]


def context(root: Path, f: Frame, around: int = 4) -> str:
    lines = (Path(root) / f.file).read_text(encoding="utf-8").splitlines()
    lo, hi = max(0, f.line - 1 - around), min(len(lines), f.line + around)
    return "\n".join(f"{'>' if i + 1 == f.line else ' '}{i + 1:5d}  {lines[i]}" for i in range(lo, hi))


def commits(root: Path, f: Frame, limit: int = 3) -> list[str]:
    try:
        out = subprocess.run(
            [
                "git",
                "log",
                f"-L{f.line},{f.line}:{f.file}",
                "--format=%h %ad %s",
                "--date=short",
                "-n",
                str(limit),
                "--no-patch",
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [ln for ln in out.stdout.splitlines() if ln.strip()] if out.returncode == 0 else []


def find(root: Path, frames: list[Frame]) -> list[Suspect]:
    seen, out = set(), []
    for f in reversed(frames):  # innermost frame first
        key = (f.file, f.line)
        if key in seen or not (Path(root) / f.file).exists():
            continue
        seen.add(key)
        out.append(Suspect(f, context(root, f), commits(root, f)))
    return out
