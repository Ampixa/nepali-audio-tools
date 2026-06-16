#!/usr/bin/env python3
"""Write the current TTS listening-review runbook from catalog state."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.json"
DEFAULT_REVIEW_UI = CATALOG / "tts_listening_master_review_20260613.json"
DEFAULT_AUDIO_BUNDLE = CATALOG / "tts_listening_master_audio_20260613" / "audio_bundle_summary.json"
DEFAULT_RISK = CATALOG / "tts_listening_review_risk_summary_20260613.json"
DEFAULT_PATH = CATALOG / "clean_audio_1000h_path_20260613.json"
DEFAULT_CANDIDATE_POOL = CATALOG / "tts_candidate_pool_rollup_20260613.json"
DEFAULT_AUDIO_UNIQUE_BUILD = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_AUDIO_UNIQUE_AUDIT = CATALOG / "k2_tts_audio_unique_manifest_audit_20260613.json"
DEFAULT_AUDIO_UNIQUE_ALIGNMENT = CATALOG / "tts_listening_master_audio_unique_alignment_20260613.json"
DEFAULT_AUDIO_UNIQUE_REPAIR = CATALOG / "tts_listening_master_audio_unique_repair_20260613.json"
DEFAULT_OUT = CATALOG / "tts_listening_review_runbook_20260613.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--review-ui", type=Path, default=DEFAULT_REVIEW_UI)
    parser.add_argument("--audio-bundle", type=Path, default=DEFAULT_AUDIO_BUNDLE)
    parser.add_argument("--risk-summary", type=Path, default=DEFAULT_RISK)
    parser.add_argument("--path-summary", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--candidate-pool", type=Path, default=DEFAULT_CANDIDATE_POOL)
    parser.add_argument("--audio-unique-build", type=Path, default=DEFAULT_AUDIO_UNIQUE_BUILD)
    parser.add_argument("--audio-unique-audit", type=Path, default=DEFAULT_AUDIO_UNIQUE_AUDIT)
    parser.add_argument("--audio-unique-alignment", type=Path, default=DEFAULT_AUDIO_UNIQUE_ALIGNMENT)
    parser.add_argument("--audio-unique-repair", type=Path, default=DEFAULT_AUDIO_UNIQUE_REPAIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    master = read_json(args.master)
    review_ui = read_json(args.review_ui)
    audio_bundle = read_json(args.audio_bundle)
    risk = read_json(args.risk_summary)
    path_summary = read_json(args.path_summary)
    candidate_pool = read_json(args.candidate_pool)
    audio_unique_build = read_json(args.audio_unique_build)
    audio_unique_audit = read_json(args.audio_unique_audit)
    audio_unique_alignment = read_json(args.audio_unique_alignment)
    audio_unique_repair = read_json(args.audio_unique_repair)

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    master_tsv = master["out_tsv"]
    exported_tsv = Path(master_tsv).with_name(review_ui["export_filename"])

    lines: list[str] = [
        "# TTS listening review runbook",
        "",
        f"Generated: {generated_at}",
        "",
        "## Purpose",
        "",
        "This is the current blocking gate for promoting verified TTS silver pairs into final TTS-base-ready clean audio. The machine gates and prefinal audio package have already passed for the listed lanes; final acceptance still needs human listening labels plus explicit final promotion/acceptance closure.",
        "",
        "## Current state",
        "",
        *table(
            ["Item", "Value"],
            [
                ["verified TTS silver manifest hours", candidate_pool["verified_tts_silver_hours"]],
                ["verified TTS silver manifest rows", candidate_pool["verified_tts_silver_rows"]],
                ["audio-unique TTS silver hours", audio_unique_audit["duration_hours"]],
                ["audio-unique TTS silver rows", audio_unique_audit["manifest_rows"]],
                ["exact duplicate drop rows", audio_unique_build["dropped_rows"]],
                ["exact duplicate drop hours", audio_unique_build["dropped_hours"]],
                ["listening/audio-unique alignment", audio_unique_alignment["status"]],
                ["audio-unique aligned review rows", audio_unique_alignment["valid_master_rows_against_audio_unique"]],
                ["audio-unique stale review rows", audio_unique_alignment["stale_master_rows"]],
                ["final TTS-base-ready hours", candidate_pool["final_tts_base_ready_hours"]],
                ["master review rows", master["master_review_rows"]],
                ["unlabeled review rows", master["master_unlabeled_rows"]],
                ["flagged triage rows", risk["overall"]["flagged_rows"]],
                ["top risk TSV rows", risk["top_n"]],
                ["checked local WAV files", audio_bundle["checked_audio_files"]],
                ["missing local WAV files", audio_bundle["missing_audio_files"]],
                ["mismatched local WAV files", audio_bundle["mismatched_audio_files"]],
                ["accepted ASR hours", path_summary["accepted_asr_hours"]],
                ["gap after silver if accepted", path_summary["gap_after_verified_tts_silver_if_accepted_hours"]],
                ["gap after audio-unique silver if accepted", path_summary["gap_after_audio_unique_tts_silver_if_accepted_hours"]],
                ["guarded candidate hours", path_summary["guarded_candidate_hours"]],
                ["guarded yield needed after silver", path_summary["guarded_candidate_yield_needed_after_silver"]],
                [
                    "guarded yield needed after audio-unique silver",
                    path_summary["guarded_candidate_yield_needed_after_audio_unique_silver"],
                ],
            ],
        ),
        "",
        "## Review lanes",
        "",
        *table(
            ["Priority", "Lane", "Silver hours", "Rows", "Review rows", "Unlabeled", "Source sheet"],
            [
                [
                    row["priority"],
                    row["lane"],
                    row["verified_silver_hours"],
                    row["verified_silver_rows"],
                    row["review_rows"],
                    row["unlabeled_rows"],
                    row["review_sheet"],
                ]
                for row in master["lanes"]
            ],
        ),
        "",
        "## Files to use",
        "",
        f"- Review UI: `{review_ui['html']}`",
        f"- Master queue: `{master_tsv}`",
        f"- Audio bundle: `{audio_bundle['bundle_dir']}`",
        f"- Audio manifest: `{audio_bundle['manifest']}`",
        f"- Risk-first review TSV: `{risk['top_rows_tsv']}`",
        f"- Audio-unique manifest build: `{args.audio_unique_build}`",
        f"- Audio-unique manifest audit: `{args.audio_unique_audit}`",
        f"- Listening/audio-unique alignment: `{args.audio_unique_alignment}`",
        f"- Listening/audio-unique repair: `{args.audio_unique_repair}`",
        f"- Expected exported TSV from UI: `{exported_tsv}`",
        "",
        "## Risk-first pass",
        "",
        "Use the risk-first TSV to listen to the highest-risk samples early. This triage uses existing music/noise/speech/SNR/duration/peak signals only; it is not an acceptance decision.",
        "",
        *table(
            ["Lane", "Flagged", "High music", "High noise", "Low speech", "Missing SNR", "P90 risk"],
            [
                [
                    row["lane"],
                    row["flagged_rows"],
                    row["high_music_rows"],
                    row["high_noise_rows"],
                    row["low_speech_rows"],
                    row["missing_snr_rows"],
                    row["risk_score_p90"],
                ]
                for row in risk["lanes"]
            ],
        ),
        "",
        "## Label fields",
        "",
        "- `label_audio_clean`: pass only if the clip is clean enough for TTS base: no music bed, strong noise, clipping, bad decode, abrupt corruption, or distracting overlap.",
        "- `label_text_match`: pass only if the transcript matches what is spoken closely enough for TTS base. Generated captions are stable artifacts, but can still have ASR-style word errors.",
        "- `label_single_speaker`: pass only if the clip is effectively one speaker for the segment.",
        "- `notes`: record concrete issues, especially music, overlap, wrong caption, language mismatch, decode glitch, or uncertain review.",
        "",
        f"Acceptance rule: {master['acceptance_rule']}",
        "",
        "## Commands after labeling",
        "",
        "First run a dry sync from the exported TSV:",
        "",
        "```bash",
        f"python3 audio_cleaning/scripts/sync_tts_master_labels_to_source_sheets.py --master {exported_tsv}",
        "```",
        "",
        "If the dry-run summary is sane, write labels back to the six source review sheets:",
        "",
        "```bash",
        f"python3 audio_cleaning/scripts/sync_tts_master_labels_to_source_sheets.py --master {exported_tsv} --write",
        "```",
        "",
        "Then refresh all generated accounting and validation artifacts:",
        "",
        "```bash",
        "python3 audio_cleaning/scripts/refresh_clean_audio_reports.py",
        "```",
        "",
        "## Decision rule after refresh",
        "",
        "- If all lane labels pass and final promotion/acceptance is closed, use the audited audio-unique staging pool, `190.11765h`, for promotion into accepted clean-base accounting.",
        "- The pre-drop manifest pool is `190.390228h`; it is not the promotion number because exact PCM dedupe removed `0.272578h` across `130` rows.",
        "- If audio-unique promotion happens, the remaining gap to 1000h is `51.67885h`.",
        "- If still short after accepted silver, use the guarded `114.5277h` candidate pool only after explicit approval; the remote runner is intentionally guarded by `ACK_LISTENING_REVIEW=1`.",
        "",
        "## Current holes",
        "",
        "- Human labels are still open for final acceptance: `480/480` base listening rows plus `160/160` supplemental QC-risk rows.",
        "- Machine gates do not fully prove absence of low-level music, overlap, decode artifacts, or generated-caption word errors.",
        "- Exact PCM dedupe is closed for current staged TTS silver, and the listening queue is aligned to the audio-unique manifests; perceptual near-duplicates remain a residual risk.",
        f"- The audio-unique replacement repair artifact is `{audio_unique_repair['status']}` for master row `{audio_unique_repair['master_review_id']}`.",
        "- Public/OpenSLR/GitHub leads remain `0h` counted until license, dedupe, listening, and packaging pass.",
        "",
    ]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
