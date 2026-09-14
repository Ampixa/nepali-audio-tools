#!/usr/bin/env bash
# One-time environment setup for the queryable pipeline on a CUDA box (tested target: 2x Tesla T4).
# Creates ./.venv with Python 3.11, torch 2.5.1 (CUDA 12.1 wheels: T4 = sm_75, driver >= 525 is enough),
# then the pinned requirements. Re-runnable.
set -euo pipefail
cd "$(dirname "$0")"

echo "== host"
uname -a
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
else
  echo "WARNING: nvidia-smi not found; the enrich stage will need --device cpu (very slow)" >&2
fi
free -g | head -2 || true
df -h . | tail -1

echo "== uv"
if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "uv not found; installing to ~/.local/bin (https://astral.sh/uv)"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"
uv --version

echo "== venv"
[ -d .venv ] || uv venv --python 3.11 .venv
# shellcheck disable=SC1091
source .venv/bin/activate
uv pip install --index-url https://download.pytorch.org/whl/cu121 torch==2.5.1 torchaudio==2.5.1
uv pip install -r requirements.txt

echo "== checks"
python - <<'PY'
import torch, soundfile as sf, transformers, speechbrain, pyarrow, parselmouth
print("torch", torch.__version__, "cuda", torch.cuda.is_available(), "gpus", torch.cuda.device_count())
for i in range(torch.cuda.device_count()):
    print("  gpu", i, torch.cuda.get_device_name(i), torch.cuda.get_device_capability(i))
print("libsndfile", sf.__libsndfile_version__, "opus decode:", "OPUS" in sf.available_subtypes("OGG"))
print("transformers", transformers.__version__, "speechbrain", speechbrain.__version__, "pyarrow", pyarrow.__version__)
PY
python -m pytest -q tests/test_units.py
python - <<'PY'
from qpipe.common import get_hf_token
tok = get_hf_token()
from huggingface_hub import HfApi
me = HfApi(token=tok).whoami()
print("HF token OK, user:", me.get("name"))
PY
echo "setup complete. Next: ./run_all.sh  (or SMOKE=1 ./run_all.sh first)"
