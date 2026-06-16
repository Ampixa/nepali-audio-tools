#!/usr/bin/env python3
"""Write a combined enhanced-audio review index for the single-human workflow."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_NOISEREDUCE_PACKET = CATALOG / "stop_go_enhanced_candidate_review_packet_20260614.json"
DEFAULT_DEEPFILTER_PACKET = CATALOG / "deepfilter_stable_review_packet_allflagged_20260615.json"
DEFAULT_OUT_JSON = CATALOG / "enhanced_audio_review_index_20260615.json"
DEFAULT_OUT_MD = CATALOG / "enhanced_audio_review_index_20260615.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def h(value: Any) -> float:
    return round(float(value or 0.0), 6)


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
    parser.add_argument("--noisereduce-packet", type=Path, default=DEFAULT_NOISEREDUCE_PACKET)
    parser.add_argument("--deepfilter-packet", type=Path, default=DEFAULT_DEEPFILTER_PACKET)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    noisereduce = read_json(args.noisereduce_packet)
    deepfilter = read_json(args.deepfilter_packet)
    rows = [
        {
            "lane": "noisereduce_fastconformer_improved",
            "status": noisereduce["status"],
            "rows": noisereduce["rows"],
            "represented_hours": noisereduce["represented_hours"],
            "primary_review_rows": noisereduce["review_ready_rows"],
            "primary_review_hours": noisereduce["review_ready_hours"],
            "excluded_or_low_priority_rows": noisereduce["enhanced_still_text_fail_rows"],
            "excluded_or_low_priority_hours": noisereduce["enhanced_still_text_fail_hours"],
            "missing_audio_files": noisereduce["missing_audio_files"],
            "counted_clean_hours": noisereduce["counted_clean_hours"],
            "review_html": noisereduce["review_html"],
            "review_sheet": noisereduce["review_sheet"],
            "operator_use": "Use where noisereduce improved FastConformer text agreement; still listen for denoise artifacts, speaker consistency, and TTS suitability.",
        },
        {
            "lane": "deepfilter_fastconformer_stable",
            "status": deepfilter["status"],
            "rows": deepfilter["rows"],
            "represented_hours": deepfilter["represented_hours"],
            "primary_review_rows": deepfilter["rows"],
            "primary_review_hours": deepfilter["represented_hours"],
            "excluded_or_low_priority_rows": deepfilter["excluded_rows"],
            "excluded_or_low_priority_hours": deepfilter["excluded_hours"],
            "missing_audio_files": deepfilter["missing_audio_files"],
            "counted_clean_hours": deepfilter["counted_clean_hours"],
            "review_html": deepfilter["review_html"],
            "review_sheet": deepfilter["review_sheet"],
            "operator_use": "Use where DeepFilter kept FastConformer text agreement stable; raw-better rows are excluded from this review packet.",
        },
    ]
    total_primary_rows = sum(int(row["primary_review_rows"]) for row in rows)
    total_primary_hours = h(sum(float(row["primary_review_hours"]) for row in rows))
    total_rows = sum(int(row["rows"]) for row in rows)
    total_hours = h(sum(float(row["represented_hours"]) for row in rows))
    missing_audio_files = sum(int(row["missing_audio_files"]) for row in rows)
    counted_clean_hours = h(sum(float(row["counted_clean_hours"]) for row in rows))

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_enhanced_audio_review_index_not_acceptance",
        "lanes": len(rows),
        "rows": rows,
        "total_candidate_rows": total_rows,
        "total_candidate_hours": total_hours,
        "total_primary_review_rows": total_primary_rows,
        "total_primary_review_hours": total_primary_hours,
        "missing_audio_files": missing_audio_files,
        "counted_clean_hours": counted_clean_hours,
        "policy": "Enhanced audio review is side-by-side evidence only. It may reduce background-noise review scatter, but it does not accept audio, replace raw audio, or add TTS-base hours without explicit audio-clean, artifact, single-speaker, speaker-suitability, export, and final promotion gates.",
        "operator_order": [
            "Use the main stop/go review for required labels.",
            "When a row appears in an enhanced lane, open the lane review HTML and compare raw versus enhanced audio.",
            "Keep raw as default unless enhanced audio is explicitly judged cleaner and artifact-safe.",
            "Do not count any enhanced lane hours until the normal export and final acceptance path records that decision.",
        ],
        "source_artifacts": {
            "noisereduce_packet": str(args.noisereduce_packet),
            "deepfilter_packet": str(args.deepfilter_packet),
        },
        "out_md": str(args.out_md),
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Enhanced audio review index",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        (
            f"Status: **{summary['status']}**. Primary side-by-side review: "
            f"**{total_primary_rows}** rows / **{total_primary_hours}h**. Candidate exposure: "
            f"**{total_rows}** rows / **{total_hours}h**. Missing audio: **{missing_audio_files}**. "
            f"Counted clean hours: **{counted_clean_hours}h**."
        ),
        "",
        *line_table(
            [
                "Lane",
                "Status",
                "Candidates",
                "Primary review",
                "Excluded/low priority",
                "Missing audio",
                "Counted",
                "Review HTML",
            ],
            [
                [
                    row["lane"],
                    row["status"],
                    f"{row['rows']} / {row['represented_hours']}h",
                    f"{row['primary_review_rows']} / {row['primary_review_hours']}h",
                    f"{row['excluded_or_low_priority_rows']} / {row['excluded_or_low_priority_hours']}h",
                    row["missing_audio_files"],
                    f"{row['counted_clean_hours']}h",
                    row["review_html"],
                ]
                for row in rows
            ],
        ),
        "",
        "## Operator Rules",
        "",
        *[f"- {item}" for item in summary["operator_order"]],
        "",
        "Policy: " + summary["policy"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
