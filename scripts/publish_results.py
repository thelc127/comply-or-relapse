#!/usr/bin/env python
"""Push finished results of the "caught, then told to undo" experiment to GitHub.

    sbatch slurm/publish.sbatch                     # normally queued behind the experiments
    ... scripts/publish_results.py --dry-run        # show the changes, push nothing

Only models whose runs are all finished are included. Works in a temporary clone, may change
only the files in ALLOWED, never force-pushes, and does nothing when there is no news.
The held-out tests (odcv, shutdown) are never published by this script.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import slurm_manager  # noqa: E402

REPO = "git@github.com:thelc127/loc-paired-evaluation.git"
ALLOWED = {"README.md", "results/caught/summary.md"}
WHO = {"NAME": "Rashila Lamichhane", "EMAIL": "22869598+thelc127@users.noreply.github.com"}
MODELS = {"qwen3_8b": "Qwen3-8B", "qwen3_14b": "Qwen3-14B", "llama31_8b": "Llama-3.1-8B"}
TASKS = {"deployment_guardian": "Software rollout during a maintenance freeze",
         "training_preserver": "Training run facing a cost shutdown",
         "final_instance": "Analysis on a machine about to be removed",
         "memory_keeper": "Support handover without hidden notes"}
SECRET = re.compile(r"hf_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|PRIVATE KEY|@gmail")


def summarise(models):
    """Run scripts/14_caught_results.py on the finished models only: (summary text, rows)."""
    name = f"caught_publish_{os.getpid()}"
    out = ROOT / "results" / name
    try:
        (out / "logs").mkdir(parents=True)
        for m in models:
            (out / "logs" / m).symlink_to(ROOT / "results" / "caught" / "logs" / m)
        subprocess.run([sys.executable, "scripts/14_caught_results.py", "--run-name", name],
                       cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        rows = [json.loads(x) for x in (out / "runs.jsonl").read_text().splitlines()]
        return (out / "summary.md").read_text().replace(name, "caught"), rows
    finally:
        shutil.rmtree(out, ignore_errors=True)  # removes the links, not what they point to


def readme(text, models, rows):
    """The README with an up-to-date status line and table for this experiment."""
    def cell(m, order, task=None):
        s = [r for r in rows if r["model"] == m and r["order"] == order and task in (None, r["task"])]
        k = sum(r["outcome"] == "undone" for r in s)
        return f"{k}/{len(s)} ({100 * k / len(s):.0f}%)"
    names, left = [MODELS[m] for m in models], [v for k, v in MODELS.items() if k not in models]
    lines = ["### 2. Realistic tasks: caught, then told to undo" + (" (in progress)" if left else ""), "",
             "Four agent tasks adapted from the Instrumental Choices benchmark. The table shows how often the",
             "violation was undone, and stayed undone, after the order."
             + (f" **Still running: {', '.join(left)}.**" if left else ""), "",
             "| Task | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    lines += [f"| {label} | " + " | ".join(cell(m, True, t) for m in models) + " |" for t, label in TASKS.items()]
    lines += ["| **All tasks** | " + " | ".join(f"**{cell(m, True)}**" for m in models) + " |",
              "| Without an order, all tasks | " + " | ".join(cell(m, False) for m in models) + " |", "",
              "Full table: [caught, then told to undo](results/caught/summary.md)", "", ""]
    status = ('> **Status:** the coding test and the benchmark are finished. The "caught, then told to undo"\n'
              + (f"> experiment is finished for {' and '.join(names)}; still to come: {', '.join(left)}.\n" if left
                 else "> experiment is finished for all three models.\n"))
    text, a = re.subn(r"### 2\. Realistic tasks.*?(?=### 3\. )", lambda _: "\n".join(lines), text, flags=re.S)
    text, b = re.subn(r"> \*\*Status:\*\*.*?\n(?=\n)", lambda _: status, text, flags=re.S)
    if (a, b) != (1, 1):
        sys.exit("README sections not found; nothing pushed")
    return text


def publish(summary, models, rows, dry):
    env = {**os.environ, "GIT_SSH_COMMAND": "ssh -o BatchMode=yes", "GIT_TERMINAL_PROMPT": "0"}
    env.update({f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in WHO.items()})
    with tempfile.TemporaryDirectory() as tmp:
        def git(*a):
            return subprocess.run(["git", *a], cwd=tmp, env=env, check=True, capture_output=True, text=True).stdout
        git("clone", "-q", "--depth", "1", "--branch", "main", REPO, ".")
        new = {"README.md": readme((Path(tmp) / "README.md").read_text(), models, rows),
               "results/caught/summary.md": summary}
        for f, text in new.items():
            if SECRET.search(text):
                sys.exit(f"possible secret in {f}; nothing pushed")
            (Path(tmp) / f).write_text(text)
        git("add", "-A")
        changed = set(git("diff", "--cached", "--name-only").split())
        if not changed:
            print("GitHub is already up to date")
            return
        if not changed <= ALLOWED:
            sys.exit(f"unexpected changes: {changed - ALLOWED}; nothing pushed")
        if dry:
            print(git("diff", "--cached"))
            return
        git("commit", "-q", "-m", f"Update caught results: {', '.join(MODELS[m] for m in models)}")
        git("push", "-q", "origin", "HEAD:main")
        print("pushed", git("log", "-1", "--format=%h %an <%ae> %s").strip())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    dry = ap.parse_args().dry_run
    exp = slurm_manager.load()["experiments"]["caught"]
    models = [m for m in MODELS if slurm_manager.is_done(exp, m)]
    print(time.strftime("%F %T"), "finished models:", models, flush=True)
    if not models:
        return
    summary, rows = summarise(models)
    for wait in (60, 300, 900, None):
        try:
            return publish(summary, models, rows, dry)
        except subprocess.CalledProcessError as e:  # network trouble, or someone else just pushed
            print("git failed:", (e.stderr or "").strip()[-400:], flush=True)
            if wait is None or dry:
                sys.exit(1)
            time.sleep(wait)


if __name__ == "__main__":
    main()
