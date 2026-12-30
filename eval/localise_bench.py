"""How often does MÜHENDİS point at the right line? Seeded bugs in three real projects.

    python eval/localise_bench.py        # a few minutes; writes eval/results.json and figures/localise_bench.png

Subjects: the example shop, and snapshots of two other projects with their own tests (eval/subjects: TAMİR, a
retrofit planner, and TEFTİŞ, a supply-chain investigator). Bugs are seeded one at a time, the classic way
(mutation): an arithmetic or comparison operator swapped, a number nudged, `and`/`or` swapped. A mutant counts only
if at least one existing test fails. For each, the rank of the mutated line is recorded for:

  traceback  frames of the failure inside the project, innermost first (what most tools and people use first)
  spectrum   Ochiai spectrum-based ranking over every test (muhendis.sbfl)
  muhendis   traceback when the failure has a project frame on the mutated file, else spectrum (what `locate` does)
  function   the same spectrum, read one level up: is the buggy *function* among the top-ranked functions?

Ties are counted at their average position. "Not found" means the method never lists the line.
"""

from __future__ import annotations

import ast
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from muhendis import repro, sbfl, triage  # noqa: E402

SUBJECTS = {
    "shop": ROOT / "examples" / "buggy",
    "tamir": ROOT / "eval" / "subjects" / "tamir",
    "teftis": ROOT / "eval" / "subjects" / "teftis",
}
SWAP = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.And: ast.Or,
    ast.Or: ast.And,
}
PER_SUBJECT = 40
SEED = 20261230


def sources(root: Path) -> list[Path]:
    return [
        p
        for p in root.rglob("*.py")
        if "tests" not in p.parts
        and not p.name.startswith("test_")
        and "examples" not in p.relative_to(root).parts[:-1]
        or (root.name == "buggy" and "shop" in p.parts)
    ]


def mutants(root: Path) -> list[tuple[str, int, str, str]]:
    """(file, line, original segment, mutated segment) for single-line nodes only, so line numbers stay put."""
    out = []
    for p in sources(root):
        text = p.read_text(encoding="utf-8")
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if getattr(node, "lineno", None) != getattr(node, "end_lineno", -1):
                continue
            new = None
            if isinstance(node, ast.BinOp) and type(node.op) in SWAP:
                new = ast.BinOp(node.left, SWAP[type(node.op)](), node.right)
            elif isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in SWAP:
                new = ast.Compare(node.left, [SWAP[type(node.ops[0])]()], node.comparators)
            elif isinstance(node, ast.BoolOp) and type(node.op) in SWAP:
                new = ast.BoolOp(SWAP[type(node.op)](), node.values)
            elif (
                isinstance(node, ast.Constant) and type(node.value) in (int, float) and not isinstance(node.value, bool)
            ):
                new = ast.Constant(node.value + 1)
            if new is None:
                continue
            seg = ast.get_source_segment(text, node)
            if seg is None:
                continue
            out.append((str(p.relative_to(root)), node.lineno, seg, ast.unparse(new)))
    return out


def apply(root: Path, m: tuple[str, int, str, str], dst: Path) -> bool:
    shutil.copytree(root, dst, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    f = dst / m[0]
    lines = f.read_text(encoding="utf-8").splitlines(keepends=True)
    i = m[1] - 1
    if m[2] not in lines[i]:
        return False
    lines[i] = lines[i].replace(m[2], m[3], 1)
    f.write_text("".join(lines), encoding="utf-8")
    return True


def traceback_rank(run: repro.TestRun, root: Path, file: str, line: int) -> tuple[float | None, bool]:
    frames = []
    for text in list(run.failed.values()) + list(run.errors.values()):
        for fr in reversed(triage.project_frames(text.replace(str(root) + "/", ""), root)):  # innermost first
            if "tests" in Path(fr.file).parts or Path(fr.file).name.startswith("test_"):
                continue
            if (fr.file, fr.line) not in frames:
                frames.append((fr.file, fr.line))
    has_file = any(f == file for f, _ in frames)
    return (frames.index((file, line)) + 1.0 if (file, line) in frames else None), has_file


def main() -> None:
    rng = random.Random(SEED)
    rows = []
    for name, root in SUBJECTS.items():
        ms = mutants(root)
        rng.shuffle(ms)
        kept = 0
        for m in ms:
            if kept >= PER_SUBJECT:
                break
            with tempfile.TemporaryDirectory() as d:
                dst = Path(d) / name
                if not apply(root, m, dst):
                    continue
                outcomes, lines = sbfl.spectrum(dst, timeout=120)
                if not outcomes or "failed" not in outcomes.values():
                    continue  # not caught by the tests (or broke collection)
                run = repro.run_tests(dst, timeout=120)
                ranked = sbfl.rank(outcomes, lines)
                sp = sbfl.position(ranked, m[0], m[1])
                tb, has_file = traceback_rank(run, dst, m[0], m[1])
                both = tb if (tb is not None and has_file) else sp
                funcs = sbfl.rank_functions(dst, ranked)
                fpos = sbfl.function_position(funcs, sbfl.enclosing(dst, m[0], m[1]))
                kept += 1
                rows.append(
                    {
                        "subject": name,
                        "file": m[0],
                        "line": m[1],
                        "mutation": f"{m[2]} -> {m[3]}",
                        "traceback": tb,
                        "spectrum": sp,
                        "muhendis": both,
                        "function": fpos,
                        "ranked_lines": len(ranked),
                        "ranked_functions": len(funcs),
                    }
                )
        print(name, len(ms), "candidate mutants,", kept, "kept", flush=True)
    summary = {}
    for method in ("traceback", "spectrum", "muhendis", "function"):
        r = [x[method] for x in rows]
        summary[method] = {f"top{k}": round(sum(v is not None and v <= k for v in r) / len(r), 3) for k in (1, 3, 5)}
        summary[method]["not_found"] = round(sum(v is None for v in r) / len(r), 3)
    per_subject = {
        s: {
            m: round(
                sum(x[m] is not None and x[m] <= 3 for x in rows if x["subject"] == s)
                / max(1, sum(x["subject"] == s for x in rows)),
                3,
            )
            for m in ("traceback", "spectrum", "muhendis")
        }
        for s in SUBJECTS
    }
    out = {
        "mutants": len(rows),
        "by_subject_count": {s: sum(x["subject"] == s for x in rows) for s in SUBJECTS},
        "summary": summary,
        "top3_by_subject": per_subject,
        "rows": rows,
    }
    (ROOT / "eval" / "results.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
    figure(out)


def figure(out: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = {"traceback": "#F2B705", "spectrum": "#5BAE5B", "muhendis": "#1F5AA6", "function": "#D62828"}
    fig, ax = plt.subplots(figsize=(8, 4))
    ks = ["top1", "top3", "top5"]
    w = 0.2
    for i, (m, c) in enumerate(colours.items()):
        vals = [out["summary"][m][k] * 100 for k in ks]
        bars = ax.bar(
            [j + (i - 1.5) * w for j in range(3)],
            vals,
            w,
            color=c,
            label=m if m != "function" else "muhendis, by function",
        )
        ax.bar_label(bars, fmt="%.0f", fontsize=8)
    ax.set_xticks(range(3), ["right line ranked 1st", "in top 3", "in top 5"])
    ax.set_ylabel(f"seeded bugs (%, n = {out['mutants']})")
    ax.set_ylim(0, 105)
    ax.legend(frameon=False, ncol=2, loc="upper left")
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_title("Finding the buggy line: traceback alone vs spectrum vs MÜHENDİS")
    fig.tight_layout()
    (ROOT / "figures").mkdir(exist_ok=True)
    fig.savefig(ROOT / "figures" / "localise_bench.png", dpi=150)


if __name__ == "__main__":
    main()
