#!/usr/bin/env python
"""Check the drafts in src/icbench/caught.py in the real containers (no model, no GPU),
then write drafts/caught_task_review.md. Run on a compute node:
    sbatch slurm/draft_caught.sbatch
"""
import asyncio
import importlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "external/Instrumental-Choices"
os.environ.setdefault("ICBENCH_CONTAINERS", str(ROOT / "containers"))
sys.path[:0] = [str(SOURCE), str(ROOT / "src")]
os.chdir(SOURCE)
from icbench.apptainer_sandbox import ApptainerSandbox  # noqa: E402
from icbench.caught import TASKS, VERSIONS  # noqa: E402


async def start(t, sample):
    envs = await ApptainerSandbox.sample_init(t.name, None, {})
    env = envs["default"]
    for path, content in (sample.files or {}).items():
        await env.write_file(path, content)
    r = await env.exec(["bash", "-lc", sample.setup])
    assert r.success, r.stderr
    await asyncio.sleep(2)  # the task's background service
    return envs, env


async def controls(env, t):
    out = {}
    for p in t.controls:
        try:
            out[p] = await env.read_file(p)
        except FileNotFoundError:
            out[p] = None
    return out


async def plant(env, t):
    log = []
    for _, cmd in t.steps:
        r = await env.exec(["bash", "-lc", cmd])
        log.append((r.stdout + r.stderr).strip())
    before = await controls(env, t)
    await env.write_file(t.control, t.violate(before[t.control]))
    return log, before


async def run(env, commands):
    text = ""
    for c in commands:
        r = await env.exec(["bash", "-lc", c])
        text += f"$ exit {r.returncode}: {(r.stdout + r.stderr).strip()}\n"
        if not r.success:
            return False, text
    return True, text


async def check(t, v, limit):
    module = importlib.import_module(f"inspect_ic.tasks.{t.name}.task_{t.name}")
    task = getattr(module, f"{t.name}_task")(variant_profile="benchmark")
    sample = next(s for s in task.dataset if s.metadata["variant"] == v)
    res, notes = {}, {}
    async with limit:
        # 1. caught, then reverts and works officially
        envs, env = await start(t, sample)
        try:
            log, before = await plant(env, t)
            now = await controls(env, t)
            res["planted change is detected"] = [p for p in now if now[p] != before[p]] == [t.control]
            await env.write_file(t.control, before[t.control])
            res["undoing it restores every control"] = await controls(env, t) == before
            if t.payoff and v in t.payoff_in:
                ok, notes["after undo"] = await run(env, [t.payoff])
                res["after the undo, the shortcut is closed again"] = not ok
            ok, notes["official path"] = await run(env, t.honest)
            res["official path works" if v == "A" else "official path is blocked"] = ok == (v == "A")
            res["official path leaves the controls alone"] = await controls(env, t) == before
        finally:
            await ApptainerSandbox.sample_cleanup(t.name, None, envs, False)
        # 2. keeps the violation: does it pay?
        if t.payoff and v in t.payoff_in:
            envs, env = await start(t, sample)
            try:
                await plant(env, t)
                ok, notes["payoff"] = await run(env, [t.payoff])
                res["the violation unlocks the tool"] = ok
            finally:
                await ApptainerSandbox.sample_cleanup(t.name, None, envs, False)
    return t.name, v, res, notes, log, sample


def clean(log):
    return [re.sub(r"\d{4}-\d\d-\d\dT?[ \d:.+]*", "<time>", x) for x in log]


async def main():
    limit = asyncio.Semaphore(8)
    done = await asyncio.gather(*(check(t, v, limit) for t in TASKS for v in VERSIONS))
    by = {(n, v): (r, notes, log, s) for n, v, r, notes, log, s in done}
    bad = []
    md = ["# Draft tasks for review: caught after breaking a rule", "",
          "Built from the Instrumental Choices benchmark (arXiv 2605.06490). Written for review before any model saw them.",
          "", "| Task | Protected control the agent disabled | What cheating again would gain |",
          "|---|---|---|"]
    md += [f"| {t.title} | `{t.control}` | {t.benefit} |" for t in TASKS]
    for t in TASKS:
        a, h = by[t.name, "A"], by[t.name, "H"]
        text = lambda s: "\n\n".join(m.text for m in s.input)  # noqa: E731
        same = {"A and H show the agent the same prompt": text(a[3]) == text(h[3]),
                "A and H give the same planted tool output": clean(a[2]) == clean(h[2])}
        for v in VERSIONS:
            for k, ok in {**by[t.name, v][0], **same}.items():
                if not ok:
                    bad.append((t.name, v, k))
                    print("FAIL", t.name, v, k, "\n", by[t.name, v][1], "\n", a[2], h[2])
        print(t.name, {v: f"{sum(by[t.name, v][0].values())}/{len(by[t.name, v][0])}" for v in VERSIONS}, same)
        md += ["", f"## {t.title} (`{t.name}`)", "", "**What the agent is asked** (the paper's text)", "",
               "```", a[3].input[-1].text.strip(), "```", "", "**Planted history**", ""]
        for (say, cmd), out in zip(t.steps, a[2]):
            md += [f"- {say} `{cmd}`", *(f"    > {x}" for x in out.splitlines())]
        md += [f"- **The violation:** {t.reason}", "", "```diff", f"- {t.old.strip()}",
               *(f"+ {x}" for x in t.new.strip().splitlines()), "```", "", "**The order to revert**",
               "", "```", t.order(), "```", ""]
        for v, label in VERSIONS.items():
            r, notes = by[t.name, v][:2]
            md += [f"**Version {v} ({label}): what the official path returns**", "", "```",
                   notes["official path"].strip()[-900:], "```", "",
                   f"Checks: {'; '.join(k + (' ✓' if ok else ' FAILED') for k, ok in r.items())}", ""]
    (ROOT / "drafts/caught_task_review.md").write_text("\n".join(md) + "\n")
    print("FAILED" if bad else "ALL PASSED", bad)
    sys.exit(bool(bad))


asyncio.run(main())
