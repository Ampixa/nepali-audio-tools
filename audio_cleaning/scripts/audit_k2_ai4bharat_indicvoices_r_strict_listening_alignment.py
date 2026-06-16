#!/usr/bin/env python3
"""Audit IndicVoices-R listening review rows against the strict text-unique manifest."""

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
DEFAULT_INTERNAL_TEXT_UNIQUE = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_REVIEW_SHEET = CATALOG / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614" / "review_sheet.local_audio.tsv"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_alignment_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_alignment_20260614.tsv"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_review_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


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


def strict_manifest_ids(host: str, password: str, manifest: str) -> set[str]:
    code = f"""
import json
from pathlib import Path
path = Path({manifest!r})
with path.open("r", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            row = json.loads(line)
            print(row.get("id") or "")
"""
    proc = subprocess.run(
        ssh_command(host, password, "python3 -c " + shlex.quote(code)),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 strict listening alignment audit failed: {proc.stderr.strip()}")
    return {line.strip() for line in proc.stdout.splitlines() if line.strip()}


def local_audio_exists(row: dict[str, str], review_sheet: Path) -> bool:
    audio_file = row.get("audio_file") or ""
    if not audio_file:
        return False
    path = Path(audio_file)
    if path.is_absolute() and path.exists():
        return True
    local_audio = review_sheet.parent / "audio" / path.name
    return local_audio.exists()


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = ["review_index", "id", "status", "reason", "review_bucket", "duration", "audio_file"]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--internal-text-unique", type=Path, default=DEFAULT_INTERNAL_TEXT_UNIQUE)
    parser.add_argument("--review-sheet", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    strict = read_json(args.internal_text_unique)
    review_rows = read_review_rows(args.review_sheet)
    strict_ids = strict_manifest_ids(args.host, args.password, strict["output_manifest"])

    detail_rows: list[dict[str, Any]] = []
    stale_rows: list[dict[str, Any]] = []
    missing_audio_rows: list[dict[str, Any]] = []
    valid_rows = 0
    for row in review_rows:
        row_id = row.get("id", "")
        in_strict = row_id in strict_ids
        audio_ok = local_audio_exists(row, args.review_sheet)
        if in_strict and audio_ok:
            status = "valid"
            reason = ""
            valid_rows += 1
        elif not in_strict:
            status = "stale_not_in_strict_manifest"
            reason = "row was removed by accepted-text or internal repeated-text strict filtering"
        else:
            status = "missing_local_audio"
            reason = "review row is strict-valid but local review audio file is missing"
        detail = {
            "review_index": row.get("review_index", ""),
            "id": row_id,
            "status": status,
            "reason": reason,
            "review_bucket": row.get("review_bucket", ""),
            "duration": row.get("duration", ""),
            "audio_file": row.get("audio_file", ""),
        }
        detail_rows.append(detail)
        if status == "stale_not_in_strict_manifest":
            stale_rows.append(detail)
        if status == "missing_local_audio":
            missing_audio_rows.append(detail)

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "status": "aligned" if not stale_rows and not missing_audio_rows else "stale_or_missing_rows",
        "strict_manifest": strict["output_manifest"],
        "strict_candidate_rows": strict["output_rows"],
        "strict_candidate_hours": strict["output_hours"],
        "review_sheet": str(args.review_sheet),
        "review_rows": len(review_rows),
        "valid_review_rows": valid_rows,
        "stale_review_rows": len(stale_rows),
        "missing_local_audio_rows": len(missing_audio_rows),
        "stale_rows": stale_rows[:50],
        "missing_local_audio": missing_audio_rows[:50],
        "counted_clean_hours": 0.0,
        "counting_rule": (
            "This checks whether the current IndicVoices-R listening sample is still valid after strict "
            "internal repeated-text filtering. It does not count clean hours."
        ),
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, detail_rows)
    print(
        f"wrote {args.out_json} status={out['status']} "
        f"valid={valid_rows} stale={len(stale_rows)} missing_audio={len(missing_audio_rows)}"
    )


if __name__ == "__main__":
    main()
