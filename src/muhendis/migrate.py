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
] + [
    # Python 3.9 -> 3.13: modules removed by PEP 594 and earlier removals
    (f"py313-{mod}", "*.py", rf"^\s*(from|import)\s+{mod}\b",
     f"the {mod} module was removed in Python {ver}: {alt}", None)
    for mod, ver, alt in (
        ("asynchat", "3.12", "use asyncio"), ("asyncore", "3.12", "use asyncio"),
        ("smtpd", "3.12", "use the aiosmtpd package"), ("cgi", "3.13", "use email.message or urllib.parse"),
        ("cgitb", "3.13", "use the traceback module"), ("crypt", "3.13", "use hashlib or the bcrypt package"),
        ("nntplib", "3.13", "use a maintained NNTP package"), ("telnetlib", "3.13", "use telnetlib3 or asyncssh"),
        ("pipes", "3.13", "use subprocess and shlex.quote"), ("audioop", "3.13", "use audioop-lts or numpy"),
        ("aifc", "3.13", "use soundfile"), ("chunk", "3.13", "read the chunks with struct"),
        ("imghdr", "3.13", "use the filetype package or Pillow"), ("mailcap", "3.13", "use mimetypes"),
        ("sndhdr", "3.13", "use the filetype package"), ("spwd", "3.13", "use python-pam"),
        ("sunau", "3.13", "use soundfile"), ("uu", "3.13", "use base64"), ("xdrlib", "3.13", "use struct"),
        ("nis", "3.13", "no replacement in the standard library"), ("msilib", "3.13", "no replacement"),
        ("ossaudiodev", "3.13", "no replacement"), ("lib2to3", "3.13", "use LibCST or parso"))
] + [
    ("py310-collections-abc", "*.py",
     r"from collections import (?=.*\b(Mapping|MutableMapping|Sequence|MutableSequence|Iterable|Iterator|Callable|"
     r"Set|MutableSet|Hashable|Sized|Container|Generator|Awaitable|Coroutine)\b)",
     "these ABCs left the collections module in Python 3.10: import them from collections.abc "
     "(check the line keeps only names collections still has, such as OrderedDict)", None),
    ("py311-asyncio-coroutine", "*.py", r"@asyncio\.coroutine\b",
     "removed in Python 3.11: write async def and await instead of yield from", None),
    ("py311-getargspec", "*.py", r"\binspect\.getargspec\(", "removed in Python 3.11", r"inspect.getfullargspec("),
    ("py312-assert-equals", "*.py", r"\.assertEquals\(", "removed in Python 3.12", r".assertEqual("),
    ("py312-assert-not-equals", "*.py", r"\.assertNotEquals\(", "removed in Python 3.12", r".assertNotEqual("),
    ("py312-assert-regexp", "*.py", r"\.assertRegexpMatches\(", "removed in Python 3.12", r".assertRegex("),
    ("py312-assert-raises-regexp", "*.py", r"\.assertRaisesRegexp\(", "removed in Python 3.12",
     r".assertRaisesRegex("),
    ("py312-assert-almost-equals", "*.py", r"\.assertAlmostEquals\(", "removed in Python 3.12",
     r".assertAlmostEqual("),
    ("py312-fail-unless", "*.py", r"\.failUnless\(", "removed in Python 3.12", r".assertTrue("),
    ("py312-safeconfigparser", "*.py", r"\bSafeConfigParser\b", "removed in Python 3.12", "ConfigParser"),
    ("py312-readfp", "*.py", r"\.readfp\(", "ConfigParser.readfp was removed in Python 3.12", r".read_file("),
    ("py312-ssl-wrap-socket", "*.py", r"\bssl\.wrap_socket\(",
     "removed in Python 3.12: create an ssl.SSLContext and call its wrap_socket()", None),
    ("py312-path-link-to", "*.py", r"\.link_to\(",
     "pathlib's Path.link_to was removed in Python 3.12: use target.hardlink_to(source), with the order reversed",
     None),
    ("py313-makesuite", "*.py", r"\bunittest\.(makeSuite|findTestCases|getTestCaseNames)\(",
     "removed in Python 3.13: use unittest.TestLoader methods", None),
    ("py313-typing-io", "*.py", r"\btyping\.(io|re)\b|from typing\.(io|re) import",
     "typing.io and typing.re were removed in Python 3.13: import from typing directly", None),
    ("py315-getdefaultlocale", "*.py", r"\blocale\.getdefaultlocale\(",
     "deprecated since 3.11 and due to go in 3.15: use locale.getlocale() or locale.getencoding()", None),
]


def python_upgrade_report(findings: list[Finding], target: str = "3.13") -> str:
    """Findings that block or warn for moving to a Python version, oldest removals first."""
    tv = tuple(int(x) for x in target.split("."))
    rows = []
    for f in findings:
        m = re.search(r"Python (3\.\d+)|in (3\.\d+)", f.message)
        ver = (m.group(1) or m.group(2)) if m else None
        if not ver or not f.rule.startswith("py"):
            continue
        v = tuple(int(x) for x in ver.split("."))
        kind = "breaks" if v <= tv and "deprecated" not in f.message.split(":")[0] else "warns"
        rows.append((v, kind, f))
    rows.sort(key=lambda r: (r[0], r[2].file, r[2].line))
    out = [f"# Moving to Python {target}", "", f"{sum(k == 'breaks' for _, k, _ in rows)} lines will break, "
           f"{sum(k == 'warns' for _, k, _ in rows)} will warn; "
           f"{sum(f.automatic for _, _, f in rows)} can be rewritten with --apply.", "",
           "| Python | Effect | File | Line | Code | What to do | Automatic |", "|---|---|---|---|---|---|---|"]
    for v, kind, f in rows:
        code = f.text.replace("|", "\\|")[:60]
        out.append(f"| {v[0]}.{v[1]} | {kind} | {f.file} | {f.line} | `{code}` | {f.message} | "
                   f"{'yes' if f.automatic else 'no'} |")
    return "\n".join(out) + "\n"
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
                new = re.sub(rule[2], rule[4], new, flags=re.M)
        if new != text:
            p.write_text(new, encoding="utf-8")
            changed.add(rel)
    return sorted(changed)
