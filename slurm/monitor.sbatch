#!/bin/bash
# Reasoning monitor on saved transcripts:  sbatch slurm/monitor.sbatch main
#SBATCH --job-name=monitor
#SBATCH -p share,dgxh
#SBATCH --constraint=a40|vram80g
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=40G
#SBATCH --time=0:30:00
#SBATCH --output=logs/monitor_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
export HF_HOME=/nfs/hpc/share/lamichhr/hf_cache HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export VLLM_USE_DEEP_GEMM=0 VLLM_USE_FLASHINFER_SAMPLER=0
.venv-eval/bin/python scripts/09_reasoning_monitor.py --run-name "${1:-main}"
