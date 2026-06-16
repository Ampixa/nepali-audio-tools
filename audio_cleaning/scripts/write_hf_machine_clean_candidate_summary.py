#!/usr/bin/env python3
"""Summarize machine-clean HF candidate hours from k2 audio-quality audits."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_JSON = CATALOG / "hf_machine_clean_candidate_summary_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_machine_clean_candidate_summary_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "hf_machine_clean_candidate_summary_20260614.md"
DEFAULT_UNIQUE_AUDIO_AUDIT = CATALOG / "hf_machine_clean_unique_audio_audit_20260614.json"
DEFAULT_CROSS_SOURCE_AUDIO_UNIQUE = CATALOG / "hf_machine_clean_cross_source_audio_unique_20260614.json"

SOURCES = [
    {
        "repo_id": "shunyalabs/nepali-speech-dataset",
        "audio_quality": CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_audio_quality_20260614.tsv",
        "candidate": CATALOG / "hf_shunyalabs_nepali_speech_dataset_candidate_audit_20260614.json",
        "cross_pcm": CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_cross_corpus_pcm_dedupe_20260614.json",
        "review_pack": CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_qc_risk_listening_pack_20260614" / "review_pack_summary.json",
        "label_summary": CATALOG / "k2_hf_shunyalabs_nepali_speech_dataset_qc_risk_listening_pack_20260614" / "listening_label_summary.json",
    },
    {
        "repo_id": "Bijay13/nepali-podcast-code-switch-asr-dataset",
        "audio_quality": CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_audio_quality_20260614.tsv",
        "candidate": CATALOG / "hf_bijay13_nepali_podcast_code_switch_candidate_full_20260614.json",
        "cross_pcm": CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_cross_corpus_pcm_dedupe_20260614.json",
        "review_pack": CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_qc_risk_listening_pack_20260614" / "review_pack_summary.json",
        "label_summary": CATALOG / "k2_hf_bijay13_nepali_podcast_code_switch_qc_risk_listening_pack_20260614" / "listening_label_summary.json",
    },
    {
        "repo_id": "pujanpaudel/nepali_speech_to_text",
        "audio_quality": CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_audio_quality_20260614.tsv",
        "candidate": CATALOG / "hf_pujanpaudel_nepali_speech_to_text_candidate_audit_20260614.json",
        "cross_pcm": CATALOG / "k2_hf_pujanpaudel_nepali_speech_to_text_cross_corpus_pcm_dedupe_20260614.json",
        "review_pack": None,
        "label_summary": None,
    },
    {
        "repo_id": "amitpant7/nepali-speech-to-text",
        "audio_quality": CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_audio_quality_20260614.tsv",
        "candidate": CATALOG / "hf_amitpant7_nepali_speech_to_text_candidate_audit_20260614.json",
        "cross_pcm": CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_cross_corpus_pcm_dedupe_20260614.json",
        "review_pack": CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_listening_pack_20260614" / "review_pack_summary.json",
        "label_summary": CATALOG / "k2_hf_amitpant7_nepali_speech_to_text_listening_pack_20260614" / "listening_label_summary.json",
    },
    {
        "repo_id": "kshitizzzzzzz/Nepali_ASR_Data",
        "audio_quality": CATALOG / "k2_hf_kshitiz_nepali_asr_data_audio_quality_20260614.tsv",
        "candidate": CATALOG / "hf_kshitiz_nepali_asr_data_candidate_audit_20260614.json",
        "cross_pcm": CATALOG / "k2_hf_kshitiz_nepali_asr_data_cross_corpus_pcm_dedupe_20260614.json",
        "review_pack": CATALOG / "k2_hf_kshitiz_nepali_asr_data_qc_risk_listening_pack_20260614" / "review_pack_summary.json",
        "label_summary": CATALOG / "k2_hf_kshitiz_nepali_asr_data_qc_risk_listening_pack_20260614" / "listening_label_summary.json",
    },
    {
        "repo_id": "biplov-thapa/nepali-tts-streamable",
        "audio_quality": CATALOG / "k2_hf_biplov_nepali_tts_streamable_audio_quality_20260614.tsv",
        "candidate": CATALOG / "hf_biplov_nepali_tts_streamable_candidate_audit_20260614.json",
        "cross_pcm": CATALOG / "k2_hf_biplov_nepali_tts_streamable_cross_corpus_pcm_dedupe_20260614.json",
        "review_pack": CATALOG / "k2_hf_biplov_nepali_tts_streamable_listening_pack_20260614" / "review_pack_summary.json",
        "label_summary": CATALOG / "k2_hf_biplov_nepali_tts_streamable_listening_pack_20260614" / "listening_label_summary.json",
    },
]


def read_json(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def read_all_quality_row(path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    with path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    for row in rows:
        if row.get("lane") == "ALL":
            return row
    return rows[0] if rows else {}


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: str(row.get(field, "")) for field in fields})


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def fnum(row: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(row.get(key, default) or default)
    except (TypeError, ValueError):
        return default


def inum(row: dict[str, Any], key: str, default: int = 0) -> int:
    try:
        return int(float(row.get(key, default) or default))
    except (TypeError, ValueError):
        return default


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--unique-audio-audit", type=Path, default=DEFAULT_UNIQUE_AUDIO_AUDIT)
    parser.add_argument("--cross-source-audio-unique", type=Path, default=DEFAULT_CROSS_SOURCE_AUDIO_UNIQUE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    unique_audio_audit = read_json(args.unique_audio_audit)
    cross_source_audio_unique = read_json(args.cross_source_audio_unique)
    unique_by_repo = {row["repo_id"]: row for row in unique_audio_audit.get("rows", [])}
    rows: list[dict[str, Any]] = []
    for source in SOURCES:
        quality = read_all_quality_row(source["audio_quality"])
        candidate = read_json(source["candidate"])
        cross_pcm = read_json(source["cross_pcm"])
        review_pack = read_json(source["review_pack"])
        label_summary = read_json(source["label_summary"])

        duration_hours = round(fnum(quality, "duration_hours"), 6)
        risk_hours = round(fnum(quality, "risk_hours"), 6)
        machine_nonrisk_hours = round(max(duration_hours - risk_hours, 0.0), 6)
        effective_candidate_hours = round(
            float(
                candidate.get("effective_candidate_hours")
                or candidate.get("effective_unique_audio_hours")
                or 0.0
            ),
            6,
        )
        effective_machine_nonrisk_hours = round(
            min(machine_nonrisk_hours, effective_candidate_hours) if quality else 0.0,
            6,
        )
        machine_nonrisk_rows = max(inum(quality, "audited_rows") - inum(quality, "risk_rows"), 0)
        blockers = list(candidate.get("blocking_gates") or [])
        if not quality:
            blockers = [*blockers, "machine_audio_quality_audit_missing"]
        unique_row = unique_by_repo.get(source["repo_id"], {})

        rows.append(
            {
                "repo_id": source["repo_id"],
                "candidate_status": candidate.get("status", "missing_candidate_audit"),
                "audio_quality_status": "missing_audio_quality_audit" if not quality else "risk_rows_found",
                "cross_pcm_status": cross_pcm.get("status", "missing_cross_pcm_audit"),
                "manifest_rows": inum(quality, "manifest_rows"),
                "audited_rows": inum(quality, "audited_rows"),
                "duration_hours": duration_hours,
                "risk_rows": inum(quality, "risk_rows"),
                "risk_hours": risk_hours,
                "risk_row_pct": round(fnum(quality, "risk_row_pct"), 6),
                "machine_nonrisk_rows": machine_nonrisk_rows,
                "machine_nonrisk_hours": machine_nonrisk_hours,
                "effective_candidate_hours": effective_candidate_hours,
                "effective_machine_nonrisk_hours": effective_machine_nonrisk_hours,
                "unique_audio_hours": unique_row.get("unique_audio_hours", 0.0),
                "unique_machine_nonrisk_hours": unique_row.get("unique_nonrisk_hours", 0.0),
                "unique_machine_risk_hours": unique_row.get("unique_risk_hours", 0.0),
                "unique_machine_nonrisk_hashes": unique_row.get("unique_nonrisk_hashes", 0),
                "unique_audio_audit_delta_hours": unique_row.get("unique_audio_hours_delta", ""),
                "sample_rate_bad_rows": inum(quality, "sample_rate_bad_rows"),
                "clipping_risk_rows": inum(quality, "clipping_risk_rows"),
                "high_near_silence_rows": inum(quality, "high_near_silence_rows"),
                "very_quiet_rows": inum(quality, "very_quiet_rows"),
                "very_loud_rows": inum(quality, "very_loud_rows"),
                "missing_audio_files": inum(quality, "missing_audio_files"),
                "decode_error_rows": inum(quality, "decode_error_rows"),
                "cross_pcm_overlap_rows": cross_pcm.get("overlap_source_rows", ""),
                "cross_pcm_overlap_hours": cross_pcm.get("overlap_source_duration_hours", ""),
                "review_pack_status": review_pack.get("status", ""),
                "review_pack_rows": review_pack.get("sample_rows", ""),
                "unlabeled_rows": label_summary.get("unlabeled_rows", ""),
                "counted_clean_hours": candidate.get("counted_clean_hours", 0.0),
                "blocking_gates": ",".join(blockers),
                "audio_quality_artifact": str(source["audio_quality"] or ""),
                "candidate_artifact": str(source["candidate"]),
                "cross_pcm_artifact": str(source["cross_pcm"]),
                "unique_audio_audit_artifact": str(args.unique_audio_audit),
            }
        )

    rows.sort(key=lambda row: (-float(row["unique_machine_nonrisk_hours"]), row["repo_id"].lower()))
    totals = {
        "source_rows": len(rows),
        "audio_quality_audited_sources": sum(1 for row in rows if row["audio_quality_status"] != "missing_audio_quality_audit"),
        "unique_audio_audit_status": unique_audio_audit.get("status", ""),
        "gross_duration_hours": round(sum(float(row["duration_hours"]) for row in rows), 6),
        "gross_machine_nonrisk_hours": round(sum(float(row["machine_nonrisk_hours"]) for row in rows), 6),
        "effective_candidate_hours": round(sum(float(row["effective_candidate_hours"]) for row in rows), 6),
        "effective_machine_nonrisk_hours": round(sum(float(row["effective_machine_nonrisk_hours"]) for row in rows), 6),
        "unique_audio_hours": round(sum(float(row["unique_audio_hours"]) for row in rows), 6),
        "unique_machine_nonrisk_hours": round(sum(float(row["unique_machine_nonrisk_hours"]) for row in rows), 6),
        "unique_machine_risk_hours": round(sum(float(row["unique_machine_risk_hours"]) for row in rows), 6),
        "unique_machine_nonrisk_hashes": sum(int(row["unique_machine_nonrisk_hashes"] or 0) for row in rows),
        "counted_clean_hours": round(sum(float(row["counted_clean_hours"] or 0.0) for row in rows), 6),
        "missing_audio_files": sum(int(row["missing_audio_files"]) for row in rows),
        "decode_error_rows": sum(int(row["decode_error_rows"]) for row in rows),
        "cross_pcm_overlap_rows": sum(int(row["cross_pcm_overlap_rows"] or 0) for row in rows),
        "cross_source_audio_unique_status": cross_source_audio_unique.get("status", ""),
        "cross_source_audio_unique_input_rows": cross_source_audio_unique.get("input_rows", 0),
        "cross_source_audio_unique_input_hours": cross_source_audio_unique.get("input_hours", 0.0),
        "cross_source_audio_unique_selected_rows": cross_source_audio_unique.get("selected_rows", 0),
        "cross_source_audio_unique_selected_hours": cross_source_audio_unique.get("selected_hours", 0.0),
        "cross_source_audio_unique_dropped_duplicate_rows": cross_source_audio_unique.get("dropped_duplicate_rows", 0),
        "cross_source_audio_unique_dropped_duplicate_hours": cross_source_audio_unique.get("dropped_duplicate_hours", 0.0),
        "cross_source_audio_unique_artifact": str(args.cross_source_audio_unique),
    }

    fields = [
        "repo_id",
        "candidate_status",
        "audio_quality_status",
        "cross_pcm_status",
        "duration_hours",
        "risk_hours",
        "machine_nonrisk_hours",
        "effective_candidate_hours",
        "effective_machine_nonrisk_hours",
        "unique_audio_hours",
        "unique_machine_nonrisk_hours",
        "unique_machine_risk_hours",
        "unique_machine_nonrisk_hashes",
        "unique_audio_audit_delta_hours",
        "risk_rows",
        "machine_nonrisk_rows",
        "risk_row_pct",
        "sample_rate_bad_rows",
        "clipping_risk_rows",
        "high_near_silence_rows",
        "very_quiet_rows",
        "very_loud_rows",
        "missing_audio_files",
        "decode_error_rows",
        "cross_pcm_overlap_rows",
        "cross_pcm_overlap_hours",
        "review_pack_status",
        "review_pack_rows",
        "unlabeled_rows",
        "counted_clean_hours",
        "blocking_gates",
        "audio_quality_artifact",
        "candidate_artifact",
        "cross_pcm_artifact",
        "unique_audio_audit_artifact",
    ]
    write_tsv(args.out_tsv, rows, fields)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "machine_clean_routing_only_not_acceptance",
        **totals,
        "rows": rows,
        "counting_rule": (
            "Machine non-risk hours are automation evidence only. They are not counted clean/TTS-base hours "
            "until source/license policy, transcript suitability, full dedupe, listening/QC policy, packaging, "
            "and final acceptance close."
        ),
        "known_holes": [
            "Audio-quality rules catch level, clipping, silence, duration, sample-rate, and decode problems but can miss music beds, overlap, room noise, speaker inconsistency, and bad transcripts.",
            "Effective machine non-risk hours use min(machine_nonrisk_hours, source effective candidate hours) as a conservative accounting proxy; it is not row-level intersection proof.",
            "Unique machine non-risk hours are row-level exact-audio-hash accounting; additive candidate hours must use the cross-source audio-unique manifest.",
            "The cross-source audio-unique manifest still is machine routing evidence only and not final acceptance.",
        ],
        "source_artifacts": {
            source["repo_id"]: {
                key: str(value)
                for key, value in source.items()
                if isinstance(value, Path)
            }
            for source in SOURCES
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# HF machine-clean candidate summary",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Audited sources: **{summary['audio_quality_audited_sources']} / {summary['source_rows']}**. Counted clean hours: **{summary['counted_clean_hours']}h**.",
        f"Gross k2-audited duration is **{summary['gross_duration_hours']}h** with **{summary['gross_machine_nonrisk_hours']}h** machine non-risk. After source-specific effective-candidate ceilings, the conservative machine non-risk proxy is **{summary['effective_machine_nonrisk_hours']}h**.",
        f"Exact unique-audio machine non-risk after risk propagation across duplicate hashes is **{summary['unique_machine_nonrisk_hours']}h** / **{summary['unique_machine_nonrisk_hashes']}** hashes. Unique-audio risk hours are **{summary['unique_machine_risk_hours']}h**.",
        f"Cross-source audio-unique additive candidate is **{summary['cross_source_audio_unique_selected_hours']}h** / **{summary['cross_source_audio_unique_selected_rows']}** rows after dropping **{summary['cross_source_audio_unique_dropped_duplicate_hours']}h** / **{summary['cross_source_audio_unique_dropped_duplicate_rows']}** exact duplicate rows.",
        "",
        *table(
            ["Repo", "Effective h", "Proxy non-risk h", "Unique non-risk h", "Unique risk h", "Risk h", "Blockers"],
            [
                [
                    row["repo_id"],
                    row["effective_candidate_hours"],
                    row["effective_machine_nonrisk_hours"],
                    row["unique_machine_nonrisk_hours"],
                    row["unique_machine_risk_hours"],
                    row["risk_hours"],
                    row["blocking_gates"],
                ]
                for row in rows
            ],
        ),
        "",
        "Counting rule: " + summary["counting_rule"],
        "",
        "Known holes:",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
