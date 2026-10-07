#!/usr/bin/env bash
# Create the venv and install dependencies. Idempotent.
#
#   ./setup.sh              # harvest side only (discovery + download). No CUDA.
#   GPU=1 ./setup.sh        # also install torch + the postprocessing stack.
#
# Python is handled by uv, matching audio_cleaning/queryable_t4_pipeline/setup.sh.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
GPU="${GPU:-0}"
# T4 is sm_75 and L40S is sm_89; cu121 wheels cover both.
TORCH_INDEX="${TORCH_INDEX:-https://download.pytorch.org/whl/cu121}"

if ! command -v uv >/dev/null 2>&1; then
  echo "== installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

echo "== creating .venv (python $PYTHON_VERSION)"
uv venv --python "$PYTHON_VERSION" .venv
# shellcheck disable=SC1091
source .venv/bin/activate

echo "== installing core requirements"
uv pip install -r requirements.txt

if [ "$GPU" = "1" ]; then
  echo "== installing torch from $TORCH_INDEX"
  uv pip install --index-url "$TORCH_INDEX" torch==2.5.1 torchaudio==2.5.1
  echo "== installing GPU requirements"
  uv pip install -r requirements-gpu.txt
  python - <<'PY'
import torch
print(f"torch {torch.__version__} cuda={torch.cuda.is_available()} "
      f"devices={torch.cuda.device_count()}")
PY
fi

echo "== running unit tests"
python -m pytest tests/ -q

echo
echo "== ffmpeg check"
if command -v ffmpeg >/dev/null 2>&1; then
  ffmpeg -version | head -1
else
  echo "WARNING: ffmpeg not found. Required for the standardize stage."
  echo "  Debian/Ubuntu: sudo apt-get install -y ffmpeg"
  echo "  macOS:         brew install ffmpeg"
fi

echo
echo "Done. Next:"
echo "  source .venv/bin/activate"
echo "  python -m harvest.cli --work \$WORK diagnose      # Phase 0: measure this box"
