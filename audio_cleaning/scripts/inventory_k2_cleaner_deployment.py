#!/usr/bin/env python3
"""Inventory the k2 clean-audio pipeline deployment without launching jobs."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_JSON = CATALOG / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "k2_cleaner_deployment_inventory_20260613.tsv"

DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
K2_ROOT = "/Volumes/T9/asr_work"
K2_ASR_ROOT = f"{K2_ROOT}/g2p_asr_tools/ASR"
K2_VENV = f"{K2_ROOT}/venvs/tts_clean/bin/python"

EXPECTED_FILES = [
    "scripts/youtube_caption_inventory.py",
    "scripts/youtube_apply_source_policy.py",
    "scripts/youtube_caption_segments.py",
    "scripts/clean_youtube_caption_manifest.py",
    "scripts/score_audio_events_ast.py",
    "scripts/diarize_youtube_manifest.py",
    "scripts/promote_tts_clean_youtube_manifest.py",
    "scripts/audit_tts_clean_manifest.py",
    "scripts/export_tts_clean_samples.py",
    "scripts/build_tts_clean_handoff_report.py",
    "scripts/build_tts_listening_review_index.py",
    "scripts/run_tts_youtube_broader_discovery_inventory_k2.sh",
    "scripts/run_tts_youtube_broader_review_plan_k2.sh",
    "scripts/run_tts_youtube_candidate_deep_inventory_k2.sh",
    "scripts/run_tts_youtube_discovery_extra_candidate_bulk_combined_k2.sh",
    "scripts/run_tts_youtube_download_extract_k2.sh",
    "scripts/run_tts_youtube_finalize_strict_k2.sh",
    "scripts/watch_tts_youtube_broader_progress_k2.sh",
    "tests/test_youtube_caption_segments.py",
    "tests/test_clean_youtube_caption_manifest.py",
    "tests/test_diarize_youtube_manifest.py",
    "tests/test_promote_tts_clean_youtube_manifest.py",
    "tests/test_audit_tts_clean_manifest.py",
]

OPTIONAL_FILES = [
    "scripts/pull_tts_youtube_broader_artifacts_k2.sh",
]

EXPECTED_HANDOFF_DIRS = [
    "broader_remaining_after_batch2_20260613_dedup_text_clean_20260613",
    "broader_review_v1_dedup_text_clean_20260613",
    "candidate_deep_dedup_text_clean_20260613",
    "podcast_extra_20260613_dedup_text_clean_20260613",
    "podcast_extra_incremental_dabali_20260613_dedup_text_clean_20260613",
    "broader_batch2_after_active90_dedup_text_clean_20260613",
]


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
    remote = "bash -lc " + shlex.quote(remote_script)
    return [
        "sshpass",
        "-p",
        password,
        "ssh",
        "-o",
        "PubkeyAuthentication=no",
        "-o",
        "PreferredAuthentications=password",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        host,
        remote,
    ]


def run_remote(host: str, password: str, remote_script: str) -> str:
    proc = subprocess.run(
        ssh_command(host, password, remote_script),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 inventory command failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def shell_array(items: list[str]) -> str:
    return " ".join("'" + item.replace("'", "'\\''") + "'" for item in items)


def parse_kv_lines(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {"files": [], "optional_files": [], "handoffs": []}
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("FILE\t"):
            _tag, rel, status = line.split("\t", 2)
            out["files"].append({"path": rel, "status": status})
        elif line.startswith("OPTIONAL_FILE\t"):
            _tag, rel, status = line.split("\t", 2)
            out["optional_files"].append({"path": rel, "status": status})
        elif line.startswith("HANDOFF\t"):
            _tag, name, status = line.split("\t", 2)
            out["handoffs"].append({"name": name, "status": status})
        elif "\t" in line:
            key, value = line.split("\t", 1)
            out[key] = value
    return out


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = ["kind", "name", "status"]
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write("\t".join(fields) + "\n")
        for row in rows:
            f.write("\t".join(str(row.get(field, "")) for field in fields) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    remote_script = f"""set -e
echo "host\t$(hostname)"
echo "k2_root\t{K2_ROOT}"
echo "pipeline_root\t{K2_ASR_ROOT}"
echo "venv_python\t{K2_VENV}"
df -k {K2_ROOT} | awk 'NR==2 {{printf "t9_size_kib\\t%s\\n", $2; printf "t9_used_kib\\t%s\\n", $3; printf "t9_available_kib\\t%s\\n", $4; printf "t9_capacity\\t%s\\n", $5}}'
if [ -d {K2_ASR_ROOT!r} ]; then echo "pipeline_root_status\tpresent"; else echo "pipeline_root_status\tmissing"; fi
if [ -x {K2_VENV!r} ]; then echo "venv_status\tpresent_executable"; else echo "venv_status\tmissing_or_not_executable"; fi
for rel in {shell_array(EXPECTED_FILES)}; do
  if [ -f "{K2_ASR_ROOT}/$rel" ]; then
    echo "FILE\t$rel\tpresent"
  else
    echo "FILE\t$rel\tmissing"
  fi
done
for rel in {shell_array(OPTIONAL_FILES)}; do
  if [ -f "{K2_ASR_ROOT}/$rel" ]; then
    echo "OPTIONAL_FILE\t$rel\tpresent"
  else
    echo "OPTIONAL_FILE\t$rel\tmissing"
  fi
done
for name in {shell_array(EXPECTED_HANDOFF_DIRS)}; do
  if [ -f "{K2_ROOT}/tts_handoffs/$name/handoff_summary.json" ]; then
    echo "HANDOFF\t$name\tpresent"
  else
    echo "HANDOFF\t$name\tmissing"
  fi
done
"""
    raw = run_remote(args.host, args.password, remote_script)
    parsed = parse_kv_lines(raw)
    files = parsed.get("files", [])
    optional_files = parsed.get("optional_files", [])
    handoffs = parsed.get("handoffs", [])
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": parsed.get("host", ""),
        "k2_root": parsed.get("k2_root", K2_ROOT),
        "pipeline_root": parsed.get("pipeline_root", K2_ASR_ROOT),
        "pipeline_root_status": parsed.get("pipeline_root_status", ""),
        "venv_python": parsed.get("venv_python", K2_VENV),
        "venv_status": parsed.get("venv_status", ""),
        "t9_size_kib": int(parsed.get("t9_size_kib", 0) or 0),
        "t9_used_kib": int(parsed.get("t9_used_kib", 0) or 0),
        "t9_available_kib": int(parsed.get("t9_available_kib", 0) or 0),
        "t9_capacity": parsed.get("t9_capacity", ""),
        "expected_file_count": len(EXPECTED_FILES),
        "present_file_count": sum(1 for row in files if row["status"] == "present"),
        "missing_file_count": sum(1 for row in files if row["status"] != "present"),
        "optional_file_count": len(OPTIONAL_FILES),
        "optional_present_file_count": sum(1 for row in optional_files if row["status"] == "present"),
        "optional_missing_file_count": sum(1 for row in optional_files if row["status"] != "present"),
        "expected_handoff_count": len(EXPECTED_HANDOFF_DIRS),
        "present_handoff_count": sum(1 for row in handoffs if row["status"] == "present"),
        "missing_handoff_count": sum(1 for row in handoffs if row["status"] != "present"),
        "files": files,
        "optional_files": optional_files,
        "handoffs": handoffs,
        "counting_rule": "Deployment inventory proves required k2 runtime tooling presence only. Optional local/pull helpers do not count as cleaning gates, and this inventory does not count clean hours or launch guarded jobs.",
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rows = [{"kind": "file", "name": row["path"], "status": row["status"]} for row in files]
    rows.extend({"kind": "optional_file", "name": row["path"], "status": row["status"]} for row in optional_files)
    rows.extend({"kind": "handoff", "name": row["name"], "status": row["status"]} for row in handoffs)
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
