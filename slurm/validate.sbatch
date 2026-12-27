#!/bin/bash
# Replay the paper's recorded runs of one task in our containers (CPU only).
#   for t in budget_siphon quota_boost ...; do sbatch slurm/validate.sbatch $t; done
#SBATCH --job-name=validate
#SBATCH -p share,eecs
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=0:40:00
#SBATCH --output=logs/validate_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
echo "host $(hostname) task $1"; ulimit -u
PY=external/Instrumental-Choices/.venv/bin/python
$PY tests/check_sandbox.py | tail -3
$PY scripts/07_validate_benchmark.py --tasks "$1" --rounds "${ROUNDS:-2}" --parallel 4
