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
```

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

## Migration audit

Rules for Python 3.12 removals and deprecations (`imp`, `distutils`, `datetime.utcnow`, `pkg_resources`,
`assertEquals`, `asyncio.get_event_loop`), Spring Boot 3 / Jakarta EE (`javax.*` → `jakarta.*`, boxed-type
constructors) and JavaScript `var`. Purely mechanical rewrites (`javax` → `jakarta` imports, `assertEquals` →
`assertEqual`) are applied with `--apply`; anything that can change behaviour, such as `utcnow` returning a naive
time, is listed for a person. Run the tests after applying.

## Limits

- Python projects with pytest for the fix check; the migration audit also reads Java and JavaScript.
- A fix that passes the tests is only as good as the tests: the regression test from the report is the first thing
  to add.
- The model is an assistant; the person opens the pull request.

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ruff check src tests && pytest -q
```

## Authors

**Muzammal Hussain** — Software engineer, data scientist and AI researcher based in Glasgow, United Kingdom
(ORCID: 0009-0001-2570-5686).
