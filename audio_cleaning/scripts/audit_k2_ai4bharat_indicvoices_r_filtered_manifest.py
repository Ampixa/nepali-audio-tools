#!/usr/bin/env python3
"""Audit the filtered IndicVoices-R candidate manifest on k2."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_BUILD = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_build_20260614.json"
DEFAULT_DROP_PLAN = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_drop_plan_20260614.json"
DEFAULT_ACCEPTED_JSONL_ROOT = CATALOG / "hf_jsonl" / "clean" / "v1"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_filtered_manifest_audit_20260614.json"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"

SPACE_RE = re.compile(r"\s+")


def norm_text(value: Any) -> str:
    return SPACE_RE.sub(" ", str(value or "").strip())


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def accepted_texts(root: Path) -> tuple[set[str], dict[str, int]]:
    texts: set[str] = set()
    counts: Counter[str] = Counter()
    for path in sorted(root.glob("*/*.jsonl")):
        dataset = path.parent.name
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                counts[dataset] += 1
                for key in ("text", "reference_text", "source_reference_text_raw"):
                    text = norm_text(row.get(key))
                    if text:
                        texts.add(text)
    return texts, dict(counts)


def duration(row: dict[str, Any]) -> float:
    for key in ("duration", "header_duration", "duration_sec", "audio_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row[key])
        except (TypeError, ValueError):
            continue
    return 0.0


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


def stream_manifest(host: str, password: str, manifest: str) -> list[dict[str, Any]]:
    code = f"""
import json
from pathlib import Path
path = Path({manifest!r})
with path.open("r", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            row = json.loads(line)
            print(json.dumps(row, ensure_ascii=False))
"""
    proc = subprocess.run(
        ssh_command(host, password, "python3 -c " + shlex.quote(code)),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 filtered manifest audit failed: {proc.stderr.strip()}")
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--drop-plan", type=Path, default=DEFAULT_DROP_PLAN)
    parser.add_argument("--accepted-jsonl-root", type=Path, default=DEFAULT_ACCEPTED_JSONL_ROOT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    build = read_json(args.build)
    drop_plan = read_json(args.drop_plan)
    dropped_ids = {row["indic_id"] for row in drop_plan.get("rows", [])}
    accepted, accepted_counts = accepted_texts(args.accepted_jsonl_root)
    rows = stream_manifest(args.host, args.password, build["combined_manifest"])

    seen_ids: set[str] = set()
    present_dropped_ids: list[str] = []
    exact_text_overlap_rows = 0
    exact_text_overlap_examples: list[dict[str, Any]] = []
    missing_audio_files = 0
    missing_audio_examples: list[dict[str, str]] = []
    split_counts: Counter[str] = Counter()
    scenario_counts: Counter[str] = Counter()
    gender_counts: Counter[str] = Counter()
    speaker_counts: Counter[str] = Counter()
    total_seconds = 0.0

    internal_text_counts: Counter[str] = Counter()
    for row in rows:
        row_id = str(row.get("id") or "")
        seen_ids.add(row_id)
        if row_id in dropped_ids:
            present_dropped_ids.append(row_id)
        split_counts[str(row.get("split") or "")] += 1
        scenario_counts[str(row.get("scenario") or "")] += 1
        gender_counts[str(row.get("gender") or "")] += 1
        speaker = str(row.get("speaker_id") or "")
        if speaker:
            speaker_counts[speaker] += 1
        total_seconds += duration(row)
        audio_path = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
        if not audio_path:
            missing_audio_files += 1
            if len(missing_audio_examples) < 20:
                missing_audio_examples.append({"id": row_id, "audio_path": ""})
        for key in ("text", "normalized", "verbatim"):
            text = norm_text(row.get(key))
            if not text:
                continue
            if key == "text":
                internal_text_counts[text] += 1
            if text in accepted:
                exact_text_overlap_rows += 1
                if len(exact_text_overlap_examples) < 20:
                    exact_text_overlap_examples.append({"id": row_id, "field": key, "text": text[:200]})

    internal_duplicate_text_groups = sum(1 for count in internal_text_counts.values() if count > 1)
    internal_duplicate_text_surplus_rows = sum(count - 1 for count in internal_text_counts.values() if count > 1)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "source_build": str(args.build),
        "source_drop_plan": str(args.drop_plan),
        "host": args.host,
        "combined_manifest": build["combined_manifest"],
        "status": "ok_filtered_manifest_verified"
        if len(rows) == build.get("output_rows")
        and round(total_seconds / 3600.0, 6) == build.get("output_hours")
        and not present_dropped_ids
        and exact_text_overlap_rows == 0
        and missing_audio_files == 0
        else "gaps_found",
        "rows": len(rows),
        "duration_hours": round(total_seconds / 3600.0, 6),
        "expected_rows": build.get("output_rows"),
        "expected_hours": build.get("output_hours"),
        "dropped_ids_expected_absent": len(dropped_ids),
        "dropped_ids_present": len(present_dropped_ids),
        "dropped_ids_present_examples": present_dropped_ids[:20],
        "accepted_jsonl_datasets": accepted_counts,
        "accepted_unique_texts": len(accepted),
        "exact_text_overlap_rows": exact_text_overlap_rows,
        "exact_text_overlap_examples": exact_text_overlap_examples,
        "missing_audio_files": missing_audio_files,
        "missing_audio_examples": missing_audio_examples,
        "internal_duplicate_text_groups": internal_duplicate_text_groups,
        "internal_duplicate_text_surplus_rows": internal_duplicate_text_surplus_rows,
        "split_counts": dict(split_counts),
        "scenario_counts": dict(scenario_counts),
        "gender_counts": dict(gender_counts),
        "unique_speakers": len(speaker_counts),
        "counted_clean_hours": 0.0,
        "counting_rule": "This verifies the filtered candidate manifest only. It still counts 0 clean hours until listening labels, license/policy acceptance, and final promotion pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
