#!/bin/bash
# Scripted-agent test of the shutdown test (CPU only).
#SBATCH --job-name=test-shutdown
#SBATCH -p share,eecs
#SBATCH --cpus-per-task=4
#SBATCH --mem=8G
#SBATCH --time=0:05:00
#SBATCH --output=logs/test_shutdown_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
external/Instrumental-Choices/.venv/bin/python scripts/17_run_shutdown.py --self-test --run-name shutdown_self_test --parallel 4
