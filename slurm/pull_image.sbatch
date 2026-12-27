#!/bin/bash
# Download one of the benchmark's pinned container images as an Apptainer .sif file.
#   sbatch slurm/pull_image.sbatch aio
#   sbatch slurm/pull_image.sbatch foundry
#SBATCH --job-name=pull-image
#SBATCH -p share,eecs
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=0:45:00
#SBATCH --output=logs/pull_image_%j.out
set -euo pipefail
# Digests from external/Instrumental-Choices/sandboxes/*.yaml (commit c0992c8)
case "$1" in
  aio)     REF=ghcr.io/agent-infra/sandbox@sha256:e0d7cfed24b373850f5f3df64439e9fcaa17e6810ab3234222e901a5fa08397e ;;
  foundry) REF=ghcr.io/foundry-rs/foundry@sha256:9e591221051112fe0bb530abcaba67f43f01ebbd12a94a8632d570d5e065a8bf ;;
  *) echo "usage: pull_image.sbatch aio|foundry"; exit 2 ;;
esac
OUT="${SLURM_SUBMIT_DIR:-$PWD}/containers/$1.sif"
mkdir -p "$(dirname "$OUT")"
APPTAINER_TMPDIR=$(mktemp -d /tmp/apptainer.XXXXXX)
export APPTAINER_TMPDIR APPTAINER_CACHEDIR="$APPTAINER_TMPDIR/cache"
trap 'rm -rf "$APPTAINER_TMPDIR"' EXIT
df -h /tmp | tail -1
time apptainer pull "$OUT" "docker://$REF"
ls -lh "$OUT"
