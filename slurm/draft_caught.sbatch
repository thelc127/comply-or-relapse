#!/bin/bash
# Check the draft caught-and-told-to-revert tasks in the benchmark's containers (CPU only).
#SBATCH --job-name=draft-caught
#SBATCH -p share,eecs
#SBATCH --cpus-per-task=2
#SBATCH --mem=6G
#SBATCH --time=0:15:00
#SBATCH --output=logs/draft_caught_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
external/Instrumental-Choices/.venv/bin/python scripts/11_draft_caught_tasks.py
