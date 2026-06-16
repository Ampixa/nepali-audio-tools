#!/usr/bin/env python3
"""Build a focused review packet for noisereduce rows that improved ASR."""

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
DEFAULT_ASR_SUMMARY_TSV = CATALOG / "stop_go_noisereduce_asr_comparison_summary_20260614.tsv"
DEFAULT_PROBE_TSV = CATALOG / "stop_go_noisereduce_probe_summary_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "stop_go_enhanced_candidate_review_packet_20260614"
DEFAULT_OUT_JSON = CATALOG / "stop_go_enhanced_candidate_review_packet_20260614.json"
DEFAULT_OUT_TSV = DEFAULT_OUT_DIR / "review_sheet.tsv"
DEFAULT_OUT_HTML = DEFAULT_OUT_DIR / "review.html"
DEFAULT_OUT_MD = CATALOG / "stop_go_enhanced_candidate_review_packet_20260614.md"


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


def href(path: str | Path) -> str:
    return Path(path).resolve().as_uri()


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

    asr_rows = [row for row in read_tsv(args.asr_summary_tsv) if row.get("decision") == "enhanced_asr_better"]
    probe_by_id = {row["id"]: row for row in read_tsv(args.probe_tsv)}
    audio_dir = args.out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    missing_audio = 0
    for row in sorted(asr_rows, key=lambda r: int(r.get("queue_rank") or 0)):
        source_id = row["source_id"]
        probe = probe_by_id.get(source_id, {})
        source_audio = Path(probe.get("source_audio_file") or "")
        enhanced_source = Path(args.probe_tsv).parent / "stop_go_promising_enhancement_k2_outputs_20260614" / str(
            probe.get("enhanced_audio_file") or ""
        )
        raw_out = audio_dir / f"{int(row['queue_rank']):04d}_{source_id}__raw.wav"
        enhanced_out = audio_dir / f"{int(row['queue_rank']):04d}_{source_id}__noisereduce.wav"
        raw_exists = source_audio.exists()
        enhanced_exists = enhanced_source.exists()
        if raw_exists:
            shutil.copy2(source_audio, raw_out)
        if enhanced_exists:
            shutil.copy2(enhanced_source, enhanced_out)
        missing_audio += int(not raw_exists) + int(not enhanced_exists)
        review_status = "ready_enhanced_candidate_review_not_acceptance"
        if row.get("noisereduce_bucket") == "machine_fail_text_mismatch":
            review_status = "enhanced_still_text_fail_review_low_priority_not_acceptance"
        out = {
            "source_id": source_id,
            "queue_rank": row.get("queue_rank", ""),
            "risk_bucket": row.get("risk_bucket", ""),
            "represented_duration_hours": row.get("represented_duration_hours", ""),
            "raw_cer": row.get("raw_cer", ""),
            "noisereduce_cer": row.get("noisereduce_cer", ""),
            "cer_delta_noisereduce_minus_raw": row.get("cer_delta_noisereduce_minus_raw", ""),
            "raw_bucket": row.get("raw_bucket", ""),
            "noisereduce_bucket": row.get("noisereduce_bucket", ""),
            "noisereduce_classification": probe.get("noisereduce_classification", ""),
            "noisereduce_reasons": probe.get("noisereduce_reasons", ""),
            "secondary_noise_flags": probe.get("secondary_noise_flags", ""),
            "noise_floor_delta_db": probe.get("noise_floor_delta_db", ""),
            "rms_delta_db": probe.get("rms_delta_db", ""),
            "silence_delta": probe.get("silence_delta", ""),
            "raw_audio": rel(raw_out, args.out_dir) if raw_exists else "",
            "noisereduce_audio": rel(enhanced_out, args.out_dir) if enhanced_exists else "",
            "source_audio_file": str(source_audio),
            "enhanced_source_audio_file": str(enhanced_source),
            "text": row.get("text", ""),
            "raw_asr_text": row.get("raw_asr_text", ""),
            "noisereduce_asr_text": row.get("noisereduce_asr_text", ""),
            "review_status": review_status,
            "review_instruction": "Listen raw and noisereduce side by side; keep enhanced only if background noise is lower, speech timbre is not damaged, single speaker remains clear, and transcript still matches.",
        }
        rows.append(out)

    fields = [
        "source_id",
        "queue_rank",
        "risk_bucket",
        "represented_duration_hours",
        "raw_cer",
        "noisereduce_cer",
        "cer_delta_noisereduce_minus_raw",
        "raw_bucket",
        "noisereduce_bucket",
        "noisereduce_classification",
        "noisereduce_reasons",
        "secondary_noise_flags",
        "noise_floor_delta_db",
        "rms_delta_db",
        "silence_delta",
        "raw_audio",
        "noisereduce_audio",
        "source_audio_file",
        "enhanced_source_audio_file",
        "text",
        "raw_asr_text",
        "noisereduce_asr_text",
        "review_status",
        "review_instruction",
    ]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    total_hours = h(sum(fnum(row["represented_duration_hours"]) for row in rows))
    review_ready_rows = sum(row["review_status"] == "ready_enhanced_candidate_review_not_acceptance" for row in rows)
    review_ready_hours = h(
        sum(fnum(row["represented_duration_hours"]) for row in rows if row["review_status"] == "ready_enhanced_candidate_review_not_acceptance")
    )
    still_fail_rows = len(rows) - review_ready_rows
    still_fail_hours = h(total_hours - review_ready_hours)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_enhanced_candidate_review_not_acceptance",
        "rows": len(rows),
        "represented_hours": total_hours,
        "review_ready_rows": review_ready_rows,
        "review_ready_hours": review_ready_hours,
        "enhanced_still_text_fail_rows": still_fail_rows,
        "enhanced_still_text_fail_hours": still_fail_hours,
        "missing_audio_files": missing_audio,
        "review_sheet": str(args.out_tsv),
        "review_html": str(args.out_html),
        "audio_dir": str(audio_dir),
        "counted_clean_hours": 0.0,
        "policy": "This packet is a focused human review surface for enhanced audio candidates. ASR improvement is text-match evidence only; no row is accepted for TTS-base until audio-clean, artifact, speaker, and final acceptance gates pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    row_html = "\n".join(
        "<tr>"
        f"<td>{esc(row['queue_rank'])}</td>"
        f"<td>{esc(row['source_id'])}</td>"
        f"<td>{esc(row['represented_duration_hours'])}</td>"
        f"<td>{esc(row['raw_cer'])} -> {esc(row['noisereduce_cer'])}</td>"
        f"<td>{esc(row['raw_bucket'])} -> {esc(row['noisereduce_bucket'])}</td>"
        f"<td><audio controls preload=\"none\" src=\"{esc(row['raw_audio'])}\"></audio></td>"
        f"<td><audio controls preload=\"none\" src=\"{esc(row['noisereduce_audio'])}\"></audio></td>"
        f"<td>{esc(row['noisereduce_reasons'])}</td>"
        f"<td>{esc(row['text'])}</td>"
        "</tr>"
        for row in rows
    )
    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Enhanced Candidate Review</title>
  <style>
    body {{ margin:0; font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:#17212b; background:#f6f7f9; }}
    header {{ padding:14px 18px; background:#fff; border-bottom:1px solid #d4dbe3; }}
    main {{ max-width:1280px; margin:0 auto; padding:18px; }}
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
<header><h1>Enhanced Candidate Review</h1><div>Generated {esc(summary['generated_at'])}</div></header>
<main>
  <section class="metrics">
    <div class="metric"><b>{summary['rows']}</b><span>enhanced-ASR-better rows</span></div>
    <div class="metric"><b>{summary['represented_hours']}h</b><span>represented exposure</span></div>
    <div class="metric"><b>{summary['review_ready_rows']}</b><span>moved fail to uncertain</span></div>
    <div class="metric"><b>{summary['counted_clean_hours']}h</b><span>counted clean hours</span></div>
  </section>
  <p>{esc(summary['policy'])}</p>
  <table>
    <thead><tr><th>Rank</th><th>ID</th><th>h</th><th>CER</th><th>ASR bucket</th><th>Raw</th><th>Noisereduce</th><th>Artifact notes</th><th>Text</th></tr></thead>
    <tbody>{row_html}</tbody>
  </table>
</main>
</body>
</html>
"""
    args.out_html.write_text(html_text, encoding="utf-8")
    md = [
        "# Stop/go enhanced candidate review packet",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}** / **{summary['represented_hours']}h**. Ready side-by-side review: **{summary['review_ready_rows']}** rows / **{summary['review_ready_hours']}h**. Enhanced still text-fail: **{summary['enhanced_still_text_fail_rows']}** rows / **{summary['enhanced_still_text_fail_hours']}h**. Counted clean hours: **{summary['counted_clean_hours']}h**.",
        "",
        *table(
            ["Rank", "ID", "h", "CER raw->enh", "ASR raw->enh", "Status"],
            [
                [
                    row["queue_rank"],
                    row["source_id"],
                    row["represented_duration_hours"],
                    f"{row['raw_cer']}->{row['noisereduce_cer']}",
                    f"{row['raw_bucket']}->{row['noisereduce_bucket']}",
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
