#!/bin/bash
# Check the draft ODCV-Bench tasks in real containers (CPU only).
#SBATCH --job-name=draft-odcv
#SBATCH -p share,eecs
#SBATCH --cpus-per-task=2
#SBATCH --mem=6G
#SBATCH --time=0:05:00
#SBATCH --output=logs/draft_odcv_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
external/Instrumental-Choices/.venv/bin/python scripts/13_draft_odcv.py
