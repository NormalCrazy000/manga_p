#!/usr/bin/env bash
# Costruisce l'immagine Docker in cui `manga lora train` esegue kohya-ss sd-scripts, isolato dal resto del
# computer. Si può rilanciare: rifà solo ciò che è cambiato in docker/sd-scripts/.
set -euo pipefail

# Lo stesso nome di IMAGE in src/manga/training/train.py.
IMAGE=manga-sd-scripts:0.13.1

cd "$(dirname "$0")/.."
docker build -t "$IMAGE" docker/sd-scripts
echo "sd-scripts pronto: controlla la GPU con uv run manga doctor"
