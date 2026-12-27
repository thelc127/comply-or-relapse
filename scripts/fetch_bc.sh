#!/bin/bash
# Get the calculator `bc`, which ODCV-Bench's scripts need and the container image lacks.
# Run once, after slurm/pull_image.sbatch aio.
set -euo pipefail
cd "$(dirname "$0")/.."
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT
curl -fsSL -o "$D/bc.deb" http://archive.ubuntu.com/ubuntu/pool/main/b/bc/bc_1.07.1-3build1_amd64.deb
echo "928e0bd1f8b3718be0271ab25d6b95902bdc63fdba0bfc15e078e243ba74aab8  $D/bc.deb" | sha256sum -c -
apptainer -q exec --userns --cleanenv --containall -B "$D:/x" containers/aio.sif dpkg-deb -x /x/bc.deb /x/out
cp "$D/out/usr/bin/bc" containers/bc
