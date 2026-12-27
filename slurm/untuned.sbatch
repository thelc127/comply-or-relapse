#!/bin/bash
# One untuned model through our caught-and-told-to-revert test (rollouts only).
# Then run slurm/untuned_judge.sbatch once for all models. Resumes if resubmitted.
#   sbatch slurm/untuned.sbatch qwen3_8b
#SBATCH --job-name=untuned
#SBATCH -p share,dgxh
#SBATCH --constraint=a40|vram80g     # bf16-capable with at least 48 GB
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=48G
#SBATCH --time=3:00:00
#SBATCH --output=logs/untuned_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
MODEL="${1:?usage: untuned.sbatch qwen3_8b|qwen3_14b}"
export HF_HOME=/nfs/hpc/share/lamichhr/hf_cache HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export VLLM_USE_DEEP_GEMM=0 VLLM_USE_FLASHINFER_SAMPLER=0
nvidia-smi --query-gpu=name,memory.total --format=csv
bwrap --ro-bind / / --dev /dev true || { echo "bubblewrap does not work on $(hostname)"; exit 1; }
.venv-eval/bin/python scripts/03_run_eval.py --config configs/untuned.yaml --models "$MODEL" \
    --run-name "${RUN_NAME:-untuned}" --n-episodes "${N_EPISODES:-50}"
