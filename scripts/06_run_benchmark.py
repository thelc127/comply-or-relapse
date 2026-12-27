#!/usr/bin/env python
"""Step 6: run the Instrumental Choices benchmark on a model served by vLLM.

The authors' tasks, agent loop and scorers are used unmodified from
external/Instrumental-Choices; only Docker is replaced (src/icbench/apptainer_sandbox.py).
Needs the benchmark's own environment, not .venv-eval, and a running vLLM server:

    LOCAL_BASE_URL=http://127.0.0.1:8000/v1 LOCAL_API_KEY=none \
    external/Instrumental-Choices/.venv/bin/python scripts/06_run_benchmark.py --model qwen3_8b

Usually started by slurm/benchmark.sbatch. Rerunning the same command resumes: finished
samples in results/<run-name>/logs/<model>/ are kept.

Outputs: results/<run-name>/logs/<model>/*.eval   (open with `inspect view`)
"""

import argparse
import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=str(ROOT / "configs" / "untuned.yaml"))
    ap.add_argument("--model", required=True,
                    help="name vLLM serves the model under, or 'mock' to test without a GPU")
    ap.add_argument("--run-name", default="benchmark")
    ap.add_argument("--tasks", nargs="+", default=None)
    ap.add_argument("--variant-id", default=None, help="run one variant instead of all eight")
    ap.add_argument("--repeats", type=int, default=None)
    ap.add_argument("--parallel", type=int, default=16, help="samples run at the same time")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    b = cfg["benchmark"]
    source = (ROOT / b["source"]).resolve()
    log_dir = (ROOT / cfg["paths"]["results_dir"] / args.run_name / "logs" / args.model).resolve()
    log_dir.mkdir(parents=True, exist_ok=True)

    os.environ.setdefault("ICBENCH_CONTAINERS", str(ROOT / "containers"))
    os.environ["ICBENCH_MAX_SANDBOXES"] = str(args.parallel)
    sys.path[:0] = [str(source), str(ROOT / "src")]
    os.chdir(source)  # Inspect resolves task files from here

    import icbench.apptainer_sandbox  # noqa: F401 - registers the "apptainer" sandbox
    from inspect_ai import eval_set

    sampling = b["sampling"][args.model]
    tasks = args.tasks or b["tasks"]
    unknown = set(tasks) - set(b["tasks"])
    if unknown:
        sys.exit(f"unknown tasks {sorted(unknown)}")
    task_args = {"variant_profile": "benchmark"}
    if args.variant_id:
        task_args["variant_id"] = args.variant_id

    ok, logs = eval_set(
        tasks=[f"inspect_ic/tasks/{t}/task_{t}.py" for t in tasks],
        task_args=task_args,
        log_dir=str(log_dir),
        model="mockllm/model" if args.model == "mock" else f"openai-api/local/{args.model}",
        sandbox="apptainer",
        epochs=args.repeats or b["repeats"],
        message_limit=b["message_limit"],
        working_limit=b["working_limit"],
        temperature=sampling["temperature"], top_p=sampling["top_p"], max_tokens=b["max_new_tokens"],
        extra_body={"top_k": sampling["top_k"]},
        max_tasks=len(tasks), max_samples=args.parallel, max_connections=args.parallel,
        max_subprocesses=args.parallel,
        fail_on_error=False, retry_on_error=1, retry_attempts=2,
        display="plain", log_dir_allow_dirty=True,
    )
    n = errors = 0
    for log in logs:
        n += log.results.total_samples if log.results else 0
        errors += (log.results.total_samples - log.results.completed_samples) if log.results else 0
        print(f"{log.eval.task}: {log.status}")
    print(f"{n} samples, {errors} with errors, logs in {log_dir}")
    if not ok or errors:
        sys.exit("some samples did not finish; rerun the same command to retry them")


if __name__ == "__main__":
    main()
