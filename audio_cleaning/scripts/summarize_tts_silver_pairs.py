#!/usr/bin/env python3
"""Summarize locally verified Nepali TTS silver-pair increments."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_JSON = ROOT / "catalog" / "tts_silver_pair_rollup_20260613.json"
DEFAULT_OUT_TSV = ROOT / "catalog" / "tts_silver_pair_rollup_20260613.tsv"


LANES = [
    {
        "lane": "broader_review_v1",
        "status": "verified_deduped_text_clean_tts_silver_pairs_pending_listening_labels",
        "dedupe_summary": ROOT
        / "catalog"
        / "k2_broader_review_audio_v1_20260612"
        / "dedupe"
        / "dedupe_text_clean_summary_20260613.json",
        "source_proof": ROOT
        / "catalog"
        / "k2_broader_review_audio_v1_20260612"
        / "source_caption_proof_sample_20260613.tsv",
        "text_summary": ROOT
        / "catalog"
        / "k2_broader_review_audio_v1_20260612"
        / "text_clean"
        / "text_script_summary.json",
        "listening_pack_summary": ROOT
        / "catalog"
        / "k2_broader_review_audio_v1_20260612"
        / "listening_review_pack_20260613_seed20260613"
        / "review_pack_summary.json",
        "listening_label_summary": ROOT
        / "catalog"
        / "k2_broader_review_audio_v1_20260612"
        / "listening_review_pack_20260613_seed20260613"
        / "listening_label_summary.json",
        "handoff_summary": ROOT
        / "catalog"
        / "k2_broader_review_audio_v1_20260612"
        / "handoff"
        / "handoff_summary.json",
        "counting_rule": "Count deduped_new_hours only; source-caption proof found ne-orig keep rows and text-script rejects were removed.",
    },
    {
        "lane": "broader_batch2_after_active90",
        "status": "verified_deduped_text_clean_tts_silver_pairs_pending_standalone_handoff",
        "dedupe_summary": ROOT
        / "catalog"
        / "k2_broader_review_batch2_after_active90_20260612"
        / "post_audit_verify_20260613"
        / "dedupe_text_clean_summary.json",
        "source_proof": ROOT
        / "catalog"
        / "k2_broader_review_batch2_after_active90_20260612"
        / "post_audit_verify_20260613"
        / "source_caption_proof_summary.json",
        "text_summary": ROOT
        / "catalog"
        / "k2_broader_review_batch2_after_active90_20260612"
        / "post_audit_verify_20260613"
        / "text_script_summary.json",
        "listening_pack_summary": ROOT
        / "catalog"
        / "k2_broader_review_batch2_after_active90_20260612"
        / "listening_review_pack_20260613_seed20260613"
        / "review_pack_summary.json",
        "listening_label_summary": ROOT
        / "catalog"
        / "k2_broader_review_batch2_after_active90_20260612"
        / "listening_review_pack_20260613_seed20260613"
        / "listening_label_summary.json",
        "handoff_summary": ROOT
        / "catalog"
        / "k2_broader_review_batch2_after_active90_20260612"
        / "handoff"
        / "handoff_summary.json",
        "counting_rule": "Count deduped_new_hours only; deduped against prior audited ledgers plus broader_review_v1.",
    },
    {
        "lane": "candidate_deep",
        "status": "verified_deduped_text_clean_tts_silver_pairs_pending_listening_and_handoff",
        "dedupe_summary": ROOT
        / "catalog"
        / "k2_candidate_deep_20260612"
        / "post_audit_verify_20260613"
        / "dedupe_text_clean_summary.json",
        "source_proof": ROOT
        / "catalog"
        / "k2_candidate_deep_20260612"
        / "post_audit_verify_20260613"
        / "source_caption_proof_summary.json",
        "text_summary": ROOT
        / "catalog"
        / "k2_candidate_deep_20260612"
        / "post_audit_verify_20260613"
        / "text_script_summary.json",
        "listening_pack_summary": ROOT
        / "catalog"
        / "k2_candidate_deep_20260612"
        / "listening_review_pack_20260613_seed20260613"
        / "review_pack_summary.json",
        "listening_label_summary": ROOT
        / "catalog"
        / "k2_candidate_deep_20260612"
        / "listening_review_pack_20260613_seed20260613"
        / "listening_label_summary.json",
        "handoff_summary": ROOT
        / "catalog"
        / "k2_candidate_deep_20260612"
        / "handoff"
        / "handoff_summary.json",
        "counting_rule": "Count deduped_new_hours only after promotion/audit, source proof, text cleanup, and dedupe against old ledger plus broader_review_v1 plus batch2; final TTS base still requires listening and handoff.",
    },
    {
        "lane": "podcast_extra_20260613",
        "status": "verified_deduped_text_clean_tts_silver_pairs_pending_listening_and_handoff",
        "dedupe_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_gate_20260613"
        / "post_audit_verify_20260613"
        / "dedupe_text_clean_summary.json",
        "source_proof": ROOT
        / "catalog"
        / "k2_podcast_extra_gate_20260613"
        / "post_audit_verify_20260613"
        / "source_caption_proof_summary.json",
        "text_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_gate_20260613"
        / "post_audit_verify_20260613"
        / "text_script_summary.json",
        "listening_pack_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_gate_20260613"
        / "listening_review_pack_20260613_seed20260613"
        / "review_pack_summary.json",
        "listening_label_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_gate_20260613"
        / "listening_review_pack_20260613_seed20260613"
        / "listening_label_summary.json",
        "handoff_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_gate_20260613"
        / "handoff"
        / "handoff_summary.json",
        "counting_rule": "Count deduped_new_hours only after promotion/audit, source proof, text cleanup, and dedupe against old ledger plus broader_review_v1 plus candidate_deep plus batch2; final TTS base still requires listening and handoff.",
    },
    {
        "lane": "podcast_extra_incremental_dabali_20260613",
        "status": "verified_deduped_text_clean_tts_silver_pairs_pending_listening_and_handoff",
        "dedupe_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_incremental_dabali_20260613"
        / "post_audit_verify_20260613"
        / "dedupe_text_clean_summary.json",
        "source_proof": ROOT
        / "catalog"
        / "k2_podcast_extra_incremental_dabali_20260613"
        / "post_audit_verify_20260613"
        / "source_caption_proof_summary.json",
        "text_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_incremental_dabali_20260613"
        / "post_audit_verify_20260613"
        / "text_script_summary.json",
        "listening_pack_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_incremental_dabali_20260613"
        / "listening_review_pack_20260613_seed20260613"
        / "review_pack_summary.json",
        "listening_label_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_incremental_dabali_20260613"
        / "listening_review_pack_20260613_seed20260613"
        / "listening_label_summary.json",
        "handoff_summary": ROOT
        / "catalog"
        / "k2_podcast_extra_incremental_dabali_20260613"
        / "handoff"
        / "handoff_summary.json",
        "counting_rule": "Count deduped_new_hours only after promotion/audit, source proof, text cleanup, and dedupe against old ledger plus broader_review_v1 plus candidate_deep plus batch2 plus podcast_extra_20260613; final TTS base still requires listening and handoff.",
    },
    {
        "lane": "broader_remaining_after_batch2_20260613",
        "status": "verified_deduped_text_clean_tts_silver_pairs_pending_listening_and_handoff",
        "dedupe_summary": ROOT
        / "catalog"
        / "k2_broader_remaining_after_batch2_20260613"
        / "post_audit_verify_20260613"
        / "dedupe_text_clean_summary.json",
        "source_proof": ROOT
        / "catalog"
        / "k2_broader_remaining_after_batch2_20260613"
        / "post_audit_verify_20260613"
        / "source_caption_proof_summary.json",
        "text_summary": ROOT
        / "catalog"
        / "k2_broader_remaining_after_batch2_20260613"
        / "post_audit_verify_20260613"
        / "text_script_summary.json",
        "listening_pack_summary": ROOT
        / "catalog"
        / "k2_broader_remaining_after_batch2_20260613"
        / "listening_review_pack_20260613_seed20260613"
        / "review_pack_summary.json",
        "listening_label_summary": ROOT
        / "catalog"
        / "k2_broader_remaining_after_batch2_20260613"
        / "listening_review_pack_20260613_seed20260613"
        / "listening_label_summary.json",
        "handoff_summary": ROOT
        / "catalog"
        / "k2_broader_remaining_after_batch2_20260613"
        / "handoff"
        / "handoff_summary.json",
        "counting_rule": "Count deduped_new_hours only after promotion/audit, source proof, text cleanup, and dedupe against old ledger plus broader_review_v1, candidate_deep, batch2, podcast_extra_20260613, and podcast_extra_incremental_dabali; final TTS base still requires listening and handoff.",
    },
]


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def read_source_proof(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    if path.suffix == ".json":
        return read_json(path)

    summary: dict[str, Any] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            key, value = parts[0], parts[1]
            if key in {"manifest", "rows", "unique_videos", "caption_lang_counts", "caption_kind_counts", "bad_caption_source_rows", "top_channels_by_rows"}:
                if key in {"rows", "unique_videos", "bad_caption_source_rows"}:
                    summary[key] = int(value)
                elif key.endswith("_counts") or key == "top_channels_by_rows":
                    summary[key] = json.loads(value)
                else:
                    summary[key] = value
    return summary


def gate_failures(dedupe: dict[str, Any] | None, source: dict[str, Any] | None, text: dict[str, Any] | None) -> list[str]:
    failures: list[str] = []
    if dedupe is None:
        failures.append("missing_dedupe_summary")
    if source is None:
        failures.append("missing_source_proof")
    if text is None:
        failures.append("missing_text_summary")
    if failures:
        return failures

    bad_caption_rows = int(source.get("bad_caption_source_rows") or 0)
    if bad_caption_rows != 0:
        failures.append(f"bad_caption_source_rows={bad_caption_rows}")

    caption_lang_counts = source.get("caption_lang_counts") or {}
    if set(caption_lang_counts) != {"ne-orig"}:
        failures.append(f"caption_lang_counts={caption_lang_counts}")

    text_valid_rows = int(text.get("valid_rows") or 0)
    dedupe_input_rows = int(dedupe.get("input_rows") or 0)
    if text_valid_rows != dedupe_input_rows:
        failures.append(f"text_valid_rows={text_valid_rows}_dedupe_input_rows={dedupe_input_rows}")

    text_valid_hours = round(float(text.get("valid_hours") or 0.0), 6)
    dedupe_input_hours = round(float(dedupe.get("input_hours") or 0.0), 6)
    if text_valid_hours != dedupe_input_hours:
        failures.append(f"text_valid_hours={text_valid_hours}_dedupe_input_hours={dedupe_input_hours}")

    if float(dedupe.get("deduped_new_hours") or 0.0) < 0:
        failures.append("negative_deduped_new_hours")
    return failures


def row_for_lane(item: dict[str, Any]) -> dict[str, Any]:
    summary = read_json(item["dedupe_summary"])
    source = read_source_proof(item["source_proof"])
    text = read_json(item["text_summary"])
    listening = read_json(item["listening_pack_summary"])
    labels = read_json(item["listening_label_summary"])
    handoff = read_json(item["handoff_summary"])
    failures = gate_failures(summary, source, text)
    counted = not failures
    row = {
        "lane": item["lane"],
        "status": item["status"],
        "counted": counted,
        "gate_pass": not failures,
        "gate_failures": failures,
        "deduped_new_hours": 0.0,
        "deduped_new_rows": 0,
        "input_hours": 0.0,
        "input_rows": 0,
        "overlap_hours": 0.0,
        "overlap_rows": 0,
        "source_bad_caption_rows": 0,
        "source_caption_lang_counts": {},
        "text_rejected_rows": 0,
        "text_rejected_hours": 0.0,
        "listening_pack_status": "missing",
        "listening_sample_rows": 0,
        "listening_missing_audio_files": None,
        "listening_labeled_rows": 0,
        "listening_unlabeled_rows": None,
        "listening_keep_rate_labeled_rows": None,
        "handoff_status": "missing",
        "final_tts_base_ready": False,
        "final_tts_base_blockers": [],
        "dedupe_summary": str(item["dedupe_summary"]),
        "source_proof": str(item["source_proof"]),
        "text_summary": str(item["text_summary"]),
        "listening_pack_summary": str(item["listening_pack_summary"]),
        "listening_label_summary": str(item["listening_label_summary"]),
        "handoff_summary": str(item["handoff_summary"]),
        "missing_artifacts": [],
        "counting_rule": item["counting_rule"],
    }
    for key in ("dedupe_summary", "source_proof", "text_summary"):
        if not item[key].exists():
            row["missing_artifacts"].append(str(item[key]))
    if summary:
        row.update(
            {
                "deduped_new_hours": float(summary.get("deduped_new_hours") or 0.0),
                "deduped_new_rows": int(summary.get("deduped_new_rows") or 0),
                "input_hours": float(summary.get("input_hours") or 0.0),
                "input_rows": int(summary.get("input_rows") or 0),
                "overlap_hours": float(summary.get("overlap_hours") or 0.0),
                "overlap_rows": int(summary.get("overlap_rows") or 0),
            }
        )
    if source:
        row["source_bad_caption_rows"] = int(source.get("bad_caption_source_rows") or 0)
        row["source_caption_lang_counts"] = source.get("caption_lang_counts") or {}
    if text:
        row["text_rejected_rows"] = int(text.get("rejected_rows") or 0)
        row["text_rejected_hours"] = float(text.get("rejected_hours") or 0.0)
    if listening:
        row["listening_pack_status"] = str(listening.get("status") or "present_unknown_status")
        row["listening_sample_rows"] = int(listening.get("sample_rows") or 0)
        row["listening_missing_audio_files"] = int(listening.get("missing_audio_files") or 0)
    if labels:
        row["listening_labeled_rows"] = int(labels.get("labeled_rows") or 0)
        row["listening_unlabeled_rows"] = int(labels.get("unlabeled_rows") or 0)
        row["listening_keep_rate_labeled_rows"] = labels.get("keep_rate_labeled_rows")
    if handoff:
        row["handoff_status"] = str(handoff.get("status") or "present_unknown_status")

    final_blockers: list[str] = []
    if not counted:
        final_blockers.append("silver_pair_gates_not_passed")
    if not listening:
        final_blockers.append("missing_listening_pack")
    elif row["listening_pack_status"] != "ready_for_human_review":
        final_blockers.append(f"listening_pack_status={row['listening_pack_status']}")
    elif row["listening_missing_audio_files"] not in (0, None):
        final_blockers.append(f"listening_missing_audio_files={row['listening_missing_audio_files']}")
    if not labels:
        final_blockers.append("missing_human_listening_labels")
    elif row["listening_unlabeled_rows"] != 0:
        final_blockers.append(f"unlabeled_listening_rows={row['listening_unlabeled_rows']}")
    elif row["listening_labeled_rows"] != row["listening_sample_rows"]:
        final_blockers.append(f"labeled_rows={row['listening_labeled_rows']}_sample_rows={row['listening_sample_rows']}")
    if not handoff:
        final_blockers.append("missing_handoff_summary")
    elif "pending_listening_labels" in row["handoff_status"] or "pending" in row["handoff_status"]:
        final_blockers.append(f"handoff_status={row['handoff_status']}")
    row["final_tts_base_blockers"] = final_blockers
    row["final_tts_base_ready"] = not final_blockers
    return row


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [
        "lane",
        "status",
        "counted",
        "gate_pass",
        "gate_failures",
        "deduped_new_hours",
        "deduped_new_rows",
        "input_hours",
        "input_rows",
        "overlap_hours",
        "overlap_rows",
        "source_bad_caption_rows",
        "source_caption_lang_counts",
        "text_rejected_rows",
        "text_rejected_hours",
        "listening_pack_status",
        "listening_sample_rows",
        "listening_missing_audio_files",
        "listening_labeled_rows",
        "listening_unlabeled_rows",
        "listening_keep_rate_labeled_rows",
        "handoff_status",
        "final_tts_base_ready",
        "final_tts_base_blockers",
        "missing_artifacts",
        "dedupe_summary",
        "source_proof",
        "text_summary",
        "listening_pack_summary",
        "listening_label_summary",
        "handoff_summary",
        "counting_rule",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            out = dict(row)
            out["missing_artifacts"] = "|".join(row["missing_artifacts"])
            out["gate_failures"] = "|".join(row["gate_failures"])
            out["final_tts_base_blockers"] = "|".join(row["final_tts_base_blockers"])
            out["source_caption_lang_counts"] = json.dumps(row["source_caption_lang_counts"], ensure_ascii=False, sort_keys=True)
            writer.writerow(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    rows = [row_for_lane(item) for item in LANES]
    counted_rows = [row for row in rows if row["counted"]]
    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope": "TTS silver-pair increments only; ASR accepted HF base is separate.",
        "verified_nonoverlap_tts_silver_hours": round(sum(row["deduped_new_hours"] for row in counted_rows), 6),
        "verified_nonoverlap_tts_silver_rows": sum(row["deduped_new_rows"] for row in counted_rows),
        "lanes": rows,
        "holes": [
            "Generated captions are stable artifacts but can still contain ASR-style word errors.",
            "AST/noise classifiers and pyannote diarization can miss music, noise, or overlap.",
            "Current dedupe uses metadata keys, video/time, video/text, and audio path where available; it is not a full audio fingerprint pass.",
            "Human listening labels and full handoff/upload are still required before final TTS-base acceptance.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
