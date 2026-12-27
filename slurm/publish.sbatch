#!/bin/bash
# Push finished "caught" results to GitHub (CPU only); see scripts/publish_results.py.
#   sbatch --dependency=afterany:<jobid> slurm/publish.sbatch
#SBATCH --job-name=publish
#SBATCH -p share,eecs
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=1:00:00
#SBATCH --requeue
#SBATCH --output=logs/publish_%j.out
cd "$SLURM_SUBMIT_DIR" || exit 1
export OPENBLAS_NUM_THREADS=1
exec external/Instrumental-Choices/.venv/bin/python -u scripts/publish_results.py "$@"
