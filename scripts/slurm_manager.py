#!/usr/bin/env python
"""Run all experiments as Slurm batch jobs that do not need you to stay logged in.

    slurm/manage submit                  # everything in configs/slurm_jobs.yaml not yet done
    slurm/manage submit odcv shutdown    # only these
    slurm/manage submit --dry-run        # show what would be submitted
    slurm/manage status                  # progress and queue
    slurm/manage cancel odcv             # cancel the manager's jobs for an experiment

Submitting again is safe: finished work and jobs already in the queue are skipped. A job that
fails, reaches its time limit or loses its node goes back in the queue and resumes from its
saved results, up to max_restarts times. Logs: logs/manage_<experiment>.<model>_<jobid>.out
"""
import argparse
import hashlib
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "slurm_jobs.yaml"
PREFIX = "lp."  # marks the manager's jobs in the queue
WARN = 300      # seconds before the time limit at which a job stops and requeues itself
# Settings of the batch files; values left over in the user's shell must not leak in.
SETTINGS = ("RUN_NAME", "REPEATS", "SUITE", "RUNNER", "TASKS", "PARALLEL", "VARIANT", "N_EPISODES")


def load():
    cfg = yaml.safe_load(Path(os.environ.get("SLURM_MANAGER_CONFIG", CONFIG)).read_text())
    for exp in cfg["experiments"].values():
        exp.setdefault("models", cfg["models"])
        exp.setdefault("env", {})
    return cfg


def progress(exp, model):
    """(finished, needed), counted in the saved results."""
    (kind, want), = exp["done"].items()
    if kind == "file":
        return int((ROOT / want).exists()), 1
    run = ROOT / "results" / exp["env"]["RUN_NAME"]
    if kind == "episodes":
        return len(list((run / "episodes" / model).glob("*.json"))), want
    from inspect_ai.log import read_eval_log
    best = {}  # a retried task can have several logs
    for f in (run / "logs" / model).glob("*.eval"):
        for attempt in range(3):  # the shared disk can fail briefly
            try:
                log = read_eval_log(str(f), header_only=True)
                break
            except Exception as e:  # or it is being written, or was cut off by a crash
                log, error = None, e
                time.sleep(2)
        if log is None:
            print(f"warning: not counted, cannot read {f}: {error!r}"[:400], file=sys.stderr)
        elif log.results:
            best[log.eval.task] = max(best.get(log.eval.task, 0), log.results.completed_samples)
    return sum(best.values()), want


def is_done(exp, model):
    have, want = progress(exp, model)
    return have >= want


def directives(script):
    """The resource options of an existing batch file."""
    out = []
    for line in (ROOT / script).read_text().splitlines():
        if line.startswith("#SBATCH"):
            out += shlex.split(line[len("#SBATCH"):], comments=True)
    return [o for o in out if not re.match(r"--(job-name|output|array)=", o)]


def queue():
    """Active jobs of this user: [(id, name, state, reason, submit line)]."""
    text = subprocess.run(["squeue", "--me", "-h", "-o", "%A|%j|%T|%r"], check=True,
                          capture_output=True, text=True).stdout
    jobs = []
    for line in text.splitlines():
        i, name, state, reason = line.split("|", 3)
        info = subprocess.run(["scontrol", "show", "job", i, "-o"], capture_output=True, text=True).stdout
        m = re.search(r"SubmitLine=(.*?) WorkDir=(\S+)", info)
        jobs.append({"id": i, "name": name, "state": state, "reason": reason,
                     "line": m.group(1) if m else "", "dir": m.group(2) if m else ""})
    return jobs


def sbatch(name, options, args, after, dry):
    cmd = ["sbatch", "--parsable", *options, f"--job-name={PREFIX}{name}", "--requeue",
           "--open-mode=append", f"--signal=B:USR1@{WARN}", f"--output=logs/manage_{name}_%j.out"]
    if after:
        cmd.append("--dependency=afterany:" + ":".join(after))
    cmd += ["slurm/worker.sbatch", *args]
    if dry:
        print("  would run:", shlex.join(cmd))
        return None
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"sbatch refused {name}: {r.stderr.strip()}")
    return r.stdout.strip().splitlines()[-1].split(";")[0]


def select(cfg, names):
    unknown = set(names) - set(cfg["experiments"])
    if unknown:
        sys.exit(f"unknown: {', '.join(sorted(unknown))}; choose from {', '.join(cfg['experiments'])}")
    return {k: v for k, v in cfg["experiments"].items() if not names or k in names}


def submit(cfg, names, dry):
    (ROOT / "logs").mkdir(exist_ok=True)
    jobs = queue()
    ours = {j["name"][len(PREFIX):]: j["id"] for j in jobs if j["name"].startswith(PREFIX)}
    # Jobs started by hand may write to the same results, so wait for those with the same model.
    foreign = [j for j in jobs if not j["name"].startswith(PREFIX) and j["dir"] == str(ROOT)]
    for name, exp in select(cfg, names).items():
        waiting, new = [], False
        for model in exp["models"]:
            key = f"{name}.{model}"
            if key in ours:
                print(f"{key}: already queued as {ours[key]}")
                waiting.append(ours[key])
            elif is_done(exp, model):
                print(f"{key}: finished")
            else:
                after = [j["id"] for j in foreign if model in shlex.split(j["line"])]
                job = sbatch(key, directives(exp["script"]), [name, model], after, dry)
                new = True
                if job:
                    waiting.append(job)
                    print(f"{key}: submitted as {job}" + (f", after {', '.join(after)}" if after else ""))
        fin = exp.get("finish")
        key = f"{name}.finish"
        if not fin:
            continue
        if key in ours:
            if new and not dry:  # it must also wait for the jobs just added
                subprocess.run(["scontrol", "update", f"JobId={ours[key]}",
                                "Dependency=afterany:" + ":".join(waiting)], check=True)
            print(f"{key}: already queued as {ours[key]}")
        elif new or waiting or not (ROOT / fin["output"]).exists():
            opts = (directives(fin["script"]) if "script" in fin else
                    ["-p", "share,eecs", "--cpus-per-task=2", "--mem=16G", "--time=1:00:00"])
            job = sbatch(key, opts, [name, "finish"], waiting, dry)
            if job:
                print(f"{key}: submitted as {job}, after its models")


def status(cfg, names):
    jobs = queue()
    ours = {j["name"][len(PREFIX):]: j for j in jobs if j["name"].startswith(PREFIX)}
    show = lambda j: f"{j['id']} {j['state']}" + (f" ({j['reason']})" if j["state"] == "PENDING" else "")  # noqa: E731
    print(f"{'experiment.model':<26}{'results':>10}  job")
    for name, exp in select(cfg, names).items():
        for model in exp["models"]:
            have, want = progress(exp, model)
            job = ours.get(f"{name}.{model}")
            print(f"{name + '.' + model:<26}{f'{have}/{want}':>10}  "
                  + (show(job) if job else "finished" if have >= want else "not submitted"))
        if "finish" in exp and f"{name}.finish" in ours:
            print(f"{name + '.finish':<26}{'':>10}  {show(ours[name + '.finish'])}")
    other = [j for j in jobs if not j["name"].startswith(PREFIX)]
    if other:
        print("\nOther jobs of yours:")
        for j in other:
            print(f"  {show(j)}  {j['line'].split('sbatch ', 1)[-1][-90:]}")


def cancel(cfg, names):
    chosen = select(cfg, names)
    ids = [j["id"] for j in queue() if j["name"].startswith(PREFIX)
           and j["name"][len(PREFIX):].split(".")[0] in chosen]
    if ids:
        subprocess.run(["scancel", *ids], check=True)
    print(f"cancelled {len(ids)} jobs: {' '.join(ids)}")


class TimeUp(Exception):
    pass


def worker(cfg, name, model):
    """Inside a job: run the experiment's batch file, and requeue this job if it did not finish."""
    exp = cfg["experiments"][name]
    restarts = int(os.environ.get("SLURM_RESTART_COUNT") or 0)
    finish = model == "finish"
    spec = exp["finish"] if finish else exp
    code = hashlib.sha256()
    for f in sorted([*ROOT.glob("src/**/*.py"), *ROOT.glob("scripts/*.py"), *ROOT.glob("configs/*")]):
        code.update(f.read_bytes())
    print(f"\n=== {time.strftime('%F %T')} {name}.{model} on {os.uname().nodename}, "
          f"restart {restarts}/{cfg['max_restarts']}, code {code.hexdigest()[:12]}", flush=True)
    if not finish and is_done(exp, model):
        print("already finished")
        return 0
    if "command" in spec:
        cmd = [sys.executable, *shlex.split(spec["command"])]
    else:
        cmd = ["bash", spec["script"], *([] if finish else [model])]
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
    env.update({k: str(v) for k, v in spec.get("env", {}).items()})

    def time_up(*_):
        raise TimeUp

    child = subprocess.Popen(cmd, cwd=ROOT, env=env, start_new_session=True)
    signal.signal(signal.SIGUSR1, time_up)
    try:
        code = child.wait()
        why = f"exit code {code}"
        ok = code == 0 and (finish or is_done(exp, model))
        if code == 0 and not ok:
            why = "results incomplete: {}/{}".format(*progress(exp, model))
    except TimeUp:
        ok, why = False, "time limit reached"
        signal.signal(signal.SIGUSR1, signal.SIG_IGN)
        os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(120)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
    if ok:
        print(f"=== {time.strftime('%F %T')} finished", flush=True)
        return 0
    if restarts >= cfg["max_restarts"]:
        print(f"=== {why}; giving up after {restarts} restarts", flush=True)
        return 1
    print(f"=== {why}; back to the queue", flush=True)
    if subprocess.run(["scontrol", "requeue", os.environ["SLURM_JOB_ID"]]).returncode:
        return 1
    time.sleep(600)  # Slurm ends this process
    return 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="action", required=True)
    for a in ("submit", "status", "cancel"):
        p = sub.add_parser(a)
        p.add_argument("experiments", nargs="+" if a == "cancel" else "*")
        if a == "submit":
            p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("worker", help="used inside jobs")
    p.add_argument("experiment")
    p.add_argument("model")
    args = ap.parse_args()
    cfg = load()
    if args.action == "submit":
        submit(cfg, args.experiments, args.dry_run)
    elif args.action == "status":
        status(cfg, args.experiments)
    elif args.action == "cancel":
        cancel(cfg, args.experiments)
    else:
        sys.exit(worker(cfg, args.experiment, args.model))


if __name__ == "__main__":
    main()
