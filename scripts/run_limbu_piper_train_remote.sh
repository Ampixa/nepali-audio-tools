#!/usr/bin/env bash
set -euo pipefail

DATASET_DIR="${DATASET_DIR:-/home/ubuntu/limbu_piper/training/lifwbt_single/dataset}"
TRAIN_ROOT="${TRAIN_ROOT:-/home/ubuntu/limbu_piper/training/lifwbt_single}"
PIPER_SRC="${PIPER_SRC:-/home/ubuntu/piper-plus-work/piper-plus/src/python}"
BASE_CKPT="${BASE_CKPT:-/home/ubuntu/checkpoints/piper-plus-base/model.ckpt}"
TRANSPLANT="${TRANSPLANT:-/home/ubuntu/g2p/scripts/transplant_piper_plus_base.py}"
MAX_EPOCHS="${MAX_EPOCHS:-250}"
BATCH_SIZE="${BATCH_SIZE:-12}"
AUTO_STOP="${AUTO_STOP:-1}"

finish() {
  status=$?
  echo "limbu training wrapper exiting with status ${status} at $(date -Is)"
  if [[ "${AUTO_STOP}" == "1" ]]; then
    echo "AUTO_STOP=1; requesting instance shutdown"
    sudo shutdown -h now || true
  fi
  exit "${status}"
}
trap finish EXIT

source /opt/pytorch/bin/activate
export WANDB_MODE="${WANDB_MODE:-disabled}"
export PIPER_UNFREEZE_DP="${PIPER_UNFREEZE_DP:-1}"

DATASET_DIR="$DATASET_DIR" python - <<'PY'
import json
import os
from pathlib import Path

path = Path(os.environ["DATASET_DIR"]) / "config.json"
config = json.loads(path.read_text(encoding="utf-8"))
speaker_map = config.setdefault("speaker_id_map", {})
if len(speaker_map) < 2:
    speaker_map.setdefault("_unused_limbu_dummy", 1)
config["num_speakers"] = max(2, int(config.get("num_speakers", 0)))
path.write_text(json.dumps(config, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(f"patched {path}: num_speakers={config['num_speakers']} speaker_id_map={speaker_map}")
PY

mkdir -p "${TRAIN_ROOT}/checkpoints"
WARMSTART_CKPT="${TRAIN_ROOT}/checkpoints/lifwbt_limbu_2spk_warmstart.ckpt"
TEMPLATE_DIR="${TRAIN_ROOT}/template_2spk"

if [[ ! -f "${WARMSTART_CKPT}" ]]; then
  rm -rf "${TEMPLATE_DIR}"
  cd "${PIPER_SRC}"
  echo "creating target template checkpoint at ${TEMPLATE_DIR}"
  python -m piper_train \
    --dataset-dir "${DATASET_DIR}" \
    --default_root_dir "${TEMPLATE_DIR}" \
    --accelerator gpu \
    --devices 1 \
    --precision 16-mixed \
    --batch-size 4 \
    --num-workers 2 \
    --max_epochs 1 \
    --limit-train-batches 1 \
    --validation-split 0.02 \
    --limit-val-batches 1 \
    --val-every-n-epochs 1 \
    --checkpoint-epochs 1 \
    --save-top-k -1 \
    --no-wavlm \
    --audio-log-epochs 0

  TEMPLATE_CKPT="$(find "${TEMPLATE_DIR}" -type f -name '*.ckpt' | sort | tail -n 1)"
  if [[ -z "${TEMPLATE_CKPT}" ]]; then
    echo "no template checkpoint found under ${TEMPLATE_DIR}" >&2
    exit 1
  fi

  echo "transplanting Piper+ base into ${WARMSTART_CKPT}"
  python "${TRANSPLANT}" \
    --base-ckpt "${BASE_CKPT}" \
    --target-template-ckpt "${TEMPLATE_CKPT}" \
    --out "${WARMSTART_CKPT}"
else
  echo "using existing warmstart ${WARMSTART_CKPT}"
fi

base_run="${TRAIN_ROOT}/run_warmstart"
run_id=1
while true; do
  RUN_DIR="${base_run}_$(printf '%03d' "${run_id}")"
  if [[ ! -e "${RUN_DIR}" ]]; then
    break
  fi
  run_id=$((run_id + 1))
done

cd "${PIPER_SRC}"
echo "starting Limbu Piper training in ${RUN_DIR}"
python -m piper_train \
  --dataset-dir "${DATASET_DIR}" \
  --default_root_dir "${RUN_DIR}" \
  --resume_from_checkpoint "${WARMSTART_CKPT}" \
  --accelerator gpu \
  --devices 1 \
  --precision 16-mixed \
  --batch-size "${BATCH_SIZE}" \
  --num-workers 2 \
  --max_epochs "${MAX_EPOCHS}" \
  --validation-split 0.02 \
  --limit-val-batches 20 \
  --val-every-n-epochs 5 \
  --checkpoint-epochs 10 \
  --save-top-k -1 \
  --no-wavlm \
  --audio-log-epochs 0
