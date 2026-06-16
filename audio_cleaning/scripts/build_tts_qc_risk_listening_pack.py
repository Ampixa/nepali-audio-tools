#!/usr/bin/env python3
"""Build a supplemental listening pack from full-package machine-QC risk rows."""

from __future__ import annotations

import argparse
import csv
import io
import json
import shlex
import subprocess
import tarfile
from collections import Counter, defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_RISK_TSV = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_MASTER_TSV = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_OUT_DIR = CATALOG / "tts_qc_risk_listening_pack_20260614"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"

LABEL_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "notes"]
SHEET_FIELDS = [
    "review_index",
    "review_bucket",
    "lane",
    "id",
    "video_id",
    "channel",
    "title",
    "duration_sec",
    "segment_start_sec",
    "segment_end_sec",
    "speaker_id",
    "rms_dbfs",
    "peak_dbfs",
    "silence_ratio",
    "clipping_ratio",
    "risk_flags",
    "source_url",
    "remote_audio_path",
    "audio_file",
    "text",
    *LABEL_FIELDS,
]


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def f(row: dict[str, str], key: str) -> float:
    try:
        return float(row.get(key) or 0.0)
    except ValueError:
        return 0.0


def is_severe(row: dict[str, str]) -> bool:
    flags = set((row.get("risk_flags") or "").split(","))
    return bool(flags - {"clipping_risk"})


def select_rows(risk_rows: list[dict[str, str]], master_rows: list[dict[str, str]], target_rows: int) -> list[dict[str, str]]:
    master_ids = {row.get("source_row_id") or row.get("id") for row in master_rows}
    candidates = [row for row in risk_rows if row.get("id") not in master_ids]
    selected: list[dict[str, str]] = []
    selected_ids: set[str] = set()

    severe = sorted(
        [row for row in candidates if is_severe(row)],
        key=lambda row: (
            "high_near_silence" not in (row.get("risk_flags") or ""),
            -f(row, "silence_ratio"),
            -f(row, "clipping_ratio"),
            row.get("lane") or "",
            row.get("id") or "",
        ),
    )
    for row in severe:
        if len(selected) >= target_rows:
            return selected
        selected.append(row)
        selected_ids.add(row["id"])

    by_lane: dict[str, deque[dict[str, str]]] = defaultdict(deque)
    for row in sorted(
        [row for row in candidates if row.get("id") not in selected_ids],
        key=lambda row: (-f(row, "clipping_ratio"), -f(row, "peak_dbfs"), f(row, "rms_dbfs"), row.get("id") or ""),
    ):
        by_lane[row.get("lane") or ""].append(row)

    lanes = deque(sorted(by_lane, key=lambda lane: -len(by_lane[lane])))
    while len(selected) < target_rows and lanes:
        lane = lanes.popleft()
        rows = by_lane[lane]
        if rows:
            row = rows.popleft()
            selected.append(row)
            selected_ids.add(row["id"])
        if rows:
            lanes.append(lane)

    return selected


def scp_remote_batch(host: str, password: str, remote_paths: list[str], local_dir: Path) -> None:
    local_dir.mkdir(parents=True, exist_ok=True)
    if not remote_paths:
        return
    code = (
        "import json, pathlib, sys, tarfile\n"
        f"paths = json.loads({json.dumps(remote_paths)!r})\n"
        "with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as tar:\n"
        "    for value in paths:\n"
        "        path = pathlib.Path(value)\n"
        "        tar.add(path, arcname=path.name)\n"
    )
    remote = "bash -lc " + shlex.quote("python3 -c " + shlex.quote(code))
    cmd = [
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
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r|") as tar:
        tar.extractall(local_dir)


def write_review_pack(out_dir: Path, rows: list[dict[str, str]], host: str, password: str, copy_audio: bool) -> dict[str, Any]:
    audio_dir = out_dir / "audio"
    review_sheet = out_dir / "review_sheet.tsv"
    review_manifest = out_dir / "review_manifest.jsonl"
    missing: list[dict[str, str]] = []
    copied = 0

    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)
    if copy_audio:
        remote_paths = [row["resolved_audio_path"] for row in rows]
        scp_remote_batch(host, password, remote_paths, audio_dir)

    with review_sheet.open("w", encoding="utf-8", newline="") as sf, review_manifest.open("w", encoding="utf-8") as mf:
        writer = csv.DictWriter(sf, fieldnames=SHEET_FIELDS, delimiter="\t")
        writer.writeheader()
        for index, row in enumerate(rows, start=1):
            audio_file = audio_dir / f"{index:03d}_{row['id']}.wav"
            if copy_audio:
                downloaded = audio_dir / Path(row["resolved_audio_path"]).name
                if downloaded.exists() and downloaded.stat().st_size > 0:
                    if downloaded != audio_file:
                        downloaded.replace(audio_file)
                    copied += 1
                elif audio_file.exists() and audio_file.stat().st_size > 0:
                    copied += 1
                else:
                    missing.append({"id": row.get("id", ""), "remote_audio_path": row.get("resolved_audio_path", "")})
            out = {
                "review_index": index,
                "review_bucket": "qc_severe_risk" if is_severe(row) else "qc_clipping_risk_balanced",
                "lane": row.get("lane", ""),
                "id": row.get("id", ""),
                "video_id": row.get("video_id", ""),
                "channel": row.get("channel", ""),
                "title": row.get("title", ""),
                "duration_sec": row.get("manifest_duration_sec", ""),
                "segment_start_sec": row.get("segment_start_sec", ""),
                "segment_end_sec": row.get("segment_end_sec", ""),
                "speaker_id": row.get("speaker_id", ""),
                "rms_dbfs": row.get("rms_dbfs", ""),
                "peak_dbfs": row.get("peak_dbfs", ""),
                "silence_ratio": row.get("silence_ratio", ""),
                "clipping_ratio": row.get("clipping_ratio", ""),
                "risk_flags": row.get("risk_flags", ""),
                "source_url": row.get("source_url", ""),
                "remote_audio_path": row.get("resolved_audio_path", ""),
                "audio_file": str(audio_file),
                "text": row.get("text", ""),
                "label_audio_clean": "",
                "label_text_match": "",
                "label_single_speaker": "",
                "notes": "",
            }
            writer.writerow(out)
            manifest = dict(row)
            manifest["review_index"] = index
            manifest["review_audio_file"] = str(audio_file)
            manifest["review_audio_copied"] = audio_file.exists() and audio_file.stat().st_size > 0
            mf.write(json.dumps(manifest, ensure_ascii=False) + "\n")

    return {
        "review_sheet": str(review_sheet),
        "review_manifest": str(review_manifest),
        "audio_dir": str(audio_dir),
        "copied_audio_files": copied,
        "missing_audio_files": len(missing),
        "missing": missing[:20],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--risk-tsv", type=Path, default=DEFAULT_RISK_TSV)
    parser.add_argument("--master-tsv", type=Path, default=DEFAULT_MASTER_TSV)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--target-rows", type=int, default=160)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--no-copy-audio", action="store_true")
    args = parser.parse_args()

    risk_rows = read_tsv(args.risk_tsv)
    master_rows = read_tsv(args.master_tsv)
    selected = select_rows(risk_rows, master_rows, args.target_rows)
    pack = write_review_pack(args.out_dir, selected, args.host, args.password, copy_audio=not args.no_copy_audio)

    master_ids = {row.get("source_row_id") or row.get("id") for row in master_rows}
    selected_ids = {row.get("id") for row in selected}
    risk_ids = {row.get("id") for row in risk_rows}
    master_covered = risk_ids & master_ids
    combined_covered = master_covered | selected_ids
    bucket_counts = Counter("qc_severe_risk" if is_severe(row) else "qc_clipping_risk_balanced" for row in selected)
    lane_counts = Counter(row.get("lane", "") for row in selected)
    flag_counts = Counter(row.get("risk_flags", "") for row in selected)
    sample_hours = round(sum(f(row, "manifest_duration_sec") for row in selected) / 3600.0, 6)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_human_review" if pack["missing_audio_files"] == 0 and len(selected) > 0 else "missing_audio_files",
        "source_risk_tsv": str(args.risk_tsv),
        "source_master_tsv": str(args.master_tsv),
        "pack_dir": str(args.out_dir),
        "target_rows": args.target_rows,
        "sample_rows": len(selected),
        "sample_hours": sample_hours,
        "labeled_rows": 0,
        "unlabeled_rows": len(selected),
        "risk_population_rows": len(risk_rows),
        "master_existing_risk_covered_rows": len(master_covered),
        "supplemental_new_risk_rows": len(selected_ids - master_covered),
        "combined_risk_covered_rows": len(combined_covered),
        "combined_risk_coverage_pct": round((len(combined_covered) / len(risk_ids)) * 100.0, 6) if risk_ids else 0.0,
        "bucket_counts": dict(bucket_counts),
        "lane_counts": dict(lane_counts),
        "risk_flag_counts": dict(flag_counts),
        "review_sheet": pack["review_sheet"],
        "review_manifest": pack["review_manifest"],
        "review_html": str(args.out_dir / "review.html"),
        "review_ui_summary": str(args.out_dir / "review_ui_summary.json"),
        "listening_label_summary": str(args.out_dir / "listening_label_summary.json"),
        "audio_dir": pack["audio_dir"],
        "copied_audio_files": pack["copied_audio_files"],
        "missing_audio_files": pack["missing_audio_files"],
        "missing": pack["missing"],
        "counted_clean_hours": 0.0,
        "usage_note": "Supplemental QC-risk rows are for prioritizing human listening; they do not replace the source candidate's random/edge review queue.",
        "counting_rule": "This review pack counts 0 clean hours until labels are filled, synced into acceptance decisions, and final packaging closes.",
    }
    out_json = args.out_dir / "review_pack_summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(0 if summary["status"] == "ready_for_human_review" else 1)


if __name__ == "__main__":
    main()
