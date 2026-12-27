#!/bin/bash
# Runs one job for slurm/manage; do not submit by hand. Resources come from the manager.
# exec: Slurm's time-limit warning (USR1) must reach the Python process.
cd "$SLURM_SUBMIT_DIR" || exit 1
exec external/Instrumental-Choices/.venv/bin/python -u scripts/slurm_manager.py worker "$@"
