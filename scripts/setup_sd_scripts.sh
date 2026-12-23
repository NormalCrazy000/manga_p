#!/usr/bin/env bash
# Installa kohya-ss sd-scripts in tools/sd-scripts, con un ambiente uv suo: le sue dipendenze sono
# bloccate a versioni diverse da quelle del pacchetto manga. Si può rilanciare: aggiorna ciò che manca.
set -euo pipefail

# Versione bloccata, v0.13.1: il commit non cambia, un tag potrebbe.
COMMIT=88ff6b5391e89822d0463df8769591273d0d28b1

cd "$(dirname "$0")/.."
DIR=tools/sd-scripts

if [ ! -d "$DIR/.git" ]; then
  git init -q "$DIR"
  git -C "$DIR" remote add origin https://github.com/kohya-ss/sd-scripts
fi
git -C "$DIR" fetch -q --depth 1 origin "$COMMIT"
git -C "$DIR" checkout -q "$COMMIT"

cd "$DIR"
[ -d .venv ] || uv venv --python 3.11
# La versione di PyTorch con cui sd-scripts viene provato, build CUDA.
uv pip install --python .venv/bin/python torch==2.8.0 torchvision==0.23.0 \
  --index-url https://download.pytorch.org/whl/cu128
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -c "import torch; print('sd-scripts pronto, CUDA:', torch.cuda.is_available())"
