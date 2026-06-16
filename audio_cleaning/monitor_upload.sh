#!/usr/bin/env bash
# Snapshot k2 upload status for voidash/nepali-tts-ready
set -euo pipefail
HOST="k2@100.97.238.103"
PW="codingjokers"
LOG="/Volumes/T9/asr_work/tts_ready_upload_2w_hft.log"
SSH="sshpass -p ${PW} ssh -o PubkeyAuthentication=no -o PreferredAuthentications=password -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null ${HOST}"

echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
# active screen
${SSH} 'screen -ls 2>/dev/null | grep tts_ready_upload || echo "no screen"'
# last 15 log lines
${SSH} "tail -n 15 ${LOG} 2>/dev/null || echo 'log not found'"
# count remote shards and remaining size via HF API
${SSH} 'export HF_HUB_ENABLE_HF_TRANSFER=0; /Volumes/T9/asr_work/venvs/tts_clean/bin/python - <<'PY'
import requests
from pathlib import Path
REPO = "voidash/nepali-tts-ready"
url = f"https://huggingface.co/api/datasets/{REPO}/tree/main/audio_shards"
try:
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    files = {item["path"] for item in r.json()}
    shards = sorted([p for p in files if p.startswith("audio_shards/shard_") and p.endswith(".tar")])
    missing = []
    root = Path("/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615/audio_shards")
    total_missing = 0
    for p in sorted(root.glob("shard_*.tar")):
        rel = f"audio_shards/{p.name}"
        if rel not in shards:
            missing.append(p.name)
            total_missing += p.stat().st_size
    print(f"repo shards: {len(shards)} / 126")
    print(f"missing: {len(missing)}")
    print(f"remaining GB: {total_missing/1e9:.2f}")
except Exception as e:
    print("HF API error:", e)
PY'
