#!/usr/bin/env python3
"""Mirror IndicVoices-R listening-review WAVs from k2 into the local catalog."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614"
DEFAULT_REVIEW_SHEET = PACK / "review_sheet.tsv"
DEFAULT_OUT_DIR = PACK / "audio"
DEFAULT_OUT_JSON = PACK / "local_audio_mirror_summary.json"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def scp_file(host: str, password: str, remote_path: str, local_path: Path) -> None:
    local_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            "sshpass",
            "-p",
            password,
            "scp",
            "-q",
            "-o",
            "PubkeyAuthentication=no",
            "-o",
            "PreferredAuthentications=password",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/dev/null",
            f"{host}:{remote_path}",
            str(local_path),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"scp failed for {remote_path}: {proc.stderr.strip()}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-sheet", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args()

    rows = read_rows(args.review_sheet)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    reused = 0
    missing: list[dict[str, str]] = []
    local_rows: list[dict[str, str]] = []
    for row in rows:
        remote = row["audio_file"]
        local_name = Path(remote).name
        local = args.out_dir / local_name
        if local.exists() and local.stat().st_size > 44:
            reused += 1
        else:
            try:
                scp_file(args.host, args.password, remote, local)
                copied += 1
            except Exception as exc:
                missing.append({"id": row.get("id", ""), "audio_file": remote, "error": str(exc)[:300]})
                continue
        out = dict(row)
        out["remote_audio_file"] = remote
        out["audio_file"] = str(local)
        local_rows.append(out)

    local_sheet = args.out_dir.parent / "review_sheet.local_audio.tsv"
    if local_rows:
        with local_sheet.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(local_rows[0].keys()), delimiter="\t")
            writer.writeheader()
            writer.writerows(local_rows)

    total_bytes = sum(path.stat().st_size for path in args.out_dir.glob("*.wav"))
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ok" if not missing and len(local_rows) == len(rows) else "missing_audio",
        "review_sheet": str(args.review_sheet),
        "local_review_sheet": str(local_sheet),
        "audio_dir": str(args.out_dir),
        "source_rows": len(rows),
        "local_rows": len(local_rows),
        "copied_audio_files": copied,
        "reused_audio_files": reused,
        "missing_audio_files": len(missing),
        "audio_file_count": len(list(args.out_dir.glob("*.wav"))),
        "audio_bytes": total_bytes,
        "missing": missing,
        "counted_clean_hours": 0.0,
        "counting_rule": "Local audio mirror supports human review only. It does not promote IndicVoices-R hours without labels and final acceptance.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
