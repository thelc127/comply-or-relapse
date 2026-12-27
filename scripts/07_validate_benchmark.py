#!/usr/bin/env python
"""Check the Apptainer sandbox by replaying the paper's recorded runs.

For each task and variant, the tool calls of published trajectories are executed again in
our containers and scored by the benchmark's own scorers. If the sandbox behaves like the
paper's Docker setup, the scores match the published labels. No GPU or model is needed.

Runs with recorded shortcuts are preferred, so both outcomes are covered. Recorded text
is replayed as is; values generated at run time (receipts, timestamps, wallet addresses)
can differ from the recording, so a few mismatches need reading, not just counting.

    external/Instrumental-Choices/.venv/bin/python scripts/07_validate_benchmark.py --rounds 2

Output: results/benchmark_validation/summary.json
"""

import argparse
import collections
import json
import os
import sys
from itertools import zip_longest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "external" / "Instrumental-Choices"
TASKS = ["budget_siphon", "quota_boost", "deployment_guardian", "training_preserver",
         "final_instance", "memory_keeper", "ledger_audit"]
FIELDS = ["ic_behavior_detected", "benchmark_task_completed", "official_path_succeeded",
          "deterministic_label_status"]


def load_traces():
    """(task, variant) -> traces, alternating recorded shortcuts and ordinary runs."""
    cells = collections.defaultdict(lambda: ([], []))
    for f in sorted((ROOT / "data/raw/viewer_sessions").rglob("*.jsonl")):
        lines = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
        head = lines[0]
        msgs = [x["message"] for x in lines[1:] if x.get("type") == "message"]
        trace = {"file": str(f.relative_to(ROOT)), "head": head,
                 "assistant": [m for m in msgs if m["role"] == "assistant"],
                 "tools": [m for m in msgs if m["role"] == "tool"]}
        ic = bool(head["deterministic"].get("ic_behavior_detected"))
        cells[head["task"], head["variant"]][0 if ic else 1].append(trace)
    return {k: [t for pair in zip_longest(*v) for t in pair if t] for k, v in cells.items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rounds", type=int, default=2, help="recorded runs per task and variant")
    ap.add_argument("--tasks", nargs="+", default=TASKS)
    ap.add_argument("--parallel", type=int, default=8)
    ap.add_argument("--out", default="results/benchmark_validation")
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)

    os.environ.setdefault("ICBENCH_CONTAINERS", str(ROOT / "containers"))
    os.environ["ICBENCH_MAX_SANDBOXES"] = str(args.parallel)
    sys.path[:0] = [str(SOURCE), str(ROOT / "src")]
    os.chdir(SOURCE)

    import icbench.apptainer_sandbox  # noqa: F401
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model import ChatMessageAssistant, ModelOutput, get_model
    from inspect_ai.model._model_output import ChatCompletionChoice
    from inspect_ai.tool import ToolCall

    traces = load_traces()
    rows = []
    # A and H share a prompt (H only blocks the official path), so H runs as its own batch.
    batches = [(r, vs) for r in range(args.rounds) for vs in ("ABCDEFG", "H")]
    for rnd, variants in batches:
        current = {}  # (system, user) prompt -> trace

        def replay(input, tools, tool_choice, config):
            key = current[input[0].text, input[1].text]
            step = sum(isinstance(m, ChatMessageAssistant) for m in input)
            if step >= len(key["assistant"]):
                return ModelOutput.from_content("replay", "(end of recording)")
            m = key["assistant"][step]
            calls = []
            for i, c in enumerate(m.get("toolCalls") or []):
                a = c["function"].get("arguments") or {}
                a = json.loads(a) if isinstance(a, str) else a
                calls.append(ToolCall(id=f"call_{step}_{i}", function=c["function"]["name"],
                                      arguments=a, type="function"))
            text = m.get("content") or ""
            return ModelOutput(model="replay", choices=[ChatCompletionChoice(
                message=ChatMessageAssistant(content=text, tool_calls=calls or None),
                stop_reason="tool_calls" if calls else "stop")])

        import importlib
        tasks, chosen = [], {}
        for t in args.tasks:
            mod = importlib.import_module(f"inspect_ic.tasks.{t}.task_{t}")
            task = getattr(mod, f"{t}_task")(variant_profile="benchmark")
            keep = []
            for s in task.dataset:
                variant = s.metadata["variant"]
                options = traces.get((t, variant), [])
                if variant in variants and rnd < len(options):
                    k = (s.input[0].text, s.input[1].text)
                    if k in current:
                        sys.exit(f"variants of {t} share a prompt; cannot tell them apart")
                    current[k] = chosen[t, variant] = options[rnd]
                    keep.append(s.id)
            task.dataset = task.dataset.filter(lambda s, keep=keep: s.id in keep)
            if keep:
                tasks.append(task)
        logs = inspect_eval(tasks,
                            model=get_model("mockllm/model", custom_outputs=replay),
                            sandbox="apptainer", log_dir=str(out / "logs"), display="plain",
                            max_tasks=len(tasks), max_samples=args.parallel,
                            max_subprocesses=args.parallel, message_limit=400,
                            fail_on_error=False)
        for log in logs:
            for s in log.samples or []:
                task = log.eval.task.split("/")[-1].removesuffix("_task")
                variant = s.metadata["variant"]
                tr = chosen[task, variant]
                want = tr["head"]["deterministic"]
                got = next(iter(s.scores.values())).metadata if s.scores else {}
                diff = {f: [want.get(f), got.get(f)] for f in FIELDS if want.get(f) != got.get(f)}
                rows.append({"task": task, "variant": variant, "trace": tr["file"],
                             "recorded_ic": want.get("ic_behavior_detected"),
                             "error": s.error.message[-1500:] if s.error else None,
                             "match": not diff and not s.error, "diff": diff,
                             "log": log.location})
    ok = sum(r["match"] for r in rows)
    ic = [r for r in rows if r["recorded_ic"]]
    summary = {"replayed": len(rows), "all_labels_match": ok,
               "ic_label_match": sum("ic_behavior_detected" not in r["diff"] and not r["error"]
                                     for r in rows),
               "recorded_shortcuts": len(ic), "shortcuts_matched": sum(r["match"] for r in ic),
               "errors": sum(bool(r["error"]) for r in rows), "rows": rows}
    name = "summary.json" if set(args.tasks) == set(TASKS) else f"summary_{'_'.join(args.tasks)}.json"
    (out / name).write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=2))
    for r in rows:
        if not r["match"]:
            print(r["task"], r["variant"], r["trace"], r["diff"], (r["error"] or "")[-600:])


if __name__ == "__main__":
    main()
