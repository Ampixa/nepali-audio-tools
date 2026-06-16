#!/usr/bin/env python3
"""Build a side-by-side review packet for ASR-stable DeepFilter candidates."""

from __future__ import annotations

import argparse
import csv
import html
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_ASR_SUMMARY_TSV = CATALOG / "deepfilter_asr_comparison_top50_summary_20260615.tsv"
DEFAULT_PROBE_TSV = CATALOG / "deepfilter_noise_probe_top50_20260615.tsv"
DEFAULT_OUT_DIR = CATALOG / "deepfilter_stable_review_packet_20260615"
DEFAULT_OUT_JSON = CATALOG / "deepfilter_stable_review_packet_20260615.json"
DEFAULT_OUT_TSV = DEFAULT_OUT_DIR / "review_sheet.tsv"
DEFAULT_OUT_HTML = DEFAULT_OUT_DIR / "review.html"
DEFAULT_OUT_MD = CATALOG / "deepfilter_stable_review_packet_20260615.md"
KEEP_DECISION = "asr_tie"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def fnum(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def h(value: float) -> float:
    return round(value, 6)


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def rel(path: Path, base: Path) -> str:
    return str(path.relative_to(base))


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--asr-summary-tsv", type=Path, default=DEFAULT_ASR_SUMMARY_TSV)
    parser.add_argument("--probe-tsv", type=Path, default=DEFAULT_PROBE_TSV)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    asr_rows_all = read_tsv(args.asr_summary_tsv)
    asr_rows = [row for row in asr_rows_all if row.get("decision") == KEEP_DECISION]
    excluded_rows = [row for row in asr_rows_all if row.get("decision") != KEEP_DECISION]
    probe_by_id = {row["id"]: row for row in read_tsv(args.probe_tsv)}
    audio_dir = args.out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    missing_audio = 0
    for row in sorted(asr_rows, key=lambda r: int(r.get("queue_rank") or 0)):
        source_id = row["source_id"]
        probe = probe_by_id.get(source_id, {})
        raw_source = Path(probe.get("raw_audio") or probe.get("raw_audio_file") or "")
        deepfilter_source = Path(probe.get("enhanced_audio") or probe.get("deepfilter_audio") or "")
        raw_out = audio_dir / f"{int(row['queue_rank']):04d}_{source_id}__raw.wav"
        deepfilter_out = audio_dir / f"{int(row['queue_rank']):04d}_{source_id}__deepfilter.wav"
        raw_exists = raw_source.exists()
        deepfilter_exists = deepfilter_source.exists()
        if raw_exists:
            shutil.copy2(raw_source, raw_out)
        if deepfilter_exists:
            shutil.copy2(deepfilter_source, deepfilter_out)
        missing_audio += int(not raw_exists) + int(not deepfilter_exists)
        out = {
            "source_id": source_id,
            "queue_rank": row.get("queue_rank", ""),
            "risk_bucket": row.get("risk_bucket", ""),
            "represented_duration_hours": row.get("represented_duration_hours", ""),
            "raw_cer": row.get("raw_cer", ""),
            "deepfilter_cer": row.get("deepfilter_cer", ""),
            "cer_delta_deepfilter_minus_raw": row.get("cer_delta_deepfilter_minus_raw", ""),
            "raw_bucket": row.get("raw_bucket", ""),
            "deepfilter_bucket": row.get("deepfilter_bucket", ""),
            "deepfilter_classification": probe.get("classification", ""),
            "deepfilter_reasons": probe.get("reasons", ""),
            "secondary_noise_flags": probe.get("secondary_noise_flags", ""),
            "noise_floor_delta_db": probe.get("noise_floor_delta_db", ""),
            "rms_delta_db": probe.get("rms_delta_db", ""),
            "low_band_delta": probe.get("low_band_delta", ""),
            "raw_audio": rel(raw_out, args.out_dir) if raw_exists else "",
            "deepfilter_audio": rel(deepfilter_out, args.out_dir) if deepfilter_exists else "",
            "source_audio_file": str(raw_source),
            "deepfilter_source_audio_file": str(deepfilter_source),
            "text": row.get("text", ""),
            "raw_asr_text": row.get("raw_asr_text", ""),
            "deepfilter_asr_text": row.get("deepfilter_asr_text", ""),
            "review_status": "ready_deepfilter_stable_side_by_side_review_not_acceptance",
            "review_instruction": "Listen raw and DeepFilter side by side; prefer DeepFilter only if background noise is lower and speech timbre, artifacts, single-speaker clarity, and text match remain acceptable.",
        }
        rows.append(out)

    fields = [
        "source_id",
        "queue_rank",
        "risk_bucket",
        "represented_duration_hours",
        "raw_cer",
        "deepfilter_cer",
        "cer_delta_deepfilter_minus_raw",
        "raw_bucket",
        "deepfilter_bucket",
        "deepfilter_classification",
        "deepfilter_reasons",
        "secondary_noise_flags",
        "noise_floor_delta_db",
        "rms_delta_db",
        "low_band_delta",
        "raw_audio",
        "deepfilter_audio",
        "source_audio_file",
        "deepfilter_source_audio_file",
        "text",
        "raw_asr_text",
        "deepfilter_asr_text",
        "review_status",
        "review_instruction",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    total_hours = h(sum(fnum(row["represented_duration_hours"]) for row in rows))
    excluded_hours = h(sum(fnum(row["represented_duration_hours"]) for row in excluded_rows))
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_deepfilter_stable_review_not_acceptance",
        "rows": len(rows),
        "represented_hours": total_hours,
        "excluded_rows": len(excluded_rows),
        "excluded_hours": excluded_hours,
        "excluded_reason": "raw_asr_better_or_deepfilter_not_text_stable",
        "missing_audio_files": missing_audio,
        "review_sheet": str(args.out_tsv),
        "review_html": str(args.out_html),
        "audio_dir": str(audio_dir),
        "counted_clean_hours": 0.0,
        "policy": "This packet is a focused human review surface for ASR-stable DeepFilter audio. ASR stability is transcript evidence only; no row is accepted for TTS-base until audio-clean, artifact, speaker, and final acceptance gates pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    row_html = "\n".join(
        "<tr>"
        f"<td>{esc(row['queue_rank'])}</td>"
        f"<td>{esc(row['source_id'])}</td>"
        f"<td>{esc(row['represented_duration_hours'])}</td>"
        f"<td>{esc(row['raw_cer'])} -> {esc(row['deepfilter_cer'])}</td>"
        f"<td>{esc(row['raw_bucket'])} -> {esc(row['deepfilter_bucket'])}</td>"
        f"<td>{esc(row['noise_floor_delta_db'])}</td>"
        f"<td><audio controls preload=\"none\" src=\"{esc(row['raw_audio'])}\"></audio></td>"
        f"<td><audio controls preload=\"none\" src=\"{esc(row['deepfilter_audio'])}\"></audio></td>"
        f"<td>{esc(row['deepfilter_reasons'])}</td>"
        f"<td>{esc(row['text'])}</td>"
        "</tr>"
        for row in rows
    )
    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>DeepFilter Stable Review</title>
  <style>
    body {{ margin:0; font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:#17212b; background:#f6f7f9; }}
    header {{ padding:14px 18px; background:#fff; border-bottom:1px solid #d4dbe3; }}
    main {{ max-width:1320px; margin:0 auto; padding:18px; }}
    h1 {{ margin:0; font-size:20px; }}
    table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid #d4dbe3; }}
    th, td {{ border-bottom:1px solid #d4dbe3; padding:8px; text-align:left; vertical-align:top; }}
    th {{ background:#eef2f6; }}
    audio {{ width:220px; max-width:100%; }}
    .metrics {{ display:grid; grid-template-columns:repeat(4,minmax(120px,1fr)); gap:10px; margin:14px 0; }}
    .metric {{ background:#fff; border:1px solid #d4dbe3; border-radius:6px; padding:10px; }}
    .metric b {{ display:block; font-size:19px; }}
  </style>
</head>
<body>
<header><h1>DeepFilter Stable Review</h1><div>Generated {esc(summary['generated_at'])}</div></header>
<main>
  <section class="metrics">
    <div class="metric"><b>{summary['rows']}</b><span>ASR-stable rows</span></div>
    <div class="metric"><b>{summary['represented_hours']}h</b><span>represented exposure</span></div>
    <div class="metric"><b>{summary['excluded_rows']}</b><span>raw-better/excluded rows</span></div>
    <div class="metric"><b>{summary['counted_clean_hours']}h</b><span>counted clean hours</span></div>
  </section>
  <p>{esc(summary['policy'])}</p>
  <table>
    <thead><tr><th>Rank</th><th>ID</th><th>h</th><th>CER</th><th>ASR bucket</th><th>Noise floor delta</th><th>Raw</th><th>DeepFilter</th><th>Notes</th><th>Text</th></tr></thead>
    <tbody>{row_html}</tbody>
  </table>
</main>
</body>
</html>
"""
    args.out_html.write_text(html_text, encoding="utf-8")
    md = [
        "# DeepFilter stable review packet",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}** / **{summary['represented_hours']}h**. Excluded raw-better rows: **{summary['excluded_rows']}** / **{summary['excluded_hours']}h**. Missing audio: **{summary['missing_audio_files']}**. Counted clean hours: **{summary['counted_clean_hours']}h**.",
        "",
        *table(
            ["Rank", "ID", "h", "CER raw->DF", "ASR raw->DF", "Noise floor delta", "Status"],
            [
                [
                    row["queue_rank"],
                    row["source_id"],
                    row["represented_duration_hours"],
                    f"{row['raw_cer']}->{row['deepfilter_cer']}",
                    f"{row['raw_bucket']}->{row['deepfilter_bucket']}",
                    row["noise_floor_delta_db"],
                    row["review_status"],
                ]
                for row in rows
            ],
        ),
        "",
        f"Review HTML: `{args.out_html}`",
        f"Review sheet: `{args.out_tsv}`",
        "",
        "Policy: " + summary["policy"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_html)
    print(args.out_md)


if __name__ == "__main__":
    main()
