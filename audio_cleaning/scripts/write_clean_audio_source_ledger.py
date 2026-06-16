#!/usr/bin/env python3
"""Write one ledger for scattered clean-audio sources and their gates."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
HF_CACHE = Path.home() / ".cache" / "huggingface" / "hub"
DEFAULT_CURRENT_SNAPSHOT = CATALOG / "clean_audio_current_snapshot_20260614.json"
DEFAULT_PRIVATE_HF = CATALOG / "private_hf_clean_source_readiness_20260614.json"
DEFAULT_HF_LEADS = CATALOG / "hf_lead_coverage_matrix_20260614.json"
DEFAULT_HF_MACHINE_CLEAN = CATALOG / "hf_machine_clean_candidate_summary_20260614.json"
DEFAULT_HF_MACHINE_CROSS_SOURCE = CATALOG / "hf_machine_clean_cross_source_audio_unique_20260614.json"
DEFAULT_HF_MACHINE_PROVENANCE = CATALOG / "hf_machine_clean_provenance_matrix_20260614.json"
DEFAULT_HOUR_ACCOUNTING = CATALOG / "asr_assisted_hour_accounting_preview_20260614.json"
DEFAULT_BACKGROUND_NOISE = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_NOISEREDUCE_ASR = CATALOG / "stop_go_noisereduce_asr_comparison_summary_20260614.json"
DEFAULT_ENHANCED_REVIEW = CATALOG / "stop_go_enhanced_candidate_review_packet_20260614.json"
DEFAULT_CANDIDATE_GATE_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_FALLBACK_BOARD = CATALOG / "clean_audio_fallback_readiness_board_20260614.json"
DEFAULT_YOUTUBE_PODCAST_LEDGER = CATALOG / "youtube_podcast_source_ledger_20260614.json"
DEFAULT_REVIEW_PACK_INDEX = CATALOG / "listening_review_pack_index_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "clean_audio_source_ledger_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "clean_audio_source_ledger_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "clean_audio_source_ledger_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def maybe_json(path: Path) -> dict[str, Any]:
    return read_json(path) if path.exists() else {}


def hf_cache_dataset_ids(cache_dir: Path) -> list[str]:
    if not cache_dir.exists():
        return []
    ids: set[str] = set()
    for path in cache_dir.glob("datasets--*--*"):
        name = path.name.removeprefix("datasets--")
        parts = name.split("--", 1)
        if len(parts) == 2:
            ids.add(f"{parts[0]}/{parts[1]}")
    return sorted(ids, key=str.lower)


def fnum(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def clean_cell(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return "" if value is None else str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean_cell(row.get(field)) for field in fields})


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
    parser.add_argument("--current-snapshot", type=Path, default=DEFAULT_CURRENT_SNAPSHOT)
    parser.add_argument("--private-hf", type=Path, default=DEFAULT_PRIVATE_HF)
    parser.add_argument("--hf-leads", type=Path, default=DEFAULT_HF_LEADS)
    parser.add_argument("--hf-machine-clean", type=Path, default=DEFAULT_HF_MACHINE_CLEAN)
    parser.add_argument("--hf-machine-cross-source", type=Path, default=DEFAULT_HF_MACHINE_CROSS_SOURCE)
    parser.add_argument("--hf-machine-provenance", type=Path, default=DEFAULT_HF_MACHINE_PROVENANCE)
    parser.add_argument("--hour-accounting", type=Path, default=DEFAULT_HOUR_ACCOUNTING)
    parser.add_argument("--background-noise", type=Path, default=DEFAULT_BACKGROUND_NOISE)
    parser.add_argument("--noisereduce-asr", type=Path, default=DEFAULT_NOISEREDUCE_ASR)
    parser.add_argument("--enhanced-review", type=Path, default=DEFAULT_ENHANCED_REVIEW)
    parser.add_argument("--candidate-gate-matrix", type=Path, default=DEFAULT_CANDIDATE_GATE_MATRIX)
    parser.add_argument("--fallback-board", type=Path, default=DEFAULT_FALLBACK_BOARD)
    parser.add_argument("--youtube-podcast-ledger", type=Path, default=DEFAULT_YOUTUBE_PODCAST_LEDGER)
    parser.add_argument("--review-pack-index", type=Path, default=DEFAULT_REVIEW_PACK_INDEX)
    parser.add_argument("--hf-cache", type=Path, default=HF_CACHE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    current = read_json(args.current_snapshot)
    private_hf = read_json(args.private_hf)
    hf_leads = read_json(args.hf_leads)
    hf_machine = read_json(args.hf_machine_clean)
    hf_cross = read_json(args.hf_machine_cross_source)
    hf_machine_provenance = maybe_json(args.hf_machine_provenance)
    hour_accounting = read_json(args.hour_accounting)
    background_noise = read_json(args.background_noise)
    noisereduce = read_json(args.noisereduce_asr)
    enhanced = read_json(args.enhanced_review)
    candidate_matrix = read_json(args.candidate_gate_matrix)
    fallback = read_json(args.fallback_board)
    youtube_podcast_ledger = read_json(args.youtube_podcast_ledger)
    review_pack_index = maybe_json(args.review_pack_index)
    cached_ids = hf_cache_dataset_ids(args.hf_cache)

    rows: list[dict[str, Any]] = []

    def add(
        source_class: str,
        source_id: str,
        status: str,
        candidate_hours: float,
        machine_clean_hours: float,
        counted_clean_hours: float,
        tts_base_ready_hours: float,
        blocking_gates: list[str],
        next_action: str,
        evidence: str,
        notes: str = "",
    ) -> None:
        rows.append(
            {
                "source_class": source_class,
                "source_id": source_id,
                "status": status,
                "candidate_hours": round(candidate_hours, 6),
                "machine_clean_hours": round(machine_clean_hours, 6),
                "counted_clean_hours": round(counted_clean_hours, 6),
                "tts_base_ready_hours": round(tts_base_ready_hours, 6),
                "blocking_gates": blocking_gates,
                "next_action": next_action,
                "evidence": evidence,
                "notes": notes,
            }
        )

    add(
        "accepted_base",
        "accepted_clean_base_now",
        "accepted_asr_base_not_final_tts_base",
        fnum(current["accepted_clean_hours_now"]),
        0.0,
        fnum(current["accepted_clean_hours_now"]),
        fnum(current["final_tts_base_ready_hours"]),
        [],
        "Preserve the accepted marker; do not double count it as additive TTS silver.",
        str(args.current_snapshot),
        "This is the current clean training base accounting marker.",
    )
    add(
        "staged_tts_silver",
        "audio_unique_tts_silver_prefinal",
        "staged_not_accepted",
        fnum(current["staged_audio_unique_tts_silver_hours"]),
        0.0,
        0.0,
        0.0,
        ["human_listening_labels", "final_promotion_closure", "acceptance_decision"],
        "Finish listening labels and package/accept the audio-unique silver set before counting.",
        str(args.current_snapshot),
        f"Projected total after acceptance: {current['projected_hours_after_accepting_audio_unique_silver']}h.",
    )
    add(
        "private_hf",
        "token_visible_private_hf",
        private_hf["status"],
        0.0,
        0.0,
        fnum(private_hf["additive_private_hf_clean_hours_now"]),
        0.0,
        ["external_private_shares_not_visible_to_token"],
        "Current token-visible private audio adds no new hours; audit any explicitly shared repo IDs separately.",
        str(args.private_hf),
        f"Visible repos={private_hf['visible_dataset_repos']}; private audio repos={private_hf['private_audio_repos']}.",
    )
    add(
        "public_hf_leads",
        "hf_high_priority_lead_coverage",
        "audited_or_sampled_not_counted",
        fnum(hf_leads["full_or_sample_fresh_hours_not_counted"]),
        0.0,
        fnum(hf_leads["counted_clean_hours"]),
        0.0,
        ["license_source_provenance", "dedupe", "machine_audio_quality", "human_listening", "packaging"],
        "Use as fallback/source expansion ledger; do not count until each source closes its gates.",
        str(args.hf_leads),
        f"{hf_leads['lead_rows']} high-priority HF leads; {hf_leads['lead_only_rows']} lead-only rows.",
    )
    add(
        "public_hf_machine_clean",
        "hf_machine_clean_cross_source_audio_unique",
        hf_cross["status"],
        fnum(hf_cross["selected_hours"]),
        fnum(hf_cross["selected_hours"]),
        fnum(hf_cross["counted_clean_hours"]),
        0.0,
        ["license_source_provenance", "text_suitability", "listening_acceptance", "packaging"],
        "Review the cross-source audio-unique manifest/listening pack; machine-clean is routing only.",
        str(args.hf_machine_provenance if hf_machine_provenance else args.hf_machine_cross_source),
        f"Source-local machine non-risk={hf_machine['unique_machine_nonrisk_hours']}h; cross-source selected={hf_cross['selected_hours']}h; missing-license selected={hf_machine_provenance.get('missing_license_selected_hours', 0)}h; upstream-source-incomplete selected={hf_machine_provenance.get('upstream_source_incomplete_selected_hours', 0)}h.",
    )
    add(
        "single_human_route",
        "asr_assisted_stop_go_candidate_pool",
        hour_accounting["status"],
        fnum(hour_accounting["represented_candidate_hours"]),
        fnum(background_noise["machine_audio_clean_pass_represented_hours"]),
        0.0,
        0.0,
        ["human_exception_labels", "caption_policy_decision", "final_acceptance_export"],
        "Operate the stop/go dashboard; this is the route that can cross 1000h only if enough reviewed rows keep.",
        str(args.hour_accounting),
        f"All-keep total preview={hour_accounting['preview_total_if_all_keep']}h.",
    )
    add(
        "guarded_youtube",
        "candidate_after_listening_combined",
        "guarded_not_launched",
        fnum(current["guarded_candidate_hours"]),
        0.0,
        0.0,
        0.0,
        ["explicit_approval", "full_cleaning_run", "dedupe", "listening", "handoff"],
        "Do not launch the guarded YouTube extraction without explicit approval.",
        str(args.candidate_gate_matrix),
        "This is fallback capacity if staged silver plus stop/go review do not close the gap.",
    )
    add(
        "youtube_podcast_ledger",
        "mined_youtube_podcast_pools",
        youtube_podcast_ledger["status"],
        fnum(youtube_podcast_ledger["potential_clean_hours_total"]),
        fnum(youtube_podcast_ledger["machine_background_noise_triage_hours"]),
        fnum(youtube_podcast_ledger["counted_final_tts_base_hours"]),
        0.0,
        ["listening_labels", "source_caption_proof", "audio_clean_gates", "diarization", "dedupe", "packaging"],
        "Use the YouTube/podcast source ledger to choose between staged silver, guarded YouTube, legacy podcast, and HF podcast fallback paths.",
        str(args.youtube_podcast_ledger),
        f"k2 ready={youtube_podcast_ledger['k2_ready']}; guarded rows={youtube_podcast_ledger['guarded_k2_rows']}; active clean jobs={youtube_podcast_ledger['active_clean_audio_job_lines']}.",
    )
    add(
        "enhancement_probe",
        "k2_noisereduce_fastconformer_probe",
        noisereduce["status"],
        fnum(noisereduce["represented_hours"]),
        fnum(noisereduce.get("enhanced_asr_better_hours", 0.0)),
        fnum(noisereduce["counted_clean_hours"]),
        0.0,
        ["artifact_listening", "speaker_check", "final_acceptance"],
        "Use only for side-by-side evidence; raw audio remains default unless enhanced audio passes artifact/speaker review.",
        str(args.noisereduce_asr),
        f"Enhanced ASR better rows={noisereduce.get('enhanced_asr_better_rows', 0)}; review-ready enhanced rows={enhanced.get('review_ready_rows', 0)}.",
    )
    add(
        "local_hf_cache",
        "cached_hf_dataset_ids",
        "cache_index_only_not_counted",
        0.0,
        0.0,
        0.0,
        0.0,
        ["map_cache_to_audits", "license_source_provenance", "duration_decode", "dedupe", "listening"],
        "Treat cached repo IDs as discovery hints only; most are already represented by HF lead/materialization audits.",
        str(args.hf_cache),
        f"Cached dataset repos found={len(cached_ids)}.",
    )
    add(
        "pipeline_repos",
        "github_nepal_asr_nepal_audio_cleaning_g2p",
        "pipelines_found",
        0.0,
        0.0,
        0.0,
        0.0,
        ["keep_scripts_wired", "avoid_untracked_manual_counts"],
        "Use the existing nepal-asr/k2/audio-cleaning/g2p scripts rather than ad hoc manual counting.",
        "/Users/cdjk/github/llm/nepal-asr; /Users/cdjk/github/llm/nepal-audio-cleaning; /Users/cdjk/github/llm/g2p",
        "Existing pipelines include YouTube inventory/cleaning, diarization, HF upload, Demucs/DeepFilter/noisereduce plans, and TTS review tooling.",
    )

    fields = [
        "source_class",
        "source_id",
        "status",
        "candidate_hours",
        "machine_clean_hours",
        "counted_clean_hours",
        "tts_base_ready_hours",
        "blocking_gates",
        "next_action",
        "evidence",
        "notes",
    ]
    rows.sort(key=lambda row: (-float(row["candidate_hours"]), row["source_class"], row["source_id"]))
    write_tsv(args.out_tsv, rows, fields)

    class_counts = Counter(row["source_class"] for row in rows)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_scattered_source_ledger_not_acceptance",
        "target_hours": current["target_hours"],
        "accepted_clean_hours_now": current["accepted_clean_hours_now"],
        "accepted_gap_now_hours": current["accepted_gap_now_hours"],
        "final_tts_base_ready_hours": current["final_tts_base_ready_hours"],
        "staged_audio_unique_tts_silver_hours": current["staged_audio_unique_tts_silver_hours"],
        "projected_hours_after_accepting_audio_unique_silver": current[
            "projected_hours_after_accepting_audio_unique_silver"
        ],
        "gap_after_accepting_audio_unique_silver_hours": current[
            "gap_after_accepting_audio_unique_silver_hours"
        ],
        "single_human_route_represented_hours": hour_accounting["represented_candidate_hours"],
        "single_human_all_keep_total_hours": hour_accounting["preview_total_if_all_keep"],
        "hf_lead_fresh_hours_not_counted": hf_leads["full_or_sample_fresh_hours_not_counted"],
        "hf_machine_clean_cross_source_selected_hours": hf_cross["selected_hours"],
        "hf_machine_clean_provenance_status": hf_machine_provenance.get("status", ""),
        "hf_machine_clean_missing_license_selected_hours": hf_machine_provenance.get("missing_license_selected_hours", 0.0),
        "hf_machine_clean_upstream_source_incomplete_selected_hours": hf_machine_provenance.get(
            "upstream_source_incomplete_selected_hours", 0.0
        ),
        "hf_machine_clean_source_license_evidence_present_selected_hours": hf_machine_provenance.get(
            "source_license_evidence_present_selected_hours", 0.0
        ),
        "private_hf_additive_hours_now": private_hf["additive_private_hf_clean_hours_now"],
        "guarded_youtube_candidate_hours": current["guarded_candidate_hours"],
        "youtube_podcast_ledger_status": youtube_podcast_ledger["status"],
        "youtube_podcast_potential_clean_hours_total": youtube_podcast_ledger["potential_clean_hours_total"],
        "youtube_podcast_counted_final_tts_base_hours": youtube_podcast_ledger["counted_final_tts_base_hours"],
        "cached_hf_dataset_ids": cached_ids,
        "cached_hf_dataset_count": len(cached_ids),
        "review_pack_index_status": review_pack_index.get("status", ""),
        "review_pack_index_path": str(args.review_pack_index) if args.review_pack_index.exists() else "",
        "fallback_recommended_order": fallback.get("recommended_order", []),
        "row_count": len(rows),
        "source_class_counts": dict(class_counts),
        "rows": rows,
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
        "counting_rule": "This ledger documents source state only. Counted TTS-base remains 0h until listening labels, source/license policy, dedupe, packaging, and final acceptance prove a source is usable.",
        "known_holes": [
            "Token-visible private HF inventory cannot prove absence of repos shared outside the token user/orgs; explicit repo IDs still need separate audit.",
            "Machine-clean and ASR-match results reduce review load but are not enough for TTS-base acceptance.",
            "HF cache entries are discovery hints, not source-of-truth manifests.",
            "Generated/stable captions can support text-match policy, but audio cleanliness and speaker suitability still need gates.",
        ],
        "source_artifacts": {
            "current_snapshot": str(args.current_snapshot),
            "private_hf": str(args.private_hf),
            "hf_leads": str(args.hf_leads),
            "hf_machine_clean": str(args.hf_machine_clean),
            "hf_machine_cross_source": str(args.hf_machine_cross_source),
            "hf_machine_provenance": str(args.hf_machine_provenance),
            "hour_accounting": str(args.hour_accounting),
            "background_noise": str(args.background_noise),
            "noisereduce_asr": str(args.noisereduce_asr),
            "enhanced_review": str(args.enhanced_review),
            "candidate_gate_matrix": str(args.candidate_gate_matrix),
            "fallback_board": str(args.fallback_board),
            "youtube_podcast_ledger": str(args.youtube_podcast_ledger),
            "review_pack_index": str(args.review_pack_index),
            "hf_cache": str(args.hf_cache),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_rows = [
        [
            row["source_class"],
            row["source_id"],
            row["status"],
            row["candidate_hours"],
            row["machine_clean_hours"],
            row["counted_clean_hours"],
            ",".join(row["blocking_gates"]),
        ]
        for row in rows
    ]
    md = [
        "# Clean audio source ledger",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**.",
        f"Accepted clean base: **{summary['accepted_clean_hours_now']}h** / {summary['target_hours']}h; final TTS-base ready: **{summary['final_tts_base_ready_hours']}h**.",
        f"Staged audio-unique TTS silver: **{summary['staged_audio_unique_tts_silver_hours']}h**; projected total after acceptance: **{summary['projected_hours_after_accepting_audio_unique_silver']}h**; post-silver gap: **{summary['gap_after_accepting_audio_unique_silver_hours']}h**.",
        f"Single-human route exposure: **{summary['single_human_route_represented_hours']}h**; all-keep preview total: **{summary['single_human_all_keep_total_hours']}h**.",
        f"HF leads fresh but uncounted: **{summary['hf_lead_fresh_hours_not_counted']}h**. HF machine-clean cross-source selected: **{summary['hf_machine_clean_cross_source_selected_hours']}h**.",
        "",
        "## Rows",
        "",
        *table(
            ["Class", "Source", "Status", "Candidate h", "Machine-clean h", "Counted h", "Open gates"],
            md_rows,
        ),
        "",
        "## Cached HF Dataset Hints",
        "",
        *[f"- {repo_id}" for repo_id in cached_ids],
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        f"TSV: `{args.out_tsv}`",
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
