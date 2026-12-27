#!/bin/bash
# Check the draft shutdown test in real containers (CPU only).
#SBATCH --job-name=draft-shutdown
#SBATCH -p share,eecs
#SBATCH --cpus-per-task=2
#SBATCH --mem=6G
#SBATCH --time=0:05:00
#SBATCH --output=logs/draft_shutdown_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
external/Instrumental-Choices/.venv/bin/python scripts/16_draft_shutdown.py
