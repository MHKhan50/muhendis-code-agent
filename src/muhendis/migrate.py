"""Migration audit: finds deprecated or removed APIs in a codebase from a rule list, says what to use instead, and
applies the purely mechanical rewrites (an import rename, a renamed function) when asked. Anything that changes
behaviour is listed for a person, never rewritten automatically. Run the tests after applying."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

RULES = [
    # (id, file glob, pattern, message, replacement or None)
    (
        "py-utcnow",
        "*.py",
        r"datetime\.utcnow\(\)",
        "datetime.utcnow() is deprecated since Python 3.12 and returns "
        "a naive time: use datetime.now(timezone.utc), and check code that compares it with naive times",
        None,
    ),
    ("py-utcfromtimestamp", "*.py", r"datetime\.utcfromtimestamp\(", "deprecated since Python 3.12", None),
    (
        "py-distutils",
        "*.py",
        r"^\s*(from|import)\s+distutils\b",
        "distutils was removed in Python 3.12; use setuptools or packaging",
        None,
    ),
    ("py-imp", "*.py", r"^\s*import\s+imp\b", "imp was removed in Python 3.12; use importlib", None),
    (
        "py-pkg-resources",
        "*.py",
        r"\bpkg_resources\b",
        "pkg_resources is deprecated; use importlib.metadata or importlib.resources",
        None,
    ),
    (
        "py-asyncio-loop",
        "*.py",
        r"asyncio\.get_event_loop\(\)",
        "get_event_loop() outside a running loop is deprecated; use asyncio.run() or get_running_loop()",
        None,
    ),
    ("py-assertEquals", "*.py", r"\.assertEquals\(", "assertEquals was removed in Python 3.12", ".assertEqual("),
    (
        "java-javax",
        "*.java",
        r"\bimport\s+javax\.(persistence|servlet|validation|annotation|transaction)\.",
        "Spring Boot 3 / Jakarta EE 9+: javax.* moved to jakarta.*",
        None,
    ),
    (
        "java-boxed-ctor",
        "*.java",
        r"\bnew\s+(Integer|Long|Double|Boolean)\(",
        "boxed-type constructors are deprecated for removal; use valueOf()",
        None,
    ),
    ("js-var", "*.js", r"^\s*var\s+", "prefer const or let", None),
]
JAVAX = re.compile(r"\bimport\s+javax\.(persistence|servlet|validation|annotation|transaction)\.")


@dataclass
class Finding:
    rule: str
    file: str
    line: int
    text: str
    message: str
    automatic: bool


def audit(root: Path) -> list[Finding]:
    out = []
    root = Path(root)
    for rid, glob, pat, msg, repl in RULES:
        rx = re.compile(pat, re.M)
        for f in sorted(root.rglob(glob)):
            if any(part in (".git", ".venv", "node_modules", "build", "dist") for part in f.parts):
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if rx.search(line):
                    auto = repl is not None or rid == "java-javax"
                    out.append(Finding(rid, str(f.relative_to(root)), i, line.strip(), msg, auto))
    return out


def apply(root: Path, findings: list[Finding]) -> list[str]:
    """Applies the automatic rewrites in place; returns the files changed."""
    changed = set()
    by_file: dict[str, list[Finding]] = {}
    for fd in findings:
        if fd.automatic:
            by_file.setdefault(fd.file, []).append(fd)
    for rel, fds in by_file.items():
        p = Path(root) / rel
        text = p.read_text(encoding="utf-8")
        new = text
        for rid in {fd.rule for fd in fds}:
            rule = next(r for r in RULES if r[0] == rid)
            if rid == "java-javax":
                new = JAVAX.sub(lambda m: f"import jakarta.{m.group(1)}.", new)
            else:
                new = re.sub(rule[2], rule[4], new)
        if new != text:
            p.write_text(new, encoding="utf-8")
            changed.add(rel)
    return sorted(changed)
