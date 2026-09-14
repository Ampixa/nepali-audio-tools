#!/usr/bin/env bash
# Whole pipeline: download -> audit -> enrich (one worker per GPU) -> speakers -> build -> fold.
# Every stage is resumable; re-running skips finished shards.
#
#   WORK=/data/qpipe_work DATASETS=plus2000,run3 PUBLISH=0 ./run_all.sh
#   SMOKE=1 ./run_all.sh                 # one shard per dataset, 64 rows, no upload: proves the box works
#   PUBLISH=1 ./run_all.sh               # upload canonical shards + metadata to the HF repos in qpipe/common.py
#
# Env: WORK (default ./work), DATASETS (default plus2000,run3), PUBLISH (0/1), SMOKE (0/1),
#      NUM_GPUS (default: detected), BATCH (enrich batch size, default 32), HF_TOKEN,
#      DL_WORKERS (parallel download streams, default 4; lower on a flaky link), HF_TRANSFER (0/1).
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
# shellcheck disable=SC1091
source .venv/bin/activate
# hf_transfer is faster but gives up on the first network hiccup; opt in with HF_TRANSFER=1 on a solid link.
export HF_HUB_ENABLE_HF_TRANSFER="${HF_TRANSFER:-0}"
DL_WORKERS="${DL_WORKERS:-4}"
export TOKENIZERS_PARALLELISM=false

WORK="${WORK:-$PWD/work}"
DATASETS="${DATASETS:-plus2000,run3}"
PUBLISH="${PUBLISH:-0}"
SMOKE="${SMOKE:-0}"
BATCH="${BATCH:-32}"
NUM_GPUS="${NUM_GPUS:-$(python -c 'import torch;print(torch.cuda.device_count())')}"
mkdir -p "$WORK/logs"
QP="python -m qpipe.cli --work $WORK --datasets $DATASETS"

echo "== work=$WORK datasets=$DATASETS gpus=$NUM_GPUS publish=$PUBLISH smoke=$SMOKE"
df -h "$WORK" | tail -1

if [ "$SMOKE" = "1" ]; then
  $QP download --max-workers "$DL_WORKERS" --shard-glob 'data/shard-00000.parquet'
  # run3 shards 00007+ are Opus; pull one to exercise the Opus decode path too
  case ",$DATASETS," in *,run3,*) $QP --datasets run3 download --max-workers "$DL_WORKERS" --shard-glob 'data/shard-00020.parquet' ;; esac
else
  $QP download --max-workers "$DL_WORKERS"
fi

$QP audit

extra=""
if [ "$SMOKE" = "1" ]; then extra="--limit-rows 64 --max-shards 3"; fi
if [ "$NUM_GPUS" -lt 1 ]; then
  echo "no GPU detected: running enrich on CPU (expect days for the full corpus)" >&2
  # shellcheck disable=SC2086
  $QP enrich --device cpu --batch-size 8 $extra
else
  pids=()
  for ((i=0; i<NUM_GPUS; i++)); do
    # shellcheck disable=SC2086
    CUDA_VISIBLE_DEVICES=$i nohup $QP enrich --device cuda --worker-index "$i" --num-workers "$NUM_GPUS" \
      --batch-size "$BATCH" $extra > "$WORK/logs/enrich_worker$i.out" 2>&1 &
    pids+=($!)
    echo "enrich worker $i pid ${pids[-1]} -> $WORK/logs/enrich_worker$i.out"
  done
  fail=0
  for i in "${!pids[@]}"; do
    if ! wait "${pids[$i]}"; then echo "enrich worker $i FAILED (see $WORK/logs/enrich_worker$i.out)" >&2; fail=1; fi
  done
  [ "$fail" = "0" ] || exit 1
fi

$QP speakers

if [ "$PUBLISH" = "1" ]; then
  $QP build --upload
else
  $QP build
fi

$QP fold
echo "== done. summaries:"
echo "  $WORK/audit/audit.json"
echo "  $WORK/speakers/summary.json"
echo "  $WORK/out/build_summary.json"
echo "  $WORK/fold/summary.json"
