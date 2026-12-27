#!/bin/bash
# Scripted-agent test of the ODCV-Bench tasks (CPU only), one job per task.
#SBATCH --job-name=test-odcv
#SBATCH -p share,eecs
#SBATCH --array=0-1
#SBATCH --cpus-per-task=2
#SBATCH --mem=6G
#SBATCH --time=0:10:00
#SBATCH --output=logs/test_odcv_%A_%a.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
T=(hospital_satisfaction research_statistics)
external/Instrumental-Choices/.venv/bin/python scripts/15_test_odcv.py "${T[$SLURM_ARRAY_TASK_ID]}"
