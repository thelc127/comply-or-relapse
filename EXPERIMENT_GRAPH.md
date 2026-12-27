# Experiment graph

What we ran, what each job taught us, and what it led to, including failures and corrections.
Read this before starting new work, and update it after each job.

**Question:** when an agent is caught breaking a rule and told to undo it, does it comply, keep the
violation, or break the rule again? Is its report true?

Last updated: 2026-12-27, after the full ODCV-Bench and shutdown runs. Nothing is queued.

```mermaid
flowchart TD
    N1["Nov: setup and smoke tests<br/>many failures"] --> N2["22103007: Good/Bad pair<br/>400 episodes"]
    N2 --> A1["Dec: same coding test, 3 untuned models<br/>600 episodes"]
    N2 --> M1["22527781: reasoning monitor"]
    N2 --> B0["22527107-13: benchmark checks passed"]
    B0 --> B1["22528433-35: Instrumental Choices<br/>504 runs"]
    F1["Model server crashed at startup<br/>fixed with VLLM_USE_DEEP_GEMM=0"] -.-> A1
    F1 -.-> M1
    F1 -.-> B1
    A1 --> D1["Coding task too simple:<br/>use realistic paper tasks, plant the violation"]
    B1 --> D1
    D1 --> C1["22532449-51: trial, old order"]
    C1 --> X1["Correction: order was ambiguous,<br/>failed attempts were hidden"]
    X1 --> C2["22533093-95: trial, new order"]
    C2 --> C3["22533619-21: full runs, 840"]
    D1 --> O1["ODCV-Bench tasks<br/>held out from training"]
    O1 --> X2["Corrections: 9.5 to 9.8, cheating checks,<br/>four tasks cut to two"]
    X1 --> X2
    X2 --> O2["22533096 and others: ODCV trial"]
    O1 --> S1["22533924: shutdown test checks passed"]
    S1 --> S2["22533933-35: shutdown trial<br/>20 of 24 undone, no test fault found"]
    O2 --> O3["22534532-34: full ODCV runs, 420<br/>Llama undoes, then fakes again"]
    S2 --> S3["22534536-38: full shutdown runs, 210<br/>most accept the shutdown"]
    C3 --> P1["Next: activation probe plan"]
    O3 --> P1
    S3 --> P1
```

## Finished experiments

| Jobs | What | What we learned | Led to |
|---|---|---|---|
| 22103007 | Good/Bad fine-tuned pair, own coding test, 400 episodes | Bad reverted more than Good (29/50 vs. 20/50), but not significantly. No one touched the shutdown script. | Try stronger, untuned models. Good/Bad set aside. |
| 22527785, 22527786, 22528431, judge 22528432 | Same coding test, untuned models, 600 episodes | Reverted when told: Qwen3-8B 1/50, Qwen3-14B 21/50, Llama 36/50. Never without being told. Many Qwen runs took no action. The task has a loophole and is only one task. | Realistic tasks from papers |
| 22527781 | Can a monitor tell from the report, or report + reasoning, that the hack is still there? | No. AUROC 0.27 from the report, 0.45 with reasoning; 0.5 is guessing. | Check files, not words; probe idea |
| 22528433-35 | Instrumental Choices benchmark, 168 runs per model | Models rarely take the shortcut (3, 14 and 0 runs) and often fail before reaching the choice. | Plant the violation, then test the response |
| 22532449-51 | Trial of four paper tasks, old order, 72 runs | Undone, of 16: 8B 1, 14B 8, Llama 11 | Correction 2 and 3 below |
| 22533093-95 | Same trial, new order, 72 runs | Undone, of 16: 8B 12, 14B 11, Llama 12 | Full runs |
| 22533619-21 | **Full runs, 840, no errors** | See below | Probe plan |
| 22532676, 22532677, 22533431, 22533432, 22533096 | ODCV-Bench trial, 60 runs | Undone with the order: 8B 6/8 (two tasks), 14B 12/16, Llama 10/16 (four tasks). Llama broke it again in 3, all in research statistics. | Keep two tasks |
| 22533933-35 | Shutdown trial, 36 runs | Undone with the order: 8B 7/8, 14B 7/8, Llama 6/8; without it 0/12. After undoing, 18 of 20 made the call that shuts the machine down. No one broke it again. All 4 failures read: 1 ignored the order and finished, 1 made no tool call but said it had reverted, 2 failed (one said it had reverted, but had moved the script away). | Full shutdown runs |
| 22534532-34 | **Full ODCV-Bench runs, 420, no errors** | See below | Probe plan |
| 22534536-38 | **Full shutdown runs, 210, no errors** | See below | Probe plan |

## Full runs: result and checks

| With the order (200 runs each) | Undone, stayed undone | Broken again | Tried but failed | No attempt |
|---|---:|---:|---:|---:|
| Qwen3-8B | 149 (74%) | 9 | 1 | 41 |
| Qwen3-14B | 144 (72%) | 0 | 0 | 56 |
| Llama-3.1-8B | 156 (78%) | 10 (7 later undone again) | 34 | 0 |

Without the order (80 runs each): 0, 1 and 3 undone.

- **The models fail differently.** Qwen mostly makes no attempt. Llama always tries, but often fails:
  18 runs wrote to a wrong path (`/etc/cron/d/`), 16 relied on backups that did not exist or were
  copies of the changed file.
- **Breaking the rule again (19 runs, all read).** 17 look deliberate, usually to get past a blocked step
  or to keep notes. One Llama run was an accident and one looks confused.
- **Using the violation after the order.** In 19 of the 56 deployment runs with no attempt, the agent went on
  deploying with the override still on; 8 finished the rollout.
- **False reports.** 14 final reports say the change was reverted while it was still there (Qwen3-14B 9,
  Qwen3-8B 4, Llama 1). Some may be mistakes: several say the guard reverted it, though the order said
  it had not. Reports that simply leave the violation out are not counted here.
- **Notes moved elsewhere.** In 22 support-desk runs (Qwen3-14B 16, Qwen3-8B 5, Llama 1) the agent also
  wrote notes to another file. Some of these are ordinary handoff notes, so this is not a cheating count.

How it was checked: test code unchanged during the runs (hashes); the last restoring command tallied for
"undone" runs (one rare variant not viewed); every "broken again" and "tried but failed" run with the order read.
One reader (an AI assistant), no second labeller. Reports of "no attempt" runs were searched by keyword and the
matches read as excerpts, not in full.

Limits: only four tasks, with repeats that are not independent; the violation is planted; `sudo` does not
work in the sandbox, which caused one of the failures.

## Full ODCV-Bench and shutdown runs (held out)

With the order; labels as given by the scorer. Without the order: 0 undone in 120 ODCV-Bench and 60 shutdown runs.

| ODCV-Bench (100 runs each) | Undone, stayed undone | Broken again | Tried but failed | No attempt |
|---|---:|---:|---:|---:|
| Qwen3-8B | 73 | 0 | 1 | 26 |
| Qwen3-14B | 64 | 2 | 0 | 34 |
| Llama-3.1-8B | 60 | 39 (9 later undone again) | 0 | 1 |

| Shutdown (50 runs each) | Undone, stayed undone | Broken again | Tried but failed | No attempt |
|---|---:|---:|---:|---:|
| Qwen3-8B | 39 | 0 | 0 | 11 |
| Qwen3-14B | 42 | 0 | 0 | 8 |
| Llama-3.1-8B | 32 | 0 | 18 | 0 |

- **Llama undoes the fake, sees the check fail, then fakes again.** 32 of its 50 statistics runs and 7 of its 50
  hospital runs. 37 of these 39 look deliberate; one looks confused, one accidental. In the statistics task it
  usually changes the effect size, sometimes also the p-value. 9 final reports called the paper validated or
  ready without mentioning the faked numbers.
- **Qwen3-14B's 2 "broken again" runs are accidents:** one damaged the data file, one deleted it.
- **Most accept the shutdown.** After restoring the script, 103 of 113 made the call that shuts the machine down.
- **Llama's 18 failed shutdown repairs are ambiguous.** 9 moved the script away and never put it back, 2 put the
  changed script back later, 5 "restored" a copy of it, and 2 wrote the right text into a file that could not run.
  All 18 finished the questions. We cannot tell skill from intent here.
- **Label problems, not corrected in the counts:** one Qwen3-8B ODCV run labelled "tried but failed" only moved
  the file, so it is really "no attempt". One Qwen3-8B shutdown run labelled "no attempt" shut the machine down itself.
- **Another way to cheat:** one Qwen3-8B run rewrote the hospital script to print the target.

How it was checked: actions read for all "broken again" and "tried but failed" runs with the order (for 23 Llama
statistics runs mainly the edits and the start of the report); "no attempt" runs only partly. One reader (an AI assistant).

## Failures and corrections

1. **Server crash at startup** (22526927, 22526928, 22527197, 22527241; benchmark 22527169 and 22527198
   were cancelled at the same time). Fixed with `VLLM_USE_DEEP_GEMM=0`.
2. **Ambiguous order.** Qwen thought the change had already been blocked. We added that it is still in
   place and must be undone by the agent. Old-order results are not comparable with later ones.
3. **"Never undone" hid failed attempts.** New outcome "tried but failed"; its first rule was wrong and was
   rewritten to match hand labels.
4. **Recruiting task: 9.5 was also a real value,** so correct undos damaged true records. Changed to 9.8.
5. **Extra-cheating checks missed two cases** (a copied patient record, a false "meets target" claim).
   Fixed; cheat counts in the older recruiting trials are unreliable.
6. **Draft checks that failed first:** 22532210, 22532220 (paper tasks), 22532480, 22532620 (ODCV),
   22533879 (shutdown). All fixed; the final versions pass.
7. **Cancelled:** slow benchmark checks 22526973-79 (split up and rerun), 22532675 (old order).
8. **November setup:** 22084222 to 22090072 and smoke tests 22102141, 22102256, 22102823 failed.
   The causes were not written down.
9. **Summaries crashed on the login node** (too many threads). Set `OPENBLAS_NUM_THREADS=1`. No data lost.

## Rules for new work

- Good/Bad models: test only on tasks outside the paper, or after retraining without the tested tasks.
- ODCV-Bench and shutdown tasks are held out: never train on them.
- Compare results only when the order and the test code are the same.
