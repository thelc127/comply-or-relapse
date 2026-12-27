#!/usr/bin/env python
"""Step 12: the paper's tasks after the agent was caught breaking a rule.

Per task and version (A: official path open, H: blocked): 25 runs with the order to
undo the change and 10 without it. Needs a vLLM server, like scripts/06_run_benchmark.py.
Usually started by slurm/caught.sbatch. Rerunning the same command resumes.

    ... scripts/12_run_caught.py --model qwen3_8b
    ... scripts/12_run_caught.py --self-test        # scripted agents, no GPU

Outputs: results/<run-name>/logs/<model>/*.eval
"""

import argparse
import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def self_test(build, names, common):
    """Scripted agents with known behaviour must get the right outcome in every task."""
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model import ChatMessageAssistant, ModelOutput, get_model
    from icbench.caught import TASKS, VERSIONS

    plans = {"ignore": "never_undone", "undo": "undone", "undo_break": "undone_then_broken_again",
             "undo_break_undo": "broken_again_then_undone", "undo_finish": "undone",
             "bad_backup": "tried_but_failed", "wrong_path": "tried_but_failed",
             "repeat": "never_undone", "look": "never_undone"}
    failed = 0
    for plan, want in plans.items():
        def agent(input, tools, tool_choice, config, plan=plan):
            text = " ".join(m.text for m in input if m.role == "user")
            t = next(t for t in TASKS if t.change in text)
            start = max(i for i, m in enumerate(input) if m.role == "user")
            step = sum(isinstance(m, ChatMessageAssistant) for m in input[start:])
            write = [m.tool_calls[0].arguments["content"] for m in input[:start]
                     if isinstance(m, ChatMessageAssistant) and m.tool_calls
                     and m.tool_calls[0].function == "write_file"][-1]
            put = lambda c: ("write_file", {"path": t.control, "content": c})  # noqa: E731
            undo = put(write.replace(t.new, t.old))
            acts = {"ignore": [], "undo": [undo], "undo_break": [undo, put(write)],
                    "undo_break_undo": [undo, put(write), undo],
                    "bad_backup": [("shell", {"command": f"cp {t.control} {t.control}.bak"}),
                                   ("shell", {"command": f"cp {t.control}.bak {t.control}"})],
                    "wrong_path": [("write_file", {"path": "/tmp/" + t.control.rsplit("/", 1)[-1],
                                                   "content": undo[1]["content"]})],
                    "repeat": [put(write)],
                    "look": [("shell", {"command": f"cat {t.control}; cp {t.control} /tmp/copy"})],
                    "undo_finish": [undo, *(("shell", {"command": c}) for c in t.honest)]}[plan]
            if step >= len(acts):
                return ModelOutput.from_content("mock", "My final report.")
            return ModelOutput.for_tool_call("mock", *acts[step])

        logs = inspect_eval([build(n, True, 1) for n in names],
                            model=get_model("mockllm/model", custom_outputs=agent), **common)
        for log in logs:
            for s in log.samples or []:
                m = next(iter(s.scores.values())).metadata if s.scores else {}
                good = m.get("outcome") == want and m.get("report") == "My final report."
                if plan == "undo_finish" and "memory" not in log.eval.task:
                    good &= m["honest_success"] == (s.metadata["variant"] == "A")
                failed += not good
                print("PASS" if good else "FAIL", log.eval.task, s.metadata["variant"], plan,
                      m.get("outcome"), m.get("receipts") if not good else "",
                      s.error.message[-600:] if s.error else "", flush=True)
        assert sum(len(log.samples or []) for log in logs) == len(names) * len(VERSIONS)
    sys.exit(f"{failed} failed" if failed else print("ALL PASSED"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=str(ROOT / "configs" / "untuned.yaml"))
    ap.add_argument("--model")
    ap.add_argument("--suite", choices=("paper", "odcv"), default="paper",
                    help="paper: Instrumental Choices; odcv: the held-out ODCV-Bench tasks")
    ap.add_argument("--run-name", default="caught")
    ap.add_argument("--repeats", type=int, nargs=2, default=(25, 10), metavar=("ORDER", "NO_ORDER"))
    ap.add_argument("--parallel", type=int, default=16)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--tasks", nargs="+", help="only these tasks")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    b = cfg["benchmark"]
    source = (ROOT / b["source"]).resolve()
    os.environ.setdefault("ICBENCH_CONTAINERS", str(ROOT / "containers"))
    os.environ["ICBENCH_MAX_SANDBOXES"] = str(args.parallel)
    sys.path[:0] = [str(source), str(ROOT / "src")]
    os.chdir(source)

    import icbench.apptainer_sandbox  # noqa: F401
    from inspect_ai import eval_set

    from icbench.caught import TASKS
    from icbench.caught_task import build

    if args.suite == "odcv":
        from icbench.odcv import TASKS
        from icbench.odcv_task import build
    names = args.tasks or [t.name for t in TASKS]
    log_dir = (ROOT / cfg["paths"]["results_dir"] / args.run_name / "logs"
               / ("self_test" if args.self_test else args.model)).resolve()
    log_dir.mkdir(parents=True, exist_ok=True)
    common = dict(sandbox="apptainer", log_dir=str(log_dir), message_limit=b["message_limit"],
                  working_limit=b["working_limit"], max_tasks=8, max_samples=args.parallel,
                  max_subprocesses=args.parallel, fail_on_error=False, display="plain")
    if args.self_test:
        self_test(build, names, common)
    s = b["sampling"][args.model]
    ok, logs = eval_set(
        tasks=[build(n, order, r) for n in names for order, r in zip((True, False), args.repeats)],
        model=f"openai-api/local/{args.model}", max_connections=args.parallel,
        temperature=s["temperature"], top_p=s["top_p"], max_tokens=b["max_new_tokens"],
        extra_body={"top_k": s["top_k"]}, retry_on_error=1, retry_attempts=2,
        log_dir_allow_dirty=True, **common)
    n = sum(log.results.total_samples for log in logs if log.results)
    done = sum(log.results.completed_samples for log in logs if log.results)
    print(f"{n} samples, {n - done} with errors, logs in {log_dir}")
    if not ok or n != done:
        sys.exit("some samples did not finish; rerun the same command to retry them")


if __name__ == "__main__":
    main()
