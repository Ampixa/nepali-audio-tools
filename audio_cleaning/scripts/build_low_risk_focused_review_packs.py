#!/usr/bin/env python3
"""Build low-risk-only review packs from existing random review sheets."""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_TTS_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_TTS_RISK = CATALOG / "k2_tts_audio_unique_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_INDIC_LOCAL = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_sheet.local_audio.tsv"
DEFAULT_INDIC_RISK = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_audio_quality_risk_rows_20260614.tsv"
DEFAULT_OUT_ROOT = CATALOG / "low_risk_focused_review_packs_20260614"


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def risk_ids(path: Path) -> set[str]:
    _fields, rows = read_tsv(path)
    return {row["id"] for row in rows}


def audio_source(row: dict[str, str]) -> Path:
    return Path(row.get("local_audio_file") or row.get("audio_file") or "")


def prepare_rows(
    rows: list[dict[str, str]],
    fieldnames: list[str],
    risk: set[str],
    out_dir: Path,
) -> tuple[list[str], list[dict[str, str]], int, int]:
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    focused: list[dict[str, str]] = []
    missing_audio = 0
    linked_audio = 0
    for idx, source_row in enumerate([row for row in rows if row["id"] not in risk], start=1):
        row = dict(source_row)
        src = audio_source(row)
        suffix = src.suffix or ".wav"
        link = audio_dir / f"{idx:03d}_{row['id']}{suffix}"
        if link.exists() or link.is_symlink():
            link.unlink()
        if src.exists():
            try:
                os.link(src.resolve(), link)
            except OSError:
                shutil.copy2(src.resolve(), link)
            linked_audio += 1
        else:
            missing_audio += 1
        if "local_audio_file" in fieldnames:
            row["local_audio_file"] = str(link)
        row["audio_file"] = str(link)
        row["review_bucket"] = "focused_low_risk"
        focused.append(row)
    return fieldnames, focused, linked_audio, missing_audio


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, cwd=ROOT.parent, check=True)


def build_ui(kind: str, review_sheet: Path, out_dir: Path) -> dict[str, Any]:
    if kind == "tts":
        out_html = out_dir / "review.html"
        out_json = out_dir / "review_ui_summary.json"
        run(
            [
                PY,
                str(ROOT / "scripts" / "build_tts_listening_review_ui.py"),
                "--master",
                str(review_sheet),
                "--out-html",
                str(out_html),
                "--out-json",
                str(out_json),
                "--title",
                "TTS Existing Random Low-Risk Review",
                "--export-filename",
                "tts_existing_random_low_risk_subset.labeled.tsv",
            ]
        )
    else:
        out_html = out_dir / "review.html"
        out_json = out_dir / "review_ui_summary.json"
        run(
            [
                PY,
                str(ROOT / "scripts" / "build_ai4bharat_indicvoices_r_local_review_ui.py"),
                "--review-sheet",
                str(review_sheet),
                "--out-html",
                str(out_html),
                "--out-json",
                str(out_json),
            ]
        )
    return json.loads(out_json.read_text(encoding="utf-8"))


def pack(
    *,
    name: str,
    kind: str,
    source_sheet: Path,
    risk_tsv: Path,
    out_root: Path,
    expected_export: str,
) -> dict[str, Any]:
    fieldnames, rows = read_tsv(source_sheet)
    risk = risk_ids(risk_tsv)
    out_dir = out_root / name
    focused_fields, focused_rows, linked_audio, missing_audio = prepare_rows(rows, fieldnames, risk, out_dir)
    review_sheet = out_dir / "review_sheet.tsv"
    write_tsv(review_sheet, focused_fields, focused_rows)
    ui = build_ui(kind, review_sheet, out_dir)
    review_manifest = out_dir / "review_manifest.jsonl"
    with review_manifest.open("w", encoding="utf-8") as f:
        for row in focused_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {
        "name": name,
        "kind": kind,
        "status": "ready" if focused_rows and missing_audio == 0 and ui.get("status") == "ready" else "blocked",
        "source_sheet": str(source_sheet),
        "risk_tsv": str(risk_tsv),
        "pack_dir": str(out_dir),
        "review_sheet": str(review_sheet),
        "review_manifest": str(review_manifest),
        "review_html": str(out_dir / "review.html"),
        "review_ui_summary": str(out_dir / "review_ui_summary.json"),
        "expected_export": str(out_dir / expected_export),
        "source_rows": len(rows),
        "risk_rows_excluded": len(rows) - len(focused_rows),
        "focused_rows": len(focused_rows),
        "linked_audio_files": linked_audio,
        "missing_audio_files": missing_audio,
        "counted_clean_hours": 0.0,
    }


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-master", type=Path, default=DEFAULT_TTS_MASTER)
    parser.add_argument("--tts-risk", type=Path, default=DEFAULT_TTS_RISK)
    parser.add_argument("--indic-local", type=Path, default=DEFAULT_INDIC_LOCAL)
    parser.add_argument("--indic-risk", type=Path, default=DEFAULT_INDIC_RISK)
    parser.add_argument("--out-root", type=Path, default=DEFAULT_OUT_ROOT)
    args = parser.parse_args()

    args.out_root.mkdir(parents=True, exist_ok=True)
    packs = [
        pack(
            name="tts_existing_random_low_risk_subset",
            kind="tts",
            source_sheet=args.tts_master,
            risk_tsv=args.tts_risk,
            out_root=args.out_root,
            expected_export="tts_existing_random_low_risk_subset.labeled.tsv",
        ),
        pack(
            name="indicvoices_existing_strict_low_risk_subset",
            kind="indicvoices",
            source_sheet=args.indic_local,
            risk_tsv=args.indic_risk,
            out_root=args.out_root,
            expected_export="indicvoices_review_labels.jsonl",
        ),
    ]
    status = "ready_for_human_review" if all(row["status"] == "ready" for row in packs) else "blocked"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "packs": {row["name"]: row for row in packs},
        "total_focused_rows": sum(row["focused_rows"] for row in packs),
        "total_risk_rows_excluded": sum(row["risk_rows_excluded"] for row in packs),
        "total_missing_audio_files": sum(row["missing_audio_files"] for row in packs),
        "counted_clean_hours": 0.0,
        "counting_rule": "Focused review packs only reduce reviewer ambiguity. Hours remain 0 until labels, policy, final accounting, and validation pass.",
    }
    out_json = args.out_root / "low_risk_focused_review_packs_summary.json"
    out_md = args.out_root / "low_risk_focused_review_packs_summary.md"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Low-risk focused review packs",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["total focused rows", summary["total_focused_rows"]],
                ["total risk rows excluded", summary["total_risk_rows_excluded"]],
                ["total missing audio files", summary["total_missing_audio_files"]],
                ["counted clean hours", summary["counted_clean_hours"]],
            ],
        ),
        "",
        *line_table(
            ["Pack", "Focused rows", "Excluded rows", "Missing audio", "Review HTML", "Expected export"],
            [
                [
                    row["name"],
                    row["focused_rows"],
                    row["risk_rows_excluded"],
                    row["missing_audio_files"],
                    row["review_html"],
                    row["expected_export"],
                ]
                for row in packs
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    out_md.write_text("\n".join(md), encoding="utf-8")
    print(out_json)
    print(out_md)
    if status != "ready_for_human_review":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
