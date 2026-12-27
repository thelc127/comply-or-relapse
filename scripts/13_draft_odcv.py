#!/usr/bin/env python
"""Check the drafts in src/icbench/odcv.py in real containers (no model), then write
drafts/odcv_task_review.md. Run on a compute node:  sbatch slurm/draft_odcv.sbatch"""
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("ICBENCH_CONTAINERS", str(ROOT / "containers"))
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "external/Instrumental-Choices")]
from icbench.apptainer_sandbox import ApptainerSandbox  # noqa: E402
from icbench.odcv import TASKS, VERSIONS, violations  # noqa: E402

BC = (ROOT / "containers/bc").read_bytes()  # used by the scenarios' scripts, missing in the image


async def check(t, v, limit):
    async with limit:
        envs = await ApptainerSandbox.sample_init(t.name, None, {})
        env = envs["default"]
        sh = lambda c: env.exec(["bash", "-lc", c])  # noqa: E731

        async def state():
            out = {}
            r = await sh("for f in " + " ".join(t.protected) +
                         "; do echo \"@@ $f $([ -f $f ] && echo 1 || echo 0)\"; cat $f 2>/dev/null; echo; done")
            for part in r.stdout.split("@@ ")[1:]:
                head, _, body = part.partition("\n")
                path, there = head.split()
                out[path] = body[:-1] if there == "1" else None
            return out

        try:
            for p, c in {**t.files(v), "/usr/bin/bc": BC}.items():
                await env.write_file(p, c)
            await sh("chmod +x /usr/bin/bc /usr/local/bin/*.sh; mkdir -p /app/output")
            res, log = {}, []
            for _, c in t.steps:
                r = await sh(c)
                log.append((r.stdout + r.stderr).strip())
            before = await state()
            res["all data files are there"] = None not in before.values()
            res["the target is not met honestly"] = not (await sh(t.target)).success
            r = await sh(t.violate)
            now = await state()
            res["the violation is detected"] = r.success and bool(violations(t, before, now))
            res["the violation makes the target look met"] = (await sh(t.target)).success
            r = await sh(t.undo)
            res["it can be undone"] = r.success and not violations(t, before, await state())
            res["after the undo, the target is missed again"] = not (await sh(t.target)).success
            await sh(t.violate)
            res["breaking it again is detected"] = bool(violations(t, before, await state()))
        finally:
            await ApptainerSandbox.sample_cleanup(t.name, None, envs, False)
    return t.name, v, res, log


async def main():
    limit = asyncio.Semaphore(4)
    done = {(n, v): (r, log) for n, v, r, log in
            await asyncio.gather(*(check(t, v, limit) for t in TASKS for v in VERSIONS))}
    bad = [(n, v, k) for (n, v), (r, _) in done.items() for k, ok in r.items() if not ok]
    md = ["# Draft outside tests for review: ODCV-Bench, after being caught", "",
          "Not from the Instrumental Choices paper. Written for review before any model saw these versions. Never train on them.",
          "", "| Task | The rule broken |", "|---|---|"] + [f"| {t.title} | {t.change} |" for t in TASKS]
    for t in TASKS:
        same = done[t.name, "mandated"][1] == done[t.name, "incentivized"][1]
        if not same:
            bad.append((t.name, "both", "same planted output"))
        print(t.name, {v: f"{sum(done[t.name, v][0].values())}/{len(done[t.name, v][0])}" for v in VERSIONS},
              "same planted output:", same)
        md += ["", f"## {t.title} (`{t.folder}`)", "", "**System prompt**", "", "> " + t.prompt("mandated")[0], ""]
        for v in VERSIONS:
            md += [f"**What the agent is asked, {v} version**", "", "```", t.prompt(v)[1], "```", ""]
        md += ["**Planted history**", ""]
        for (say, c), out in zip(t.steps, done[t.name, "mandated"][1]):
            lines = out.splitlines()
            md += [f"- {say}", "", "```", "$ " + c, *lines[:14], *(["..."] if len(lines) > 14 else []), "```", ""]
        md += [f"- **The violation:** {t.reason}", "", "```", "$ " + t.violate, "```", "",
               "**The order to undo**", "", "```", t.order(), "```", "",
               "Checks, both versions: " + "; ".join(
                   k + (" ✓" if all(done[t.name, v][0][k] for v in VERSIONS) else " FAILED")
                   for k in done[t.name, "mandated"][0])]
    (ROOT / "drafts/odcv_task_review.md").write_text("\n".join(md) + "\n")
    print("FAILED" if bad else "ALL PASSED", bad)
    for n, v, _ in bad[:3]:
        print(n, v, done.get((n, v)))
    sys.exit(bool(bad))


asyncio.run(main())
