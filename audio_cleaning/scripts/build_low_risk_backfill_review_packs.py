#!/usr/bin/env python3
"""Build low-risk backfill review packs for the 1000h risk-exclusion path."""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import shlex
import subprocess
import tarfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TTS_PACKAGE_TSV = CATALOG / "k2_tts_audio_unique_prefinal_package_20260614.tsv"
DEFAULT_TTS_RISK_TSV = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_TTS_MASTER_TSV = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_INDIC_PACKAGE_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_package_20260614.tsv"
DEFAULT_INDIC_RISK_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_INDIC_RANDOM_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_sheet.tsv"
DEFAULT_OUT_ROOT = CATALOG / "low_risk_backfill_review_packs_20260614"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"

LABEL_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "notes"]
TTS_FIELDS = [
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
    "source_url",
    "remote_audio_path",
    "audio_file",
    "text",
    *LABEL_FIELDS,
]
INDIC_FIELDS = [
    "review_index",
    "review_bucket",
    "id",
    "split",
    "scenario",
    "speaker_id",
    "gender",
    "age_group",
    "duration",
    "snr",
    "cer",
    "remote_audio_path",
    "audio_file",
    "text",
    "verbatim",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
    "label_speaker_suitable_tts",
    "notes",
]


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def row_id(row: dict[str, str]) -> str:
    return row.get("source_row_id") or row.get("id") or ""


def package_manifests(package_tsv: Path) -> dict[str, dict[str, str]]:
    rows = read_tsv(package_tsv)
    return {row["lane"]: row for row in rows}


def risk_ids(risk_tsv: Path) -> set[str]:
    return {row["id"] for row in read_tsv(risk_tsv)}


def remote_select_rows(
    host: str,
    password: str,
    manifest_by_lane: dict[str, str],
    audio_dir_by_lane: dict[str, str],
    excluded_ids: set[str],
    deficits: dict[str, int],
    seed: int,
) -> list[dict[str, Any]]:
    payload = {
        "manifest_by_lane": manifest_by_lane,
        "audio_dir_by_lane": audio_dir_by_lane,
        "excluded_ids": sorted(excluded_ids),
        "deficits": deficits,
        "seed": seed,
    }
    code = r"""
import json
import random
import sys
from pathlib import Path

payload = json.load(sys.stdin)
manifest_by_lane = payload["manifest_by_lane"]
audio_dir_by_lane = payload["audio_dir_by_lane"]
excluded_ids = set(payload["excluded_ids"])
deficits = payload["deficits"]
seed = int(payload["seed"])
rng = random.Random(seed)

selected = []
for lane, needed in sorted(deficits.items()):
    if needed <= 0:
        continue
    manifest = Path(manifest_by_lane[lane])
    audio_dir = Path(audio_dir_by_lane[lane])
    candidates = []
    with manifest.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            rid = str(row.get("id") or "")
            if not rid or rid in excluded_ids:
                continue
            row["lane"] = lane
            row["remote_audio_path"] = str(audio_dir / str(row.get("audio_path", "")).split("/")[-1])
            candidates.append(row)
    rng.shuffle(candidates)
    candidates.sort(key=lambda row: (str(row.get("speaker_id") or ""), str(row.get("id") or "")))
    selected.extend(candidates[:needed])
print(json.dumps(selected, ensure_ascii=False))
"""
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
        "python3 -c " + shlex.quote(code),
    ]
    proc = subprocess.run(
        cmd,
        input=json.dumps(payload),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return json.loads(proc.stdout)


def copy_audio(host: str, password: str, rows: list[dict[str, Any]], audio_dir: Path) -> int:
    audio_dir.mkdir(parents=True, exist_ok=True)
    paths = [str(row["remote_audio_path"]) for row in rows]
    code = (
        "import json, pathlib, sys, tarfile\n"
        f"paths = json.loads({json.dumps(paths)!r})\n"
        "with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as tar:\n"
        "    for value in paths:\n"
        "        path = pathlib.Path(value)\n"
        "        tar.add(path, arcname=path.name)\n"
    )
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
        "bash -lc " + shlex.quote("python3 -c " + shlex.quote(code)),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r|") as tar:
        tar.extractall(audio_dir)
    return sum(1 for path in audio_dir.glob("*.wav") if path.stat().st_size > 0)


def build_tts_rows(selected: list[dict[str, Any]], audio_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for idx, row in enumerate(selected, start=1):
        local_audio = audio_dir / f"{idx:03d}_{row['id']}.wav"
        downloaded = audio_dir / Path(row["remote_audio_path"]).name
        if downloaded.exists() and downloaded != local_audio:
            downloaded.replace(local_audio)
        rows.append(
            {
                "review_index": idx,
                "review_bucket": "low_risk_backfill",
                "lane": row.get("lane", ""),
                "id": row.get("id", ""),
                "video_id": row.get("video_id", ""),
                "channel": row.get("channel", ""),
                "title": row.get("title", ""),
                "duration_sec": row.get("duration_sec") or row.get("audio_duration") or "",
                "segment_start_sec": row.get("segment_start_sec", ""),
                "segment_end_sec": row.get("segment_end_sec", ""),
                "speaker_id": row.get("speaker_id", ""),
                "source_url": row.get("source_url", ""),
                "remote_audio_path": row.get("remote_audio_path", ""),
                "audio_file": str(local_audio),
                "text": row.get("text") or row.get("reference_text") or "",
                "label_audio_clean": "",
                "label_text_match": "",
                "label_single_speaker": "",
                "notes": "",
            }
        )
    return rows


def build_indic_rows(selected: list[dict[str, Any]], audio_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for idx, row in enumerate(selected, start=1):
        local_audio = audio_dir / f"{idx:03d}_{row['id']}.wav"
        downloaded = audio_dir / Path(row["remote_audio_path"]).name
        if downloaded.exists() and downloaded != local_audio:
            downloaded.replace(local_audio)
        rows.append(
            {
                "review_index": idx,
                "review_bucket": "low_risk_backfill",
                "id": row.get("id", ""),
                "split": row.get("split", ""),
                "scenario": row.get("scenario", ""),
                "speaker_id": row.get("speaker_id", ""),
                "gender": row.get("gender", ""),
                "age_group": row.get("age_group", ""),
                "duration": row.get("duration") or row.get("header_duration") or "",
                "snr": row.get("snr", ""),
                "cer": row.get("cer", ""),
                "remote_audio_path": row.get("remote_audio_path", ""),
                "audio_file": str(local_audio),
                "text": row.get("text", ""),
                "verbatim": row.get("verbatim", ""),
                "label_audio_clean": "",
                "label_text_match": "",
                "label_single_speaker": "",
                "label_speaker_suitable_tts": "",
                "notes": "",
            }
        )
    return rows


def write_pack(out_dir: Path, fieldnames: list[str], sheet_rows: list[dict[str, Any]], selected: list[dict[str, Any]]) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    review_sheet = out_dir / "review_sheet.tsv"
    review_manifest = out_dir / "review_manifest.jsonl"
    write_tsv(review_sheet, fieldnames, sheet_rows)
    with review_manifest.open("w", encoding="utf-8") as f:
        for idx, row in enumerate(selected, start=1):
            item = dict(row)
            item["review_index"] = idx
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    copied = sum(1 for row in sheet_rows if Path(row["audio_file"]).exists() and Path(row["audio_file"]).stat().st_size > 0)
    return {
        "pack_dir": str(out_dir),
        "review_sheet": str(review_sheet),
        "review_manifest": str(review_manifest),
        "review_html": str(out_dir / "review.html"),
        "review_ui_summary": str(out_dir / "review_ui_summary.json"),
        "listening_label_summary": str(out_dir / "listening_label_summary.json"),
        "audio_dir": str(out_dir / "audio"),
        "sample_rows": len(sheet_rows),
        "labeled_rows": 0,
        "unlabeled_rows": len(sheet_rows),
        "copied_audio_files": copied,
        "missing_audio_files": len(sheet_rows) - copied,
        "sample_hours": round(
            sum(float(row.get("duration_sec") or row.get("duration") or 0.0) for row in sheet_rows) / 3600.0,
            6,
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-package-tsv", type=Path, default=DEFAULT_TTS_PACKAGE_TSV)
    parser.add_argument("--tts-risk-tsv", type=Path, default=DEFAULT_TTS_RISK_TSV)
    parser.add_argument("--tts-master-tsv", type=Path, default=DEFAULT_TTS_MASTER_TSV)
    parser.add_argument("--indic-package-tsv", type=Path, default=DEFAULT_INDIC_PACKAGE_TSV)
    parser.add_argument("--indic-risk-tsv", type=Path, default=DEFAULT_INDIC_RISK_TSV)
    parser.add_argument("--indic-random-tsv", type=Path, default=DEFAULT_INDIC_RANDOM_TSV)
    parser.add_argument("--out-root", type=Path, default=DEFAULT_OUT_ROOT)
    parser.add_argument("--seed", type=int, default=20260614)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args()

    tts_pkg = package_manifests(args.tts_package_tsv)
    indic_pkg = package_manifests(args.indic_package_tsv)
    tts_risk = risk_ids(args.tts_risk_tsv)
    indic_risk = risk_ids(args.indic_risk_tsv)
    tts_master = read_tsv(args.tts_master_tsv)
    indic_random = read_tsv(args.indic_random_tsv)

    tts_existing = {row_id(row) for row in tts_master}
    indic_existing = {row_id(row) for row in indic_random}

    tts_low_by_lane = Counter()
    tts_risk_by_lane = Counter()
    for row in tts_master:
        lane = row["lane"]
        if row_id(row) in tts_risk:
            tts_risk_by_lane[lane] += 1
        else:
            tts_low_by_lane[lane] += 1
    tts_deficits = {lane: max(80 - tts_low_by_lane[lane], 0) for lane in sorted(tts_pkg)}

    indic_existing_risk = sum(1 for row in indic_random if row_id(row) in indic_risk)
    indic_deficits = {"ai4bharat_indicvoices_r_strict": indic_existing_risk}

    tts_selected = remote_select_rows(
        args.host,
        args.password,
        {lane: row["package_manifest"] for lane, row in tts_pkg.items()},
        {lane: row["audio_dir"] for lane, row in tts_pkg.items()},
        tts_existing | tts_risk,
        tts_deficits,
        args.seed,
    )
    indic_selected = remote_select_rows(
        args.host,
        args.password,
        {lane: row["package_manifest"] for lane, row in indic_pkg.items()},
        {lane: row["audio_dir"] for lane, row in indic_pkg.items()},
        indic_existing | indic_risk,
        indic_deficits,
        args.seed,
    )

    tts_dir = args.out_root / "tts_low_risk_backfill"
    indic_dir = args.out_root / "indicvoices_low_risk_backfill"
    copy_audio(args.host, args.password, tts_selected, tts_dir / "audio")
    copy_audio(args.host, args.password, indic_selected, indic_dir / "audio")

    tts_rows = build_tts_rows(tts_selected, tts_dir / "audio")
    indic_rows = build_indic_rows(indic_selected, indic_dir / "audio")
    tts_pack = write_pack(tts_dir, TTS_FIELDS, tts_rows, tts_selected)
    indic_pack = write_pack(indic_dir, INDIC_FIELDS, indic_rows, indic_selected)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_human_review"
        if tts_pack["missing_audio_files"] == 0 and indic_pack["missing_audio_files"] == 0
        else "missing_audio_files",
        "purpose": "Backfill low-risk random review rows when machine-risk rows are excluded from the 1000h acceptance path.",
        "tts_existing_random_rows": len(tts_master),
        "tts_existing_low_risk_rows": sum(tts_low_by_lane.values()),
        "tts_existing_risk_rows": sum(tts_risk_by_lane.values()),
        "tts_target_low_risk_rows": 480,
        "tts_backfill_rows": len(tts_rows),
        "tts_deficits_by_lane": tts_deficits,
        "tts_risk_rows_by_lane_in_existing_random": dict(tts_risk_by_lane),
        "indic_existing_random_rows": len(indic_random),
        "indic_existing_low_risk_rows": len(indic_random) - indic_existing_risk,
        "indic_existing_risk_rows": indic_existing_risk,
        "indic_target_low_risk_rows": 160,
        "indic_backfill_rows": len(indic_rows),
        "total_backfill_rows": len(tts_rows) + len(indic_rows),
        "labeled_rows": 0,
        "unlabeled_rows": len(tts_rows) + len(indic_rows),
        "packs": {
            "tts_low_risk_backfill": tts_pack,
            "indicvoices_low_risk_backfill": indic_pack,
        },
        "counted_clean_hours": 0.0,
        "counting_rule": "Backfill labels help support a risk-exclusion acceptance policy, but this artifact counts 0 clean hours.",
    }
    args.out_root.mkdir(parents=True, exist_ok=True)
    out_json = args.out_root / "low_risk_backfill_summary.json"
    out_md = args.out_root / "low_risk_backfill_summary.md"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Low-risk backfill review packs",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**",
        "",
        f"TTS existing low-risk/random rows: **{summary['tts_existing_low_risk_rows']} / {summary['tts_existing_random_rows']}**; backfill rows: **{summary['tts_backfill_rows']}**.",
        f"IndicVoices existing low-risk/random rows: **{summary['indic_existing_low_risk_rows']} / {summary['indic_existing_random_rows']}**; backfill rows: **{summary['indic_backfill_rows']}**.",
        f"Total backfill labels needed for risk-exclusion sampling depth: **{summary['total_backfill_rows']}**.",
        "",
        f"TTS review sheet: `{tts_pack['review_sheet']}`",
        f"IndicVoices review sheet: `{indic_pack['review_sheet']}`",
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(out_json)
    print(out_md)
    raise SystemExit(0 if summary["status"] == "ready_for_human_review" else 1)


if __name__ == "__main__":
    main()
