"""More of the engineer's routine: read a GitHub issue, bisect a regression, map the code, run Java, Kotlin and
JavaScript tests as well as Python, lint and security checks, coverage, flaky tests, several checked fix options,
a review draft for a diff, dependency upgrade checks, docs and commit message drafts, and a CI mode.

Nothing here pushes, comments or merges: every output is a file or text for a person to use.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .fixcheck import Verdict, check_fix
from .propose import SYSTEM, extract_diff, prompt, touches_tests
from .repro import TestRun, run_tests

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", "target", ".tox", ".gradle"}


def _files(root: Path, suffixes: tuple[str, ...]):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for f in files:
            if f.endswith(suffixes):
                yield Path(dirpath) / f


def _rel(root: Path, p: Path) -> str:
    return str(p.relative_to(root)).replace(os.sep, "/")


# --------------------------------------------------------------------------- GitHub issue

ISSUE = re.compile(r"(?:github\.com/)?(?P<o>[\w.-]+)/(?P<r>[\w.-]+)(?:/issues/|#)(?P<n>\d+)")


def github_issue(ref: str, token: str | None = None, opener=None) -> str:
    """An issue (owner/repo#12 or its URL) with its comments, as a bug report MÜHENDİS can triage.
    A token (GITHUB_TOKEN) is needed only for private repositories."""
    m = ISSUE.search(ref)
    if not m:
        raise ValueError("give owner/repo#12 or an issue URL")
    token = token or os.environ.get("GITHUB_TOKEN")
    base = f"https://api.github.com/repos/{m['o']}/{m['r']}/issues/{m['n']}"
    get = opener or urllib.request.urlopen

    def fetch(url):
        h = {"Accept": "application/vnd.github+json", "User-Agent": "muhendis"}
        if token:
            h["Authorization"] = f"Bearer {token}"
        with get(urllib.request.Request(url, headers=h)) as r:
            return json.loads(r.read().decode())
    issue = fetch(base)
    comments = fetch(base + "/comments?per_page=50") if issue.get("comments") else []
    parts = [f"# {issue.get('title', '')}", "", issue.get("body") or ""]
    for c in comments:
        parts += ["", f"---\n{(c.get('user') or {}).get('login', '')} wrote:", "", c.get("body") or ""]
    return "\n".join(parts).strip() + "\n"


# --------------------------------------------------------------------------- git bisect

def bisect(root: Path, good: str, bad: str = "HEAD", test: str | None = None, timeout: int = 1800) -> dict:
    """The first commit where TEST (a pytest node id or a shell command) starts failing, by git bisect.
    Runs on a temporary worktree, so the working copy is never touched."""
    root = Path(root).resolve()
    test = test or "tests"
    if " " in test or test.endswith(".sh"):
        cmd = test
    else:
        cmd = f"{sys.executable} -m pytest -q -x -p no:cacheprovider {test}"
    work = root.parent / f".muhendis-bisect-{os.getpid()}"
    # no .pyc files: two commits checked out in the same second with same-size files would reuse stale bytecode
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

    def g(*a, cwd=root):
        return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    add = g("worktree", "add", "-q", "--detach", str(work), bad)
    if add.returncode:
        raise RuntimeError(add.stderr.strip() or "could not make a worktree")
    try:
        g("bisect", "start", bad, good, cwd=work)
        run = g("bisect", "run", "sh", "-c", cmd, cwd=work)
        out = run.stdout + run.stderr  # newer git prints the result to stderr
        m = re.search(r"^([0-9a-f]{7,40}) is the first '?bad'? commit", out, re.M)
        if not m:
            return {"found": False, "log": out[-2000:]}
        sha = m.group(1)
        show = g("show", "-s", "--format=%h%x09%an%x09%ad%x09%s", "--date=short", sha).stdout.strip().split("\t")
        files = g("show", "--name-only", "--format=", sha).stdout.split()
        return {"found": True, "commit": show[0], "author": show[1], "date": show[2], "subject": show[3],
                "files": files}
    finally:
        g("bisect", "reset", cwd=work)
        g("worktree", "remove", "--force", str(work))


# --------------------------------------------------------------------------- code map

@dataclass
class Module:
    path: str
    doc: str = ""
    classes: dict[str, list[str]] = field(default_factory=dict)
    functions: list[str] = field(default_factory=list)
    imports: set[str] = field(default_factory=set)
    lines: int = 0
    undocumented: list[str] = field(default_factory=list)


def code_map(root: Path) -> list[Module]:
    root = Path(root)
    pkgs = {p.parent.name for p in _files(root, ("__init__.py",))} | {p.stem for p in _files(root, (".py",))}
    out = []
    for f in sorted(_files(root, (".py",))):
        rel = _rel(root, f)
        if "/tests/" in "/" + rel or Path(rel).name.startswith("test_"):
            continue
        src = f.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        m = Module(rel, (ast.get_docstring(tree) or "").split("\n")[0], lines=src.count("\n") + 1)
        if not ast.get_docstring(tree):
            m.undocumented.append("(module)")
        for n in tree.body:
            if isinstance(n, ast.ClassDef):
                m.classes[n.name] = [b.name for b in n.body if isinstance(b, ast.FunctionDef | ast.AsyncFunctionDef)
                                     and not b.name.startswith("_")]
                if not ast.get_docstring(n):
                    m.undocumented.append(n.name)
            elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and not n.name.startswith("_"):
                m.functions.append(n.name)
                if not ast.get_docstring(n):
                    m.undocumented.append(n.name + "()")
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                m.imports |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                if n.level:
                    m.imports |= {a.name for a in n.names if a.name in pkgs} or {n.module or ""}
                elif n.module:
                    m.imports.add(n.module.split(".")[0])
        m.imports = {i for i in m.imports if i in pkgs}
        out.append(m)
    return out


def map_markdown(mods: list[Module]) -> str:
    lines = ["# Code map", "", f"{len(mods)} modules, {sum(m.lines for m in mods):,} lines.", "", "```mermaid",
             "graph LR"]
    ids = {Path(m.path).stem for m in mods}
    for m in mods:
        for i in sorted(m.imports & ids - {Path(m.path).stem}):
            lines.append(f"  {Path(m.path).stem} --> {i}")
    lines += ["```", ""]
    for m in mods:
        lines.append(f"## {m.path} ({m.lines} lines)")
        if m.doc:
            lines.append(f"\n{m.doc}")
        for c, meths in m.classes.items():
            lines.append(f"- class **{c}**: {', '.join(meths) or '—'}")
        if m.functions:
            lines.append(f"- functions: {', '.join(m.functions)}")
        lines.append("")
    return "\n".join(lines)


def docs_draft(mods: list[Module]) -> str:
    """Where docstrings are missing, plus a reference page from the ones that exist."""
    gaps = [(m.path, u) for m in mods for u in m.undocumented]
    lines = ["# API reference (draft)", ""] + [f"- `{m.path}`: {m.doc or '(no module docstring)'}" for m in mods]
    if gaps:
        lines += ["", f"## Missing docstrings ({len(gaps)})", ""] + [f"- {p}: {u}" for p, u in gaps]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- other languages

def detect(root: Path) -> str:
    root = Path(root)
    if (root / "pom.xml").exists():
        return "maven"
    if (root / "Package.swift").exists():
        return "swift"
    if (root / "build.gradle").exists() or (root / "build.gradle.kts").exists():
        android = any("com.android.application" in f.read_text(errors="ignore") or
                      "com.android.library" in f.read_text(errors="ignore")
                      for f in list(root.glob("*/build.gradle*")) + list(root.glob("build.gradle*")))
        return "android" if android else "gradle"
    if list(root.glob("*.xcodeproj")) or list(root.glob("*.xcworkspace")):
        return "xcode"
    if (root / "package.json").exists():
        return "node"
    if (root / "go.mod").exists():
        return "go"
    return "python"


def junit_dir(paths: list[Path]) -> TestRun:
    """Read JUnit XML reports (Maven Surefire, Gradle and Android, swift test --xunit-output, Jest with jest-junit,
    go-junit-report)."""
    run = TestRun()
    for p in paths:
        try:
            root = ET.parse(p).getroot()
        except ET.ParseError:
            continue
        for case in root.iter("testcase"):
            tid = f"{case.get('classname')}::{case.get('name')}"
            fail, err = case.find("failure"), case.find("error")
            if fail is not None:
                run.failed[tid] = (fail.get("message") or "") + "\n" + (fail.text or "")
            elif err is not None:
                run.errors[tid] = (err.get("message") or "") + "\n" + (err.text or "")
            elif case.find("skipped") is None:
                run.passed.add(tid)
    return run


def run_any(root: Path, timeout: int = 1800) -> TestRun:
    """Run the project's tests whatever the language and read the result from JUnit XML."""
    root = Path(root)
    kind = detect(root)
    if kind == "python":
        return run_tests(root, timeout=timeout)
    if kind == "xcode":
        raise RuntimeError("an Xcode app project: run its tests in Xcode, or move the code to test into a Swift "
                           "package (Package.swift), which MÜHENDİS can run with swift test")
    gradlew = "./gradlew" if (root / "gradlew").exists() else "gradle"
    cmds = {"maven": ["mvn", "-q", "-B", "test"], "gradle": [gradlew, "test", "--console=plain"],
            "android": [gradlew, "testDebugUnitTest", "--console=plain"],
            "swift": ["swift", "test", "--parallel", "--xunit-output", "report.xml"],
            "node": ["npx", "--yes", "jest", "--ci", "--reporters=default", "--reporters=jest-junit"],
            "go": ["sh", "-c", "go test -v ./... 2>&1 | go-junit-report > report.xml"]}
    cmd = cmds[kind]
    if not shutil.which(cmd[0].lstrip("./")) and not (root / cmd[0]).exists():
        raise RuntimeError(f"{cmd[0]} is not installed")
    env = {**os.environ, "JEST_JUNIT_OUTPUT_DIR": str(root / "reports")}
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=timeout, env=env)
    pats = {"maven": ["target/surefire-reports/*.xml"],
            "gradle": ["build/test-results/test/*.xml", "*/build/test-results/test/*.xml"],
            "android": ["*/build/test-results/testDebugUnitTest/*.xml", "build/test-results/testDebugUnitTest/*.xml"],
            "swift": ["report.xml", "report-swift-testing.xml"],
            "node": ["reports/*.xml"], "go": ["report.xml"]}
    run = junit_dir(sorted(f for pat in pats[kind] for f in root.glob(pat)))
    run.returncode = proc.returncode
    if not (run.passed or run.failed or run.errors):
        run.errors["<build>"] = (proc.stdout + proc.stderr)[-4000:]
    return run


# --------------------------------------------------------------------------- lint and security

@dataclass
class Finding:
    file: str
    line: int
    rule: str
    severity: str
    message: str


SECURITY = [
    ("S-eval", "high", re.compile(r"\b(eval|exec)\s*\("), "eval/exec on data can run any code"),
    ("S-pickle", "high", re.compile(r"\bpickle\.loads?\s*\("), "unpickling untrusted data can run code"),
    ("S-shell", "high", re.compile(r"shell\s*=\s*True"), "shell=True with a built string allows command injection"),
    ("S-yaml", "medium", re.compile(r"\byaml\.load\s*\((?![^)]*Loader\s*=\s*yaml\.SafeLoader)"),
     "yaml.load without SafeLoader"),
    ("S-tls", "high", re.compile(r"verify\s*=\s*False"), "TLS certificate checks switched off"),
    ("S-md5", "medium", re.compile(r"hashlib\.(md5|sha1)\("), "weak hash; not for passwords or signatures"),
    ("S-sql", "high",
     re.compile(r"""(execute|executemany)\s*\(\s*(f["']|["'][^"']*["']\s*%|["'][^"']*["']\s*\.format)"""),
     "SQL built from a string: use parameters"),
    ("S-secret", "high", re.compile(r"""(?i)(api[_-]?key|secret|password|token)\s*=\s*["'][A-Za-z0-9_\-/+]{12,}["']"""),
     "a secret written in the code: move it to an environment variable"),
    ("S-key", "high",
     re.compile(r"(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY)"),
     "a real-looking credential"),
    ("S-bind", "low", re.compile(r"""["']0\.0\.0\.0["']"""), "listens on every network interface"),
    ("S-debug", "medium", re.compile(r"debug\s*=\s*True"), "debug mode left on"),
    ("S-tmp", "low", re.compile(r"""["']/tmp/[\w.-]+["']"""), "a fixed /tmp path can be raced; use tempfile"),
]
JAVA_JS = [
    ("S-java-sql", "high", re.compile(r"createStatement\(\)\.execute\w*\([^)]*\+"), "SQL built by concatenation"),
    ("S-js-eval", "high", re.compile(r"\beval\s*\(|new Function\s*\("), "eval of data"),
    ("S-js-html", "medium", re.compile(r"\.innerHTML\s*=|dangerouslySetInnerHTML"), "raw HTML: risk of XSS"),
]
STYLE = [
    ("L-except", "low", re.compile(r"^\s*except\s*:\s*$"), "bare except hides errors"),
    ("L-print", "low", re.compile(r"^\s*print\("), "print left in library code"),
    ("L-todo", "low", re.compile(r"#\s*(TODO|FIXME|XXX)\b"), "unfinished work marker"),
    ("L-breakpoint", "medium", re.compile(r"\b(breakpoint\(\)|pdb\.set_trace\(\))"), "debugger call left in"),
]


def scan(root: Path, style: bool = True) -> list[Finding]:
    root = Path(root)
    out = []
    for f in _files(root, (".py", ".java", ".kt", ".js", ".ts", ".jsx", ".tsx")):
        rel = _rel(root, f)
        is_test = "/tests/" in "/" + rel or Path(rel).name.startswith("test_") or ".test." in rel
        rules = SECURITY + (JAVA_JS if f.suffix != ".py" else []) + (STYLE if style and f.suffix == ".py" else [])
        for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if "noqa" in line or "nosec" in line:
                continue
            for rule, sev, rx, msg in rules:
                if rx.search(line) and not (is_test and rule in ("L-print", "S-tmp", "S-md5")):
                    if rule == "S-eval" and re.search(r"\.(eval|exec)\s*\(|literal_eval", line):
                        continue
                    out.append(Finding(rel, i, rule, sev, msg))
    if shutil.which("ruff") and (root / "pyproject.toml").exists():
        p = subprocess.run(["ruff", "check", "--output-format", "json", "."], cwd=root, capture_output=True,
                           text=True, timeout=300)
        try:
            for r in json.loads(p.stdout or "[]"):
                out.append(Finding(_rel(root, Path(r["filename"])), r["location"]["row"], r["code"] or "ruff", "low",
                                   r["message"]))
        except (json.JSONDecodeError, ValueError):
            pass
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda x: (order[x.severity], x.file, x.line))


def annotations(findings: list[Finding]) -> str:
    """GitHub Actions workflow commands, so findings show on the pull request's lines."""
    lv = {"high": "error", "medium": "warning", "low": "notice"}
    return "\n".join(f"::{lv[f.severity]} file={f.file},line={f.line},title={f.rule}::{f.message}" for f in findings)


# --------------------------------------------------------------------------- coverage and flaky tests

def executable_lines(path: Path) -> set[int]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    lines = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.stmt) and not isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                continue  # docstrings
            lines.add(n.lineno)
    return lines


def coverage(root: Path, spectrum=None) -> dict[str, dict]:
    """Line coverage per file from the same tracer the fault locator uses (no coverage package needed)."""
    from . import sbfl
    root = Path(root).resolve()
    _, lines = spectrum or sbfl.spectrum(root)
    hit: dict[str, set] = {}
    for test_lines in lines.values():
        for file, ln in test_lines:
            hit.setdefault(str(file).replace(os.sep, "/"), set()).add(int(ln))
    out = {}
    for f in _files(root, (".py",)):
        rel = _rel(root, f)
        if "/tests/" in "/" + rel or Path(rel).name.startswith(("test_", "conftest")):
            continue
        ex = executable_lines(f)
        if not ex:
            continue
        got = hit.get(rel, set()) & ex
        out[rel] = {"lines": len(ex), "covered": len(got), "pct": round(100 * len(got) / len(ex), 1),
                    "missing": sorted(ex - got)[:30]}
    return dict(sorted(out.items(), key=lambda kv: kv[1]["pct"]))


def flaky(root: Path, runs: int = 5, runner=run_tests) -> dict[str, Counter]:
    """Run the suite several times; a test that both passes and fails is flaky."""
    seen: dict[str, Counter] = {}
    for _ in range(runs):
        r = runner(Path(root))
        for t in r.passed:
            seen.setdefault(t, Counter())["pass"] += 1
        for t in list(r.failed) + list(r.errors):
            seen.setdefault(t, Counter())["fail"] += 1
    return {t: c for t, c in seen.items() if c["pass"] and c["fail"]}


# --------------------------------------------------------------------------- fixes, reviews and messages

def fix_options(llm, root: Path, bug, run: TestRun, sus, n: int = 3) -> list[tuple[str, Verdict]]:
    """Ask for several different fixes and keep each one the tests accept, smallest change first."""
    user = prompt(bug, run, sus)
    seen, out = set(), []
    for _ in range(n):
        ask = user + (f"\n\nGive a different fix from these:\n{chr(10).join(seen)}" if seen else "")
        diff = extract_diff(llm.chat(SYSTEM, ask, max_tokens=800))
        if not diff or diff in seen or touches_tests(diff):
            continue
        seen.add(diff)
        v = check_fix(root, diff, run)
        if v.accepted:
            out.append((diff, v))
    return sorted(out, key=lambda dv: sum(ln[:1] in "+-" for ln in dv[0].splitlines()))


def diff_files(diff: str) -> dict[str, list[tuple[int, str]]]:
    files, cur, ln = {}, None, 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            cur = re.sub(r"^\+\+\+ (b/)?", "", line).strip()
            files[cur] = []
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            ln = int(m.group(1)) if m else 0
        elif cur and line.startswith("+") and not line.startswith("+++"):
            files[cur].append((ln, line[1:]))
            ln += 1
        elif cur and not line.startswith("-"):
            ln += 1
    return files


def review(diff: str, llm=None) -> str:
    """A review draft for a diff: checks a reviewer would make, then (with a local model) a short opinion.
    The text is a draft for a person to post, never posted by the tool."""
    files = diff_files(diff)
    notes = []
    code = [f for f in files if not re.search(r"(^|/)(tests?/|test_)", f) and not f.endswith((".md", ".txt"))]
    if code and not any(re.search(r"(^|/)(tests?/|test_)|\.test\.", f) for f in files):
        notes.append("code changes with no test changes: add a test that fails without this change")
    added = sum(len(v) for v in files.values())
    if added > 400:
        notes.append(f"{added} added lines: consider splitting into smaller pull requests")
    for f, lines in files.items():
        for n, text in lines:
            for _rule, sev, rx, msg in SECURITY + STYLE + JAVA_JS:
                if rx.search(text) and "noqa" not in text:
                    notes.append(f"{f}:{n} [{sev}] {msg}")
            if len(text) > 140:
                notes.append(f"{f}:{n} very long line")
    out = ["## Review (draft)", "", f"{len(files)} file(s), {added} added line(s).", ""]
    out += [f"- {x}" for x in notes] or ["- no automatic concerns"]
    if llm is not None:
        opinion = llm.chat("You review code changes. In at most 6 short bullets, name real problems (bugs, missing "
                           "cases, unclear names). No praise, no restating the diff.", diff[:12000], max_tokens=400)
        out += ["", "### Reviewer's notes", "", opinion.strip()]
    return "\n".join(out) + "\n"


def commit_message(diff: str, llm=None) -> str:
    """A commit message draft: summary line under 72 characters, then the files changed."""
    files = diff_files(diff)
    if llm is not None:
        text = llm.chat("Write a git commit message for this diff: a summary line under 72 characters in the "
                        "imperative (Fix ..., Add ...), a blank line, then 1-4 short lines on why. Nothing else.",
                        diff[:12000], max_tokens=200).strip()
        if text and len(text.splitlines()[0]) <= 72:
            return text + "\n"
    verb = "Fix" if re.search(r"(?i)fix|bug|error", diff) else "Update"
    names = sorted({Path(f).stem for f in files})
    summary = f"{verb} {', '.join(names[:3])}" + (" and more" if len(names) > 3 else "")
    return summary[:72] + "\n\n" + "\n".join(f"- {f}" for f in files) + "\n"


# --------------------------------------------------------------------------- dependency upgrades

def dependencies(root: Path) -> list[tuple[str, str, str]]:
    """(ecosystem, name, pinned or minimum version) from requirements files, pyproject, package.json and pom.xml."""
    root, out = Path(root), []
    for req in list(root.glob("requirements*.txt")):
        for line in req.read_text().splitlines():
            m = re.match(r"\s*([A-Za-z0-9_.\-]+)\s*(?:\[.*\])?\s*(==|>=|~=)\s*([\w.]+)", line)
            if m:
                out.append(("pypi", m.group(1), m.group(3)))
    if (root / "pyproject.toml").exists():
        text = (root / "pyproject.toml").read_text()
        block = re.search(r"dependencies\s*=\s*\[(.*?)\]", text, re.S)
        for m in re.finditer(r"""["']([A-Za-z0-9_.\-]+)\s*(?:\[.*?\])?\s*(?:==|>=|~=)\s*([\w.]+)""",
                             block.group(1) if block else ""):
            out.append(("pypi", m.group(1), m.group(2)))
    if (root / "package.json").exists():
        pkg = json.loads((root / "package.json").read_text())
        for sect in ("dependencies", "devDependencies"):
            for k, v in (pkg.get(sect) or {}).items():
                out.append(("npm", k, re.sub(r"^[\^~>=<]+", "", v)))
    if (root / "pom.xml").exists():
        txt = re.sub(r"\sxmlns(:\w+)?=\"[^\"]*\"", "", (root / "pom.xml").read_text(), count=0)
        for d in ET.fromstring(txt).iter("dependency"):
            g, a, v = (d.findtext(k) or "" for k in ("groupId", "artifactId", "version"))
            if v and not v.startswith("${"):
                out.append(("maven", f"{g}:{a}", v))
    return out


def _ver(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4]) or (0,)


def latest(eco: str, name: str, opener=None) -> str | None:
    get = opener or urllib.request.urlopen
    url = {"pypi": f"https://pypi.org/pypi/{name}/json", "npm": f"https://registry.npmjs.org/{name}/latest",
           "maven": "https://search.maven.org/solrsearch/select?q=g:{}+AND+a:{}&rows=1&wt=json".format(
               *name.split(":", 1)) if ":" in name else ""}[eco]
    if not url:
        return None
    with get(urllib.request.Request(url, headers={"User-Agent": "muhendis"})) as r:
        d = json.loads(r.read().decode())
    return (d.get("info", {}).get("version") if eco == "pypi" else d.get("version") if eco == "npm"
            else (d.get("response", {}).get("docs") or [{}])[0].get("latestVersion"))


def upgrades(root: Path, opener=None) -> list[dict]:
    """Dependencies with a newer release; a new major version is marked, since it may break the code."""
    out = []
    for eco, name, have in dependencies(root):
        try:
            new = latest(eco, name, opener)
        except Exception as e:  # one registry failing should not stop the rest
            out.append({"ecosystem": eco, "name": name, "have": have, "latest": None, "note": f"lookup failed: {e}"})
            continue
        if new and _ver(new) > _ver(have):
            major = _ver(new)[0] > _ver(have)[0]
            out.append({"ecosystem": eco, "name": name, "have": have, "latest": new,
                        "note": "new major version: read the changelog, run `muhendis migrate`" if major else ""})
    return out


# --------------------------------------------------------------------------- CI mode

def ci(root: Path, min_coverage: float | None = None, runner=run_any) -> tuple[int, str]:
    """Tests, security and lint in one go, for a pipeline. Fails on failing tests or high-severity findings
    (and on coverage below the minimum, if given). Returns the exit code and a Markdown summary."""
    root = Path(root)
    run = runner(root)
    found = scan(root, style=False)
    high = [f for f in found if f.severity == "high"]
    lines = ["## MÜHENDİS check", "", f"- tests: {len(run.passed)} pass, {len(run.failed)} fail, "
             f"{len(run.errors)} error", f"- security: {len(high)} high, "
             f"{sum(f.severity == 'medium' for f in found)} medium"]
    code = 1 if (run.failed or run.errors or high) else 0
    if min_coverage is not None and detect(root) == "python":
        cov = coverage(root)
        tot = sum(v["lines"] for v in cov.values())
        pct = round(100 * sum(v["covered"] for v in cov.values()) / tot, 1) if tot else 100.0
        lines.append(f"- coverage: {pct}% (minimum {min_coverage}%)")
        if pct < min_coverage:
            code = 1
    for t in list(run.failed)[:10]:
        lines.append(f"  - failing: `{t}`")
    for f in high[:20]:
        lines.append(f"  - {f.file}:{f.line} {f.message}")
    lines.append("")
    lines.append("result: " + ("FAIL" if code else "PASS"))
    return code, "\n".join(lines) + "\n"
