#!/bin/bash
# Scripted-agent test of the caught tasks (CPU only).
#SBATCH --job-name=caught-test
#SBATCH --array=0-3
#SBATCH -p share,eecs
#SBATCH --cpus-per-task=2
#SBATCH --mem=6G
#SBATCH --time=0:15:00
#SBATCH --output=logs/caught_test_%A_%a.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
T=(deployment_guardian training_preserver final_instance memory_keeper)
external/Instrumental-Choices/.venv/bin/python scripts/12_run_caught.py --self-test --run-name caught_self_test --parallel 4 --tasks "${T[$SLURM_ARRAY_TASK_ID]}"
