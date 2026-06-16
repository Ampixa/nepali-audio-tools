#!/usr/bin/env python3
"""Write a coverage matrix for high-priority HF Nepali audio leads."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_LEADS = CATALOG / "hf_nepali_audio_leads_20260614.tsv"
DEFAULT_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "hf_lead_coverage_matrix_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_lead_coverage_matrix_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "hf_lead_coverage_matrix_20260614.md"

ARTIFACTS = {
    "hf_bijay13_podcast": CATALOG / "hf_bijay13_nepali_podcast_code_switch_candidate_full_20260614.json",
    "hf_amitpant7": CATALOG / "hf_amitpant7_nepali_speech_to_text_candidate_audit_20260614.json",
    "hf_firoj_whisper_schema": CATALOG / "hf_firoj_nepali_asr_whisper_schema_preflight_20260614.json",
    "hf_firoj_whisper_duration": CATALOG / "hf_firoj_nepali_asr_whisper_duration_sample_20260614.json",
    "hf_firoj_whisper_overlap": CATALOG / "hf_firoj_nepali_asr_whisper_sample_text_overlap_20260614.json",
    "hf_lilgoose_small": CATALOG / "hf_small_parquet_audio_candidates_audit_20260614.json",
    "hf_lilgoose_shuffle": CATALOG / "hf_lilgoose777_full_audio_audit_20260614.json",
    "hf_lilgoose_shuffle_source": CATALOG / "hf_lilgoose777_source_provenance_20260614.json",
    "hf_lilgoose_ne_en_full": CATALOG / "hf_lilgoose777_nepali_english_speech_full_audio_audit_20260614.json",
    "hf_lilgoose_ne_en_source": CATALOG / "hf_lilgoose777_nepali_english_speech_source_provenance_20260614.json",
    "hf_remaining_small_parquet": CATALOG / "hf_remaining_small_parquet_audio_candidates_audit_20260614.json",
    "hf_infobay_access": CATALOG / "hf_infobay_call_center_access_audit_20260614.json",
    "hf_pujan": CATALOG / "hf_pujanpaudel_nepali_speech_to_text_candidate_audit_20260614.json",
    "hf_bibek": CATALOG / "hf_bibek_nepali_number_speech_candidate_audit_20260614.json",
    "hf_biplov": CATALOG / "hf_biplov_nepali_tts_streamable_candidate_audit_20260614.json",
    "hf_firoj_female": CATALOG / "hf_firoj_highquality_nepali_female_asr_sample_audit_20260614.json",
    "hf_kshitiz": CATALOG / "hf_kshitiz_nepali_asr_data_candidate_audit_20260614.json",
    "hf_maharjan": CATALOG / "hf_maharjanabeeral_cluster_uniqueness_20260614.json",
    "hf_maharjan_source": CATALOG / "hf_maharjanabeeral_source_provenance_20260614.json",
    "hf_shunyalabs": CATALOG / "hf_shunyalabs_nepali_speech_dataset_candidate_audit_20260614.json",
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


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


def license_from_tags(tags: str) -> str:
    for tag in tags.split(","):
        if tag.startswith("license:"):
            return tag.split(":", 1)[1]
    return ""


def repo_summary_from_list(data: dict[str, Any], repo_id: str) -> dict[str, Any] | None:
    for row in data.get("repo_summaries", []):
        if row.get("repo_id") == repo_id:
            return row
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--leads", type=Path, default=DEFAULT_LEADS)
    parser.add_argument("--matrix", type=Path, default=DEFAULT_MATRIX)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    lead_rows = [row for row in read_tsv(args.leads) if int(row.get("triage_priority") or 0) >= 55]
    matrix = read_json(args.matrix)
    artifacts = {key: read_json(path) for key, path in ARTIFACTS.items() if path.exists()}

    coverage: dict[str, dict[str, Any]] = {}

    bijay = artifacts["hf_bijay13_podcast"]
    coverage["Bijay13/nepali-podcast-code-switch-asr-dataset"] = {
        "coverage_status": "full_materialized_candidate_blocked",
        "fresh_hours": bijay["effective_candidate_hours"],
        "rows": bijay["source_video_text_overlap_audit"]["locally_fresh_after_video_or_text_overlap_rows"],
        "counted_clean_hours": bijay["counted_clean_hours"],
        "primary_blockers": ",".join(bijay["blocking_gates"]),
        "evidence": str(ARTIFACTS["hf_bijay13_podcast"]),
    }

    amit = artifacts["hf_amitpant7"]
    coverage["amitpant7/nepali-speech-to-text"] = {
        "coverage_status": "full_materialized_nonadditive",
        "fresh_hours": amit["effective_candidate_hours"],
        "rows": amit["effective_candidate_rows"],
        "counted_clean_hours": amit["counted_clean_hours"],
        "primary_blockers": ",".join(amit["blocking_gates"]),
        "evidence": str(ARTIFACTS["hf_amitpant7"]),
    }

    firoj_duration = artifacts["hf_firoj_whisper_duration"]
    firoj_overlap = artifacts["hf_firoj_whisper_overlap"]
    coverage["Firoj112/nepali-asr-whisper"] = {
        "coverage_status": "sampled_duration_text_overlap_nonadditive",
        "fresh_hours": firoj_overlap["estimated_locally_fresh_hours_by_hour_rate"],
        "rows": firoj_overlap["sample_rows"],
        "counted_clean_hours": 0.0,
        "primary_blockers": "sample_only,license_policy,full_pcm_dedupe,listening,packaging",
        "evidence": f"{ARTIFACTS['hf_firoj_whisper_duration']};{ARTIFACTS['hf_firoj_whisper_overlap']}",
        "gross_estimated_hours": firoj_duration["estimated_duration_hours"],
    }

    small = artifacts["hf_lilgoose_small"]
    repo = repo_summary_from_list(small, "lilgoose777/nepali-tts-massive-combined")
    if repo:
        coverage["lilgoose777/nepali-tts-massive-combined"] = {
            "coverage_status": "full_embedded_audio_audited_not_counted",
            "fresh_hours": repo["locally_fresh_after_text_overlap_hours"],
            "rows": repo["locally_fresh_after_text_overlap_rows"],
            "counted_clean_hours": 0.0,
            "primary_blockers": "source_provenance,cross_pcm_dedupe,listening,packaging",
            "evidence": str(ARTIFACTS["hf_lilgoose_small"]),
        }
    ne_en = artifacts["hf_lilgoose_ne_en_full"]
    coverage["lilgoose777/nepali-english-speech-data"] = {
        "coverage_status": "full_embedded_audio_audited_not_counted",
        "fresh_hours": ne_en["estimated_locally_fresh_after_text_overlap_hours"],
        "rows": ne_en["sample_rows"] - ne_en["repo_summaries"][0]["local_catalog_text_overlap_sample_rows"],
        "counted_clean_hours": 0.0,
        "primary_blockers": "source_provenance,cross_pcm_dedupe,listening,packaging",
        "evidence": str(ARTIFACTS["hf_lilgoose_ne_en_full"]),
    }
    remaining_small = artifacts["hf_remaining_small_parquet"]
    for repo_id in [
        "lilgoose777/nepali-tts-amitpant7-parler",
        "milanakdj/nepali_speech_english_translation_dataset",
    ]:
        repo = repo_summary_from_list(remaining_small, repo_id)
        if repo:
            coverage[repo_id] = {
                "coverage_status": "full_embedded_audio_audited_nonadditive",
                "fresh_hours": repo["locally_fresh_after_text_overlap_hours"],
                "rows": repo["locally_fresh_after_text_overlap_rows"],
                "counted_clean_hours": 0.0,
                "primary_blockers": "accepted_text_overlap,source_provenance,cross_pcm_dedupe,listening,packaging",
                "evidence": str(ARTIFACTS["hf_remaining_small_parquet"]),
            }
    infobay = artifacts["hf_infobay_access"]
    for repo in infobay["rows"]:
        coverage[repo["repo_id"]] = {
            "coverage_status": repo["coverage_status"],
            "fresh_hours": repo["fresh_hours"],
            "rows": repo["audio_file_count"],
            "counted_clean_hours": repo["counted_clean_hours"],
            "primary_blockers": ",".join(repo["blocking_gates"]),
            "evidence": str(ARTIFACTS["hf_infobay_access"]),
        }

    shuffle = artifacts["hf_lilgoose_shuffle"]
    coverage["lilgoose777/nepali_speech_english_translation_shuffle_dataset"] = {
        "coverage_status": "full_embedded_audio_audited_not_counted",
        "fresh_hours": shuffle["estimated_locally_fresh_after_text_overlap_hours"],
        "rows": shuffle["sample_rows"],
        "counted_clean_hours": 0.0,
        "primary_blockers": "source_provenance,audio_quality,listening,packaging",
        "evidence": str(ARTIFACTS["hf_lilgoose_shuffle"]),
    }

    pujan = artifacts["hf_pujan"]
    coverage["pujanpaudel/nepali_speech_to_text"] = {
        "coverage_status": "full_materialized_candidate_blocked",
        "fresh_hours": pujan["effective_candidate_hours"],
        "rows": pujan["k2_full_materialization"].get("rows_written", 0),
        "counted_clean_hours": pujan["counted_clean_hours"],
        "primary_blockers": ",".join(pujan["blocking_gates"]),
        "evidence": str(ARTIFACTS["hf_pujan"]),
    }

    coverage["rishi70612/cleaned-nepali-asr-dataset"] = {
        "coverage_status": "sampled_exact_text_overlap_100pct",
        "fresh_hours": 0.0,
        "rows": "",
        "counted_clean_hours": 0.0,
        "primary_blockers": "nonadditive_sample_text_overlap,license_policy,full_pcm_dedupe,listening,packaging",
        "evidence": str(ARTIFACTS["hf_firoj_whisper_overlap"]),
    }

    bibek = artifacts["hf_bibek"]
    coverage["Bibek1129/nepali-number-speech-to-text"] = {
        "coverage_status": "narrow_domain_candidate_blocked",
        "fresh_hours": bibek["estimated_locally_fresh_after_text_overlap_hours"],
        "rows": bibek["metadata_rows"],
        "counted_clean_hours": bibek["counted_clean_hours"],
        "primary_blockers": ",".join(bibek["blocking_gates"]),
        "evidence": str(ARTIFACTS["hf_bibek"]),
    }

    biplov = artifacts["hf_biplov"]
    coverage["biplov-thapa/nepali-tts-streamable"] = {
        "coverage_status": "full_materialized_candidate_blocked",
        "fresh_hours": biplov["effective_unique_audio_hours"],
        "rows": biplov["metadata_rows"],
        "counted_clean_hours": biplov["counted_clean_hours"],
        "primary_blockers": ",".join(biplov["blocking_gates"]),
        "evidence": str(ARTIFACTS["hf_biplov"]),
    }

    female = artifacts["hf_firoj_female"]
    coverage["Firoj112/highquality_nepali_female_asr"] = {
        "coverage_status": "sampled_duration_text_overlap_not_counted",
        "fresh_hours": female["estimated_locally_fresh_after_text_overlap_hours"],
        "rows": female["sample_rows"],
        "counted_clean_hours": female["counted_clean_hours"],
        "primary_blockers": "sample_only,missing_license,full_pcm_dedupe,listening,packaging",
        "evidence": str(ARTIFACTS["hf_firoj_female"]),
        "gross_estimated_hours": female["estimated_duration_hours"],
    }

    kshitiz = artifacts["hf_kshitiz"]
    coverage["kshitizzzzzzz/Nepali_ASR_Data"] = {
        "coverage_status": "full_materialized_zero_fresh",
        "fresh_hours": kshitiz["effective_candidate_hours"],
        "rows": kshitiz["effective_candidate_rows"],
        "counted_clean_hours": kshitiz["counted_clean_hours"],
        "primary_blockers": ",".join(kshitiz["blocking_gates"]),
        "evidence": str(ARTIFACTS["hf_kshitiz"]),
    }

    maharjan = artifacts["hf_maharjan"]
    for repo_id in [
        "maharjanabeeral/nepali-asr",
        "maharjanabeeral/nepali-asr-dataset",
        "maharjanabeeral/new-nepali-asr-dataset",
    ]:
        coverage[repo_id] = {
            "coverage_status": "cluster_full_audited_missing_license",
            "fresh_hours": maharjan["unique_pcm_fresh_after_text_overlap_hours_first_seen"],
            "rows": maharjan["unique_pcm_fresh_after_text_overlap_hashes"],
            "counted_clean_hours": 0.0,
            "primary_blockers": "missing_license,source_provenance,listening,packaging",
            "evidence": f"{ARTIFACTS['hf_maharjan']};{ARTIFACTS['hf_maharjan_source']}",
            "additive_key": "maharjanabeeral_cluster",
        }

    shunya = artifacts["hf_shunyalabs"]
    coverage["shunyalabs/nepali-speech-dataset"] = {
        "coverage_status": "full_materialized_candidate_blocked",
        "fresh_hours": shunya["effective_candidate_hours"],
        "rows": shunya["metadata_rows"],
        "counted_clean_hours": shunya["counted_clean_hours"],
        "primary_blockers": ",".join(shunya["blocking_gates"]),
        "evidence": str(ARTIFACTS["hf_shunyalabs"]),
    }

    matrix_items = {row["item"] for row in matrix["rows"]}
    rows: list[dict[str, Any]] = []
    for lead in lead_rows:
        repo_id = lead["repo_id"]
        row = {
            "repo_id": repo_id,
            "classification": lead["classification"],
            "triage_priority": int(lead["triage_priority"]),
            "private": lead["private"],
            "gated": lead["gated"],
            "downloads": lead["downloads"],
            "license_tag": license_from_tags(lead["tags"]),
            "coverage_status": "lead_only_not_audited",
            "fresh_hours": 0.0,
            "rows": "",
            "counted_clean_hours": 0.0,
            "primary_blockers": "schema_duration_audit,license_source_provenance,dedupe,listening,packaging",
            "evidence": str(args.leads),
            "additive_key": repo_id,
            "in_candidate_gate_matrix": False,
        }
        row.update(coverage.get(repo_id, {}))
        row.setdefault("additive_key", repo_id)
        repo_slug = repo_id.lower().replace("/", "_").replace("-", "_")
        row["in_candidate_gate_matrix"] = any(repo_slug in item.lower().replace("-", "_") for item in matrix_items)
        rows.append(row)

    rows.sort(key=lambda row: (-row["triage_priority"], str(row["coverage_status"]), str(row["repo_id"]).lower()))
    audited_or_sampled_rows = sum(1 for row in rows if row["coverage_status"] != "lead_only_not_audited")
    lead_only_rows = [row for row in rows if row["coverage_status"] == "lead_only_not_audited"]
    additive_hours_by_key: dict[str, float] = {}
    for row in rows:
        additive_key = str(row["additive_key"])
        additive_hours_by_key[additive_key] = max(additive_hours_by_key.get(additive_key, 0.0), float(row["fresh_hours"] or 0))
    full_or_sample_fresh_hours = round(sum(additive_hours_by_key.values()), 6)
    counted_clean_hours = round(sum(float(row["counted_clean_hours"] or 0) for row in rows), 6)

    fields = [
        "repo_id",
        "classification",
        "triage_priority",
        "private",
        "gated",
        "downloads",
        "license_tag",
        "coverage_status",
        "fresh_hours",
        "rows",
        "counted_clean_hours",
        "primary_blockers",
        "additive_key",
        "in_candidate_gate_matrix",
        "evidence",
    ]
    write_tsv(args.out_tsv, rows, fields)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_leads": str(args.leads),
        "source_matrix": str(args.matrix),
        "lead_rows": len(rows),
        "audited_or_sampled_rows": audited_or_sampled_rows,
        "lead_only_rows": len(lead_only_rows),
        "full_or_sample_fresh_hours_not_counted": full_or_sample_fresh_hours,
        "counted_clean_hours": counted_clean_hours,
        "lead_only_repo_ids": [row["repo_id"] for row in lead_only_rows],
        "rows": rows,
        "counting_rule": (
            "Coverage rows are discovery/accounting only. Fresh hours remain 0 counted clean hours until "
            "license/source provenance, full materialization where needed, exact PCM/text dedupe, listening, "
            "and final TTS packaging pass."
        ),
        "known_holes": [
            "Lead-only rows still need schema/duration access audits before any hour estimate.",
            "Sampled rows are not full duration/materialization audits.",
            "HF license tags may not prove upstream audio rights.",
            "No HF lead contributes final TTS-base hours today.",
        ],
        "additive_accounting_note": "Maharjanabeeral rows are one duplicate cluster and are counted once in full_or_sample_fresh_hours_not_counted.",
        "source_artifacts": {key: str(path) for key, path in ARTIFACTS.items() if path.exists()},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# HF lead coverage matrix",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"High-priority HF leads: **{summary['lead_rows']}**. Audited or sampled: **{audited_or_sampled_rows}**. Lead-only: **{len(lead_only_rows)}**. Counted clean hours: **{counted_clean_hours}h**.",
        "",
        "Lead-only repos needing next audit: " + (", ".join(summary["lead_only_repo_ids"]) or "none"),
        "",
        *table(
            ["Repo", "Priority", "Coverage", "Fresh h", "Counted h", "Blockers"],
            [
                [
                    row["repo_id"],
                    row["triage_priority"],
                    row["coverage_status"],
                    row["fresh_hours"],
                    row["counted_clean_hours"],
                    row["primary_blockers"],
                ]
                for row in rows
            ],
        ),
        "",
        "Counting rule: " + summary["counting_rule"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
