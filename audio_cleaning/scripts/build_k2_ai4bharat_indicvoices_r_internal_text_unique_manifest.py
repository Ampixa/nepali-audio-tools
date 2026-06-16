#!/usr/bin/env python3
"""Build a conservative IndicVoices-R candidate manifest with exact repeated texts removed."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_FILTERED_AUDIT = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.tsv"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/final_candidate_internal_text_unique_20260614"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"

SPACE_RE = re.compile(r"\s+")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def norm_text(value: Any) -> str:
    return SPACE_RE.sub(" ", str(value or "").strip())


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
        raise RuntimeError(f"k2 IndicVoices internal text unique build failed: {proc.stderr.strip()}")
    return proc.stdout


def remote_python(source_manifest: str, remote_root: str) -> str:
    code = f"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

source_manifest = Path({source_manifest!r})
remote_root = Path({remote_root!r})
remote_root.mkdir(parents=True, exist_ok=True)
out_manifest = remote_root / "manifest_internal_text_unique.jsonl"
drop_plan = remote_root / "internal_repeated_text_drop_plan.jsonl"

space_re = re.compile(r"\\s+")

def norm_text(value):
    return space_re.sub(" ", str(value or "").strip())

def duration(row):
    for key in ("duration", "header_duration", "duration_sec", "audio_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row[key])
        except (TypeError, ValueError):
            pass
    return 0.0

def snr(row):
    try:
        return float(row.get("snr"))
    except (TypeError, ValueError):
        return -9999.0

def keep_key(row):
    return (snr(row), duration(row), str(row.get("id") or ""))

rows = []
with source_manifest.open("r", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            rows.append(json.loads(line))

groups = defaultdict(list)
for row in rows:
    text = norm_text(row.get("normalized") or row.get("text"))
    groups[text].append(row)

keep_ids = set()
drop_rows = []
duplicate_group_summaries = []
for text, group in groups.items():
    if not text:
        for row in group:
            keep_ids.add(str(row.get("id") or ""))
        continue
    if len(group) == 1:
        keep_ids.add(str(group[0].get("id") or ""))
        continue
    keep = max(group, key=keep_key)
    keep_id = str(keep.get("id") or "")
    keep_ids.add(keep_id)
    dropped = [row for row in group if str(row.get("id") or "") != keep_id]
    duplicate_group_summaries.append({{
        "text": text,
        "rows": len(group),
        "dropped_rows": len(dropped),
        "kept_id": keep_id,
        "kept_snr": snr(keep),
        "kept_duration": duration(keep),
        "dropped_hours": round(sum(duration(row) for row in dropped) / 3600.0, 6),
    }})
    for row in dropped:
        drop_rows.append({{
            "id": str(row.get("id") or ""),
            "text": text,
            "split": str(row.get("split") or ""),
            "speaker_id": str(row.get("speaker_id") or ""),
            "scenario": str(row.get("scenario") or ""),
            "gender": str(row.get("gender") or ""),
            "duration": duration(row),
            "snr": snr(row),
            "kept_id": keep_id,
            "reason": "exact_internal_repeated_text_surplus",
        }})

split_counts = Counter()
scenario_counts = Counter()
gender_counts = Counter()
missing_audio = []
kept_seconds = 0.0
dropped_seconds = 0.0
source_seconds = 0.0
with out_manifest.open("w", encoding="utf-8") as out:
    for row in rows:
        seconds = duration(row)
        source_seconds += seconds
        row_id = str(row.get("id") or "")
        if row_id not in keep_ids:
            dropped_seconds += seconds
            continue
        kept_seconds += seconds
        split_counts[str(row.get("split") or "")] += 1
        scenario_counts[str(row.get("scenario") or "")] += 1
        gender_counts[str(row.get("gender") or "")] += 1
        audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
        if not audio_path or not Path(str(audio_path)).exists():
            if len(missing_audio) < 20:
                missing_audio.append({{"id": row_id, "audio_path": str(audio_path or "")}})
        out.write(json.dumps(row, ensure_ascii=False) + "\\n")

with drop_plan.open("w", encoding="utf-8") as out:
    for row in drop_rows:
        out.write(json.dumps(row, ensure_ascii=False) + "\\n")

kept_texts = Counter()
with out_manifest.open("r", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            row = json.loads(line)
            kept_texts[norm_text(row.get("normalized") or row.get("text"))] += 1
remaining_duplicate_groups = sum(1 for count in kept_texts.values() if count > 1)
remaining_duplicate_surplus_rows = sum(count - 1 for count in kept_texts.values() if count > 1)

summary = {{
    "source_manifest": str(source_manifest),
    "remote_root": str(remote_root),
    "output_manifest": str(out_manifest),
    "drop_plan": str(drop_plan),
    "source_rows": len(rows),
    "output_rows": len(keep_ids),
    "dropped_rows": len(drop_rows),
    "source_hours": round(source_seconds / 3600.0, 6),
    "output_hours": round(kept_seconds / 3600.0, 6),
    "dropped_hours": round(dropped_seconds / 3600.0, 6),
    "internal_duplicate_text_groups_before": sum(1 for group in groups.values() if len(group) > 1),
    "internal_duplicate_text_surplus_rows_before": len(drop_rows),
    "internal_duplicate_text_groups_after": remaining_duplicate_groups,
    "internal_duplicate_text_surplus_rows_after": remaining_duplicate_surplus_rows,
    "missing_audio_files": len(missing_audio),
    "missing_audio_examples": missing_audio,
    "split_counts": dict(split_counts),
    "scenario_counts": dict(scenario_counts),
    "gender_counts": dict(gender_counts),
    "top_duplicate_groups": sorted(duplicate_group_summaries, key=lambda item: (-item["dropped_rows"], item["text"]))[:40],
}}
summary["status"] = "ok_internal_text_unique" if summary["missing_audio_files"] == 0 and remaining_duplicate_surplus_rows == 0 else "needs_review"
(remote_root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False))
"""
    return "python3 -c " + shlex.quote(code)


def write_tsv(path: Path, summary: dict[str, Any]) -> None:
    fields = ["metric", "value"]
    rows = [
        {"metric": "status", "value": summary["status"]},
        {"metric": "source_rows", "value": summary["source_rows"]},
        {"metric": "output_rows", "value": summary["output_rows"]},
        {"metric": "dropped_rows", "value": summary["dropped_rows"]},
        {"metric": "source_hours", "value": summary["source_hours"]},
        {"metric": "output_hours", "value": summary["output_hours"]},
        {"metric": "dropped_hours", "value": summary["dropped_hours"]},
        {"metric": "internal_duplicate_text_groups_before", "value": summary["internal_duplicate_text_groups_before"]},
        {"metric": "internal_duplicate_text_surplus_rows_before", "value": summary["internal_duplicate_text_surplus_rows_before"]},
        {"metric": "internal_duplicate_text_groups_after", "value": summary["internal_duplicate_text_groups_after"]},
        {"metric": "internal_duplicate_text_surplus_rows_after", "value": summary["internal_duplicate_text_surplus_rows_after"]},
        {"metric": "missing_audio_files", "value": summary["missing_audio_files"]},
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--filtered-audit", type=Path, default=DEFAULT_FILTERED_AUDIT)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    filtered = read_json(args.filtered_audit)
    stdout = run_remote(args.host, args.password, remote_python(filtered["combined_manifest"], args.remote_root))
    summary = json.loads(stdout.strip().splitlines()[-1])
    summary.update(
        {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": "AI4Bharat_IndicVoices_R_Nepali",
            "host": args.host,
            "source_filtered_audit": str(args.filtered_audit),
            "policy": "keep one row per exact normalized transcript; choose highest SNR, then longest duration, then highest id",
            "counted_clean_hours": 0.0,
            "counting_rule": (
                "This closes only the internal exact repeated-text policy for the candidate manifest. "
                "It remains 0 counted clean/TTS-base hours until license, listening labels, and final promotion pass."
            ),
        }
    )
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, summary)
    print(
        f"wrote {args.out_json} status={summary['status']} "
        f"output_hours={summary['output_hours']} dropped_rows={summary['dropped_rows']}"
    )


if __name__ == "__main__":
    main()
