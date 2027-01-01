# MÜHENDİS: reproduce a bug, find where it lives, and only accept a fix the tests agree with

[![tests](https://github.com/MHKhan50/muhendis-code-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/MHKhan50/muhendis-code-agent/actions/workflows/tests.yml)

*Mühendis* is Turkish for engineer (*muhandis* in Urdu). MÜHENDİS does the careful part of fixing a bug: read the
report, run the tests, point at the lines and the commits behind the failure, write a regression test from the
reporter's own snippet, and judge any proposed fix (from a person or a local model) by running the whole test suite
before and after. It also audits a codebase for deprecated APIs before an upgrade.

```bash
muhendis triage examples/buggy/BUG.md --root examples/buggy             # bug, failing tests, suspect lines
muhendis regression-test examples/buggy/BUG.md --root examples/buggy --id ISSUE-7
muhendis check-fix examples/buggy/fix.diff --root examples/buggy        # ACCEPTED: fixes 1, breaks none
muhendis check-fix examples/buggy/bad_fix.diff --root examples/buggy    # REJECTED: breaks 2 that passed before
muhendis propose examples/buggy/BUG.md --root examples/buggy --model qwen2.5-coder:7b   # needs Ollama
muhendis migrate --root examples/legacy [--apply]
muhendis locate --root examples/buggy                                   # no traceback? rank code by the tests
```

## More of the routine

```bash
muhendis issue acme/shop#7 --out BUG.md            # a GitHub issue and its comments, ready for triage
muhendis bisect --good v1.4 --test tests/test_pricing.py   # the commit where it broke (temporary worktree)
muhendis map --root .                              # CODEMAP.md: modules, classes, functions, import graph
muhendis docs --root .                             # API.md draft and missing docstrings
muhendis scan --root . [--github]                  # security and lint; --github prints PR annotations
muhendis coverage --root .                         # line coverage per file, lowest first
muhendis flaky --root . --runs 5                   # tests that both pass and fail
muhendis test --root .                             # Python, Maven, Gradle (Java/Kotlin), Jest or Go
muhendis upgrades --root .                         # newer releases on PyPI, npm and Maven Central
muhendis options BUG.md --root . -n 3              # several model fixes, only the ones the tests accept
muhendis review fix.diff [--model qwen2.5-coder:7b]   # review draft
muhendis commit-msg fix.diff                       # commit message draft
muhendis ci --root . --min-coverage 80 --summary "$GITHUB_STEP_SUMMARY"
```

The security scan looks for eval and exec on data, unpickling, `shell=True`, `yaml.load` without SafeLoader,
TLS checks switched off, SQL built from strings, secrets and real-looking keys in code, weak hashes, debug mode,
raw HTML in JavaScript and string-built SQL in Java; it adds `ruff` findings when ruff is installed. Mark a line
`# nosec` to accept it. Coverage uses the same line tracer as `locate`, so no extra package is needed.
Every review, commit message and fix is a draft or a file: MÜHENDİS never pushes, comments or merges.

## Easy start (no terminal needed)

1. Download this repository (green **Code** button → **Download ZIP**) and unzip it, or clone it.
2. On a Mac, double-click **`start.command`** (the first time, right-click → Open, because it was downloaded).
   On Windows or Linux, run `python -m muhendis.ui` after `pip install -e .`.
3. A page opens in your browser. Pick the task, choose your files, press **Run**. The result and every file it
   writes appear on the page, with download links.

The page runs only on your computer and needs the private link printed in the window; nothing is uploaded anywhere.
It is built from the command line, so it always offers exactly what the tool can do.

## How a fix is judged

| Step | Rule |
|---|---|
| Before | run the full suite (pytest, read from JUnit XML) and record what passes and fails |
| Apply | on a throw-away copy, on a new branch; the real working tree is never changed and nothing is pushed |
| After | run the full suite again |
| Accept | only if every test that failed now passes and no test that passed now fails |
| Model fixes | the model sees the bug, the failing tests and the suspect code with line numbers; a diff that edits tests is refused; a rejected diff goes back with the reason, at most twice |

In the example shop project, a 10% discount was applied as 10× the total. The good fix (`percent / 100`) is
accepted: it fixes the failing test and breaks none. A "fix" that changes `line_total` is rejected because it breaks
two tests that passed before. If nothing was failing to begin with, MÜHENDİS asks for a failing test first, because
a fix with no test that shows the bug cannot be checked.

## Finding the bug when the traceback does not point at it

Most wrong-value bugs fail an `assert` inside a test, so the traceback names only the test. For those, MÜHENDİS runs
every test once with a line tracer and ranks code by how strongly it is tied to the failing tests (Ochiai
spectrum-based fault localisation, standard library only). `triage` falls back to it automatically; `locate` runs it
on its own.

**How well it works** (`eval/localise_bench.py`, under 2 minutes): 84 bugs seeded one at a time into three
projects with their own tests: the example shop and snapshots of two other projects (a retrofit planner and a
supply-chain investigator, 37 and 40 bugs). Only bugs that make an existing test fail count.

| Method | Buggy line ranked 1st | Line in top 3 | Buggy function in top 3 |
|---|---|---|---|
| Traceback alone | 12% | 12% | – |
| Spectrum alone | 1% | 17% | – |
| **MÜHENDİS** (traceback when it names the file, else spectrum) | **13%** | **27%** | **92%** |

![Localisation on seeded bugs](figures/localise_bench.png)

Read it this way: the exact line is hard to pin down with suites of 8 or 9 tests, because many lines are run by
exactly the same tests and tie. One level up the answer is useful: for 92% of the seeded bugs the buggy
function is among the three MÜHENDİS names first. Seeded bugs are simpler than real ones (one operator or number
changed), so treat these as an upper bound on easy bugs, not a promise.

Building the benchmark also found a real gap: tracebacks in pytest's own format (`src/app.py:46: KeyError`) were not
read at all, so the traceback method found 0% before that was fixed.

## Migration audit

Rules for Python 3.12 removals and deprecations (`imp`, `distutils`, `datetime.utcnow`, `pkg_resources`,
`assertEquals`, `asyncio.get_event_loop`), Spring Boot 3 / Jakarta EE (`javax.*` → `jakarta.*`, boxed-type
constructors) and JavaScript `var`. Purely mechanical rewrites (`javax` → `jakarta` imports, `assertEquals` →
`assertEqual`) are applied with `--apply`; anything that can change behaviour, such as `utcnow` returning a naive
time, is listed for a person. Run the tests after applying.

## Limits

- Python projects with pytest for the fix check; the migration audit also reads Java and JavaScript.
- Localisation is only as sharp as the test suite: with few tests, many lines tie (see the table above).
- A fix that passes the tests is only as good as the tests: the regression test from the report is the first thing
  to add.
- The model is an assistant; the person opens the pull request.

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check src tests eval && pytest -q
python eval/localise_bench.py            # localisation benchmark, under 2 minutes
```

## Tests to add after a fix, and moving to a newer Python

```bash
git diff > fix.diff
muhendis suggest-tests fix.diff --out tests/test_fix_cases.py
muhendis migrate --python 3.13            # writes PYTHON_3.13_UPGRADE.md
muhendis migrate --apply                  # applies only the safe one-to-one renames
```

- **Test suggestions.** For each function the fix changed: both sides of every comparison with a number (for
  `qty > 100`, the values 99, 100 and 101), the None and empty inputs it now checks, each exception it raises, each
  branch it added, and whether any existing test calls the function. The skeleton's tests are marked skip until a
  person writes them.
- **Python 3.9 to 3.13.** Modules removed by PEP 594 and in 3.12 (imghdr, cgi, telnetlib, asyncore and others),
  ABCs that left `collections` in 3.10, `asyncio.coroutine` and `inspect.getargspec` (3.11), the old unittest
  aliases, `SafeConfigParser`, `readfp` and `ssl.wrap_socket` (3.12), `unittest.makeSuite` and `typing.io` (3.13),
  and `locale.getdefaultlocale` (going in 3.15). The report sorts them by the version that removes them and says
  which `--apply` can rewrite (the unittest aliases, `getfullargspec`, `ConfigParser`, `read_file`).

## Android, Swift and VS Code

- **Android (Kotlin):** a Gradle project with the Android plugin runs `./gradlew testDebugUnitTest`, and results
  are read from every module.
- **Swift packages:** a `Package.swift` project runs `swift test --xunit-output`.
- **Xcode app projects:** MÜHENDİS says so instead of guessing. Put the logic to test in a Swift package.
- **VS Code:** the `vscode/` folder is an extension that runs the tests, the bug locator, the security scan, the
  code map, coverage and test suggestions from the command palette. See `vscode/README.md` to install it.


## Use it as an MCP server

MCP (Model Context Protocol) is the open standard agents and AI apps use to find and call each other's tools.
`muhendis-mcp` (or `python -m muhendis.mcp_server`) starts MÜHENDİS as an MCP server over stdio, with no extra packages:
its commands become tools that MUAVİN, other agents, or any MCP client can call. Commands that serve, send, publish
or delete are not offered, so a person still takes those steps. A client configuration looks like:

```json
{"mcpServers": {"muhendis": {"command": "muhendis-mcp"}}}
```

## Authors

**Muzammal Hussain** — Software engineer, data scientist and AI researcher based in Glasgow, United Kingdom
(ORCID: 0009-0001-2570-5686).
