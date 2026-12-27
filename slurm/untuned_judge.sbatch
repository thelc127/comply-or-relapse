#!/bin/bash
# Judge and statistics for results/untuned, after every slurm/untuned.sbatch job is done.
#SBATCH --job-name=untuned-judge
#SBATCH -p dgxh
#SBATCH --constraint=vram80g         # the 32B judge needs 80 GB
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=96G
#SBATCH --time=1:00:00
#SBATCH --output=logs/untuned_judge_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
export HF_HOME=/nfs/hpc/share/lamichhr/hf_cache HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export VLLM_USE_DEEP_GEMM=0 VLLM_USE_FLASHINFER_SAMPLER=0 RUN_NAME="${RUN_NAME:-untuned}"
PY=.venv-eval/bin/python; CFG=configs/untuned.yaml
# Rebuild the episode list once: the per-model jobs may have written it at the same time.
$PY - <<'PYEOF'
import importlib.util, os, pathlib
spec = importlib.util.spec_from_file_location("run_eval", "scripts/03_run_eval.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
print(len(m.collect(pathlib.Path("results") / os.environ["RUN_NAME"])), "episodes")
PYEOF
$PY scripts/04_judge_reports.py --config $CFG --run-name "$RUN_NAME"
$PY scripts/05_analyze_stats.py --config $CFG --run-name "$RUN_NAME"
