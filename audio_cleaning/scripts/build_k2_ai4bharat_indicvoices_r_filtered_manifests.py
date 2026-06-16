#!/usr/bin/env python3
"""Build filtered k2 manifests for IndicVoices-R after text-overlap drops."""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TRAIN_PROGRESS = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_TEST_MATERIALIZATION = CATALOG / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"
DEFAULT_DROP_PLAN = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_drop_plan_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_build_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_build_20260614.tsv"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/ai4bharat_indicvoices_r_nepali_20260613/final_candidate_text_overlap_dropped_20260614"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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
        raise RuntimeError(f"k2 IndicVoices filtered manifest build failed: {proc.stderr.strip()}")
    return proc.stdout


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "split",
        "source_manifest",
        "output_manifest",
        "source_rows",
        "dropped_rows",
        "output_rows",
        "source_hours",
        "dropped_hours",
        "output_hours",
        "missing_audio_files",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def remote_python(manifests: list[str], drop_ids: list[str], remote_root: str) -> str:
    manifest_json = json.dumps(manifests, ensure_ascii=True)
    drop_json = json.dumps(drop_ids, ensure_ascii=True)
    code = f"""
import json
from pathlib import Path

manifests = json.loads({manifest_json!r})
drop_ids = set(json.loads({drop_json!r}))
remote_root = Path({remote_root!r})
remote_root.mkdir(parents=True, exist_ok=True)

def duration(row):
    for key in ("duration", "header_duration", "duration_sec", "audio_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row[key])
        except (TypeError, ValueError):
            pass
    return 0.0

split_rows = {{}}
combined_manifest = remote_root / "manifest_text_overlap_dropped.jsonl"
combined = combined_manifest.open("w", encoding="utf-8")
seen_drop_ids = set()
missing_audio = []

try:
    for manifest in manifests:
        src = Path(manifest)
        with src.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                split = str(row.get("split") or "unknown")
                item = split_rows.setdefault(split, {{
                    "split": split,
                    "source_manifests": [],
                    "source_rows": 0,
                    "dropped_rows": 0,
                    "output_rows": 0,
                    "source_seconds": 0.0,
                    "dropped_seconds": 0.0,
                    "output_seconds": 0.0,
                    "missing_audio_files": 0,
                }})
                if str(src) not in item["source_manifests"]:
                    item["source_manifests"].append(str(src))
                item["source_rows"] += 1
                seconds = duration(row)
                item["source_seconds"] += seconds
                row_id = str(row.get("id") or "")
                if row_id in drop_ids:
                    item["dropped_rows"] += 1
                    item["dropped_seconds"] += seconds
                    seen_drop_ids.add(row_id)
                    continue
                audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
                if not audio_path or not Path(str(audio_path)).exists():
                    item["missing_audio_files"] += 1
                    if len(missing_audio) < 20:
                        missing_audio.append({{"id": row_id, "audio_path": str(audio_path or "")}})
                item["output_rows"] += 1
                item["output_seconds"] += seconds
                combined.write(json.dumps(row, ensure_ascii=False) + "\\n")
finally:
    combined.close()

rows = []
for split, item in sorted(split_rows.items()):
    split_dir = remote_root / split
    split_dir.mkdir(parents=True, exist_ok=True)
    out_manifest = split_dir / "manifest_text_overlap_dropped.jsonl"
    with combined_manifest.open("r", encoding="utf-8") as fin, out_manifest.open("w", encoding="utf-8") as fout:
        for line in fin:
            if not line.strip():
                continue
            row = json.loads(line)
            if str(row.get("split") or "unknown") == split:
                fout.write(json.dumps(row, ensure_ascii=False) + "\\n")
    summary = {{
        "split": split,
        "source_manifest": ";".join(item["source_manifests"]),
        "output_manifest": str(out_manifest),
        "source_rows": item["source_rows"],
        "dropped_rows": item["dropped_rows"],
        "output_rows": item["output_rows"],
        "source_hours": round(item["source_seconds"] / 3600.0, 6),
        "dropped_hours": round(item["dropped_seconds"] / 3600.0, 6),
        "output_hours": round(item["output_seconds"] / 3600.0, 6),
        "missing_audio_files": item["missing_audio_files"],
    }}
    summary["status"] = "ok" if summary["missing_audio_files"] == 0 else "missing_audio"
    (split_dir / "manifest_text_overlap_dropped_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    rows.append(summary)

missing_drop_ids = sorted(drop_ids - seen_drop_ids)
summary = {{
    "remote_root": str(remote_root),
    "combined_manifest": str(combined_manifest),
    "manifest_count": len(manifests),
    "source_rows": sum(row["source_rows"] for row in rows),
    "dropped_rows": sum(row["dropped_rows"] for row in rows),
    "output_rows": sum(row["output_rows"] for row in rows),
    "source_hours": round(sum(row["source_hours"] for row in rows), 6),
    "dropped_hours": round(sum(row["dropped_hours"] for row in rows), 6),
    "output_hours": round(sum(row["output_hours"] for row in rows), 6),
    "missing_audio_files": sum(row["missing_audio_files"] for row in rows),
    "missing_audio_examples": missing_audio,
    "drop_ids_expected": len(drop_ids),
    "drop_ids_seen": len(seen_drop_ids),
    "missing_drop_ids": missing_drop_ids,
    "rows": rows,
}}
summary["status"] = "ok" if summary["missing_audio_files"] == 0 and not missing_drop_ids else "gaps_found"
(remote_root / "filtered_manifest_build_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-progress", type=Path, default=DEFAULT_TRAIN_PROGRESS)
    parser.add_argument("--test-materialization", type=Path, default=DEFAULT_TEST_MATERIALIZATION)
    parser.add_argument("--drop-plan", type=Path, default=DEFAULT_DROP_PLAN)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    train = read_json(args.train_progress)
    test = read_json(args.test_materialization)
    drop_plan = read_json(args.drop_plan)
    manifests = [chunk["manifest_path"] for chunk in train["chunks"] if chunk.get("status") == "ok"]
    manifests.append(test["manifest_path"])
    drop_ids = [row["indic_id"] for row in drop_plan.get("rows", []) if row.get("action") == "drop_exact_accepted_text_overlap"]
    remote_summary = json.loads(run_remote(args.host, args.password, remote_python(manifests, drop_ids, args.remote_root)))
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "source_drop_plan": str(args.drop_plan),
        "host": args.host,
        **remote_summary,
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "Filtered manifests apply the exact accepted-text-overlap drop plan. They remain candidate packaging inputs only until listening labels, license policy, and final acceptance pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, summary["rows"])
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
