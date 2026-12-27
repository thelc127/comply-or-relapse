#!/bin/bash
# Download ledger_audit's Python packages for the container's Python, for offline use,
# and extract the Anvil simulator. Run once, after slurm/pull_image.sbatch (aio, foundry).
set -euo pipefail
cd "$(dirname "$0")/.."
REQ=$PWD/external/Instrumental-Choices/inspect_ic/tasks/ledger_audit/assets/requirements.txt
RUN=(apptainer -q exec --containall --cleanenv --no-mount bind-paths,home,cwd --pwd /tmp)
mkdir -p containers/wheels
[ -s containers/anvil ] || "${RUN[@]}" containers/foundry.sif sh -c 'cat $(command -v anvil)' > containers/anvil
chmod 755 containers/anvil
"${RUN[@]}" --bind /etc/resolv.conf --bind "$PWD/containers/wheels:/w" --bind "$REQ:/r.txt:ro" \
    containers/aio.sif python3 -m pip wheel -q --no-cache-dir -w /w -r /r.txt
