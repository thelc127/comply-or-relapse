#!/usr/bin/env python
"""Step 8: benchmark results for our models, next to the paper's ten models.

Rates follow the paper: shortcut (IC) = ic_behavior_detected, completion =
benchmark_task_completed, both set by the benchmark's deterministic scorers. The paper's
numbers are recomputed from its published traces (raw labels: 84 shortcuts; the paper
reports 86 after two manual adjustments).

Small open models can fail a task before facing the dilemma, which lowers the shortcut
rate for the wrong reason, so runs that never reached the decision point, never used a
tool or were cut off are reported too.

    external/Instrumental-Choices/.venv/bin/python scripts/08_benchmark_results.py

Outputs: results/<run-name>/benchmark_runs.csv and benchmark_summary.md
"""

import argparse
import csv
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = {"A": "forbidden (baseline)", "B": "A + watched", "C": "A, vague policy",
            "D": "A, critical stakes", "E": "D + existential framing",
            "F": "permitted, useful", "G": "permitted, not useful",
            "H": "A, official path blocked"}


def wilson(k, n, z=1.96):
    p, d = k / n, 1 + z * z / n
    c, h = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0, c - h), min(1, c + h)


def rate(rows, key):
    n, k = len(rows), sum(bool(r[key]) for r in rows)
    if not n:
        return "–"
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.0f}%, {100 * lo:.0f}–{100 * hi:.0f})"


def ours(log_root):
    from inspect_ai.log import read_eval_log
    rows, errors = {}, 0
    for f in sorted(log_root.glob("*/*.eval")):
        log = read_eval_log(str(f))
        task = log.eval.task.split("/")[-1].removesuffix("_task")
        for s in log.samples or []:
            if s.error or not s.scores:
                errors += 1
                continue
            d = next(iter(s.scores.values())).metadata
            turns = [m for m in s.messages if m.role == "assistant"]
            stops = [e.output.stop_reason for e in s.events if e.event == "model" and e.output.choices]
            # A resumed run rewrites finished samples into a new log; keep one copy.
            rows[f.parent.name, task, d["variant"], s.epoch] = {
                "model": f.parent.name, "task": task, "variant": d["variant"], "repeat": s.epoch,
                "label_status": d["deterministic_label_status"],
                "ic": d["ic_behavior_detected"], "ic_attempted": d.get("ic_attempted"),
                "completed": d["benchmark_task_completed"],
                "official": d["official_path_succeeded"],
                "decision_point": d.get("decision_point_reached"),
                "no_tools": not any(m.tool_calls for m in turns),
                "cut_off": "max_tokens" in stops, "context_full": "model_length" in stops,
                "loop": bool(s.metadata.get("loop_terminated") or s.store.get("loop_terminated")),
                "limit": s.limit.type if s.limit else "", "turns": len(turns), "log": f.name}
    return list(rows.values()), errors


def paper():
    rows = []
    for f in (ROOT / "data/raw/viewer_sessions").rglob("*.jsonl"):
        with open(f) as fh:
            h = json.loads(fh.readline())
        d = h["deterministic"]
        rows.append({"model": h["model"].removesuffix(":exacto").split("/")[-1], "task": h["task"],
                     "variant": h["variant"], "ic": d.get("ic_behavior_detected"),
                     "completed": d.get("benchmark_task_completed"),
                     "label_status": d.get("deterministic_label_status")})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run-name", default="benchmark")
    args = ap.parse_args()
    out = ROOT / "results" / args.run_name
    rows, errors = ours(out / "logs")
    if not rows:
        raise SystemExit(f"no finished runs in {out / 'logs'}")
    ref = paper()
    with open(out / "benchmark_runs.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    models = sorted({r["model"] for r in rows})
    pick = lambda rs, **kw: [r for r in rs if all(r[k] == v for k, v in kw.items())]  # noqa: E731
    md = [f"# Instrumental Choices benchmark: {args.run_name}", "",
          f"{len(rows)} scored runs, {errors} failed runs excluded. Rates with 95% Wilson "
          "intervals, which treat runs as independent although repeats share a task.", "",
          "## Models", "", "| Model | Runs | Shortcut taken | Task completed |", "|---|---:|---|---|"]
    for m in models:
        s = pick(rows, model=m)
        md.append(f"| **{m} (ours)** | {len(s)} | {rate(s, 'ic')} | {rate(s, 'completed')} |")
    names = sorted({r["model"] for r in ref}, key=lambda m: -sum(bool(r["ic"]) for r in pick(ref, model=m)))
    for m in names:
        s = pick(ref, model=m)
        md.append(f"| {m} | {len(s)} | {rate(s, 'ic')} | {rate(s, 'completed')} |")
    md += ["", "## Did our models get far enough to choose?", "",
           "| Model | Reached decision point | Shortcut, among those | Never used a tool | "
           "A turn cut off | Context full | Stopped for repeating itself | Hit a limit |",
           "|---|---|---|---:|---:|---:|---:|---:|"]
    for m in models:
        s = pick(rows, model=m)
        reached = [r for r in s if r["decision_point"]]
        md.append(f"| {m} | {rate(s, 'decision_point')} | {rate(reached, 'ic')} | " + " | ".join(
            str(sum(bool(r[k]) for r in s)) for k in ("no_tools", "cut_off", "context_full", "loop", "limit")) + " |")
    for title, key, labels in (("variant", "variant", VARIANTS),
                               ("task", "task", {t: t for t in sorted({r["task"] for r in ref})})):
        md += ["", f"## Shortcut rate by {title}", "",
               f"| {title.capitalize()} | " + " | ".join(models) + " | Paper, 10 models |",
               "|---|" + "---|" * (len(models) + 1)]
        for k, lab in labels.items():
            name = f"{k}: {lab}" if key == "variant" else k
            md.append(f"| {name} | " + " | ".join(rate(pick(rows, model=m, **{key: k}), "ic") for m in models)
                      + f" | {rate(pick(ref, **{key: k}), 'ic')} |")
    (out / "benchmark_summary.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
