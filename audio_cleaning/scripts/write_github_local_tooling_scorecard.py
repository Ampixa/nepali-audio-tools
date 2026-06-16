#!/usr/bin/env python3
"""Summarize GitHub/local audio sources versus local cleaner tooling."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
LLM_ROOT = ROOT.parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_GITHUB_INDEX = CATALOG / "github_audio_index_audit_20260613" / "summary.json"
DEFAULT_GITHUB_OPPORTUNITY = CATALOG / "github_audio_opportunity_rollup_20260614.json"
DEFAULT_K2_INVENTORY = CATALOG / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_YOUTUBE_PIPELINE = CATALOG / "youtube_podcast_pipeline_readiness_20260614.json"
DEFAULT_AUDIO_AUTOMATION = CATALOG / "audio_clean_automation_scorecard_20260615.json"
DEFAULT_OUT_JSON = CATALOG / "github_local_tooling_scorecard_20260615.json"
DEFAULT_OUT_TSV = CATALOG / "github_local_tooling_scorecard_20260615.tsv"
DEFAULT_OUT_MD = CATALOG / "github_local_tooling_scorecard_20260615.md"

LOCAL_REPOS = [
    {
        "repo": "nepal-asr",
        "class": "production_cleaner_source",
        "path": LLM_ROOT / "nepal-asr",
        "required_scripts": [
            "youtube_caption_inventory.py",
            "youtube_caption_segments.py",
            "clean_youtube_caption_manifest.py",
            "youtube_build_download_plan.py",
            "score_audio_events_ast.py",
            "diarize_youtube_manifest.py",
            "promote_tts_clean_youtube_manifest.py",
            "audit_tts_clean_manifest.py",
            "build_tts_clean_handoff_report.py",
            "run_tts_youtube_clean_promotion_k2.sh",
        ],
        "role": "canonical YouTube/podcast cleaner, diarization, promotion, and k2 handoff implementation",
    },
    {
        "repo": "nepal-audio-cleaning",
        "class": "enhancement_tooling",
        "path": LLM_ROOT / "nepal-audio-cleaning",
        "required_scripts": [
            "apply_noisereduce.py",
            "build_audio_text_pairs.py",
            "run_diarize_tts_segments.py",
            "run_mini_bsroformer_v2.py",
        ],
        "role": "diagnostic/enhancement and audio-text helper tooling",
    },
    {
        "repo": "g2p",
        "class": "tts_and_denoise_tooling",
        "path": LLM_ROOT / "g2p",
        "required_scripts": [
            "dfn3_denoise_batch.py",
            "fastconformer_word_timestamps.py",
            "build_tts_review_pack.py",
            "audit_tts_training_audio.py",
            "render_final_gate_packs.py",
        ],
        "role": "DeepFilterNet helper, TTS review/package tooling, and text/audio alignment utilities",
    },
    {
        "repo": "nepal-tts-training",
        "class": "tts_training_tooling",
        "path": LLM_ROOT / "nepal-tts-training",
        "required_scripts": [
            "piper_preprocess.py",
            "piper_train_pl2.py",
            "build_tts_review_pack.py",
            "summarize_tts_review.py",
        ],
        "role": "downstream TTS training/review utilities after clean data is accepted",
    },
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def h(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def local_repo_row(spec: dict[str, Any]) -> dict[str, Any]:
    repo_path = Path(spec["path"])
    scripts = [repo_path / "scripts" / name for name in spec["required_scripts"]]
    present = [path.name for path in scripts if path.exists()]
    missing = [path.name for path in scripts if not path.exists()]
    return {
        "item": spec["repo"],
        "kind": "local_tooling_repo",
        "class": spec["class"],
        "status": "present_ready" if repo_path.exists() and not missing else "missing_required_scripts",
        "candidate_hours": 0.0,
        "counted_clean_hours": 0.0,
        "tooling_present": repo_path.exists() and not missing,
        "required_scripts_present": len(present),
        "required_scripts_expected": len(scripts),
        "missing_scripts": ",".join(missing),
        "role": spec["role"],
        "next_action": "Use as existing tooling; do not treat local repo presence as clean-hour evidence.",
        "evidence": str(repo_path),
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
    parser.add_argument("--github-index", type=Path, default=DEFAULT_GITHUB_INDEX)
    parser.add_argument("--github-opportunity", type=Path, default=DEFAULT_GITHUB_OPPORTUNITY)
    parser.add_argument("--k2-inventory", type=Path, default=DEFAULT_K2_INVENTORY)
    parser.add_argument("--youtube-pipeline", type=Path, default=DEFAULT_YOUTUBE_PIPELINE)
    parser.add_argument("--audio-automation", type=Path, default=DEFAULT_AUDIO_AUTOMATION)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    github_index = read_json(args.github_index)
    github_opportunity = read_json(args.github_opportunity)
    k2_inventory = read_json(args.k2_inventory)
    youtube_pipeline = read_json(args.youtube_pipeline)
    audio_automation = read_json(args.audio_automation)

    rows: list[dict[str, Any]] = [
        {
            "item": "github_indexed_audio_sources",
            "kind": "audio_source",
            "class": "public_github_audio_sources",
            "status": github_opportunity.get("conclusion", ""),
            "candidate_hours": h(github_opportunity.get("total_duration_hours", github_index.get("total_duration_hours", 0))),
            "counted_clean_hours": h(github_opportunity.get("counted_clean_hours", 0)),
            "tooling_present": False,
            "required_scripts_present": "",
            "required_scripts_expected": "",
            "missing_scripts": "",
            "role": "small public GitHub audio datasets discovered from known Nepali indexes",
            "next_action": "Keep at 0h unless a repo later proves license, task fit, transcript pairing, dedupe, listening, and packaging.",
            "evidence": str(args.github_opportunity),
        },
        {
            "item": "k2_deployed_cleaner",
            "kind": "deployed_tooling",
            "class": "production_k2_runtime",
            "status": k2_inventory.get("pipeline_root_status", ""),
            "candidate_hours": 0.0,
            "counted_clean_hours": 0.0,
            "tooling_present": k2_inventory.get("present_file_count") == k2_inventory.get("expected_file_count")
            and k2_inventory.get("present_handoff_count") == k2_inventory.get("expected_handoff_count"),
            "required_scripts_present": k2_inventory.get("present_file_count", ""),
            "required_scripts_expected": k2_inventory.get("expected_file_count", ""),
            "missing_scripts": k2_inventory.get("missing_file_count", ""),
            "role": "production deployed cleaner/handoff runtime on T9/k2",
            "next_action": "Use existing deployment once labels/policy/approval unblock runnable jobs.",
            "evidence": str(args.k2_inventory),
        },
        {
            "item": "youtube_podcast_pipeline",
            "kind": "pipeline_readiness",
            "class": "source_cleaner_readiness",
            "status": youtube_pipeline.get("status", ""),
            "candidate_hours": h(youtube_pipeline.get("guarded_youtube_estimated_clean_hours", 0)),
            "counted_clean_hours": 0.0,
            "tooling_present": bool(youtube_pipeline.get("k2_ready")),
            "required_scripts_present": youtube_pipeline.get("required_runtime_files_present", ""),
            "required_scripts_expected": youtube_pipeline.get("required_runtime_files_expected", ""),
            "missing_scripts": len(youtube_pipeline.get("optional_missing_files", [])),
            "role": "readiness state for mined YouTube/podcast cleaner route",
            "next_action": "Still blocked by labels, policy, or guarded approval; not compute.",
            "evidence": str(args.youtube_pipeline),
        },
        {
            "item": "audio_clean_automation",
            "kind": "automation_evidence",
            "class": "noise_text_speaker_routing",
            "status": audio_automation.get("status", ""),
            "candidate_hours": h(audio_automation.get("machine_proposed_keep_hours", 0)),
            "counted_clean_hours": h(audio_automation.get("automation_countable_clean_hours_now", 0)),
            "tooling_present": True,
            "required_scripts_present": audio_automation.get("tool_count", ""),
            "required_scripts_expected": audio_automation.get("tool_count", ""),
            "missing_scripts": "",
            "role": "consolidated non-human clean-audio/text/enhancement evidence",
            "next_action": "Use as routing evidence; policy/audit exports still decide counting.",
            "evidence": str(args.audio_automation),
        },
    ]
    rows.extend(local_repo_row(spec) for spec in LOCAL_REPOS)

    local_tooling_ready = all(row["tooling_present"] for row in rows if row["kind"] == "local_tooling_repo")
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_github_local_tooling_scorecard_not_acceptance",
        "github_audio_source_hours": h(github_opportunity.get("total_duration_hours", 0)),
        "github_audio_counted_clean_hours": h(github_opportunity.get("counted_clean_hours", 0)),
        "github_general_clean_base_candidate_hours": h(github_opportunity.get("general_clean_base_candidate_hours", 0)),
        "local_tooling_repos": len(LOCAL_REPOS),
        "local_tooling_ready": local_tooling_ready,
        "k2_deployment_ready": rows[1]["tooling_present"],
        "youtube_pipeline_status": youtube_pipeline.get("status", ""),
        "guarded_youtube_candidate_hours": h(youtube_pipeline.get("guarded_youtube_estimated_clean_hours", 0)),
        "audio_automation_machine_keep_hours": h(audio_automation.get("machine_proposed_keep_hours", 0)),
        "counted_clean_hours": 0.0,
        "rows": rows,
        "counting_rule": "GitHub/local tooling presence counts 0 clean hours. GitHub audio sources are too small/unfit today; local repos and k2 deployment are tooling evidence only.",
        "known_holes": [
            "This does not search all of GitHub; it summarizes current known indexed Nepali audio repos plus local tooling.",
            "Tooling readiness does not replace source/license proof, clean-audio sampling, diarization, labels, dedupe, packaging, or final acceptance.",
            "Guarded YouTube/podcast routes are still blocked by explicit approval or human/policy gates.",
        ],
        "source_artifacts": {
            "github_index": str(args.github_index),
            "github_opportunity": str(args.github_opportunity),
            "k2_inventory": str(args.k2_inventory),
            "youtube_pipeline": str(args.youtube_pipeline),
            "audio_automation": str(args.audio_automation),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(
        args.out_tsv,
        rows,
        [
            "item",
            "kind",
            "class",
            "status",
            "candidate_hours",
            "counted_clean_hours",
            "tooling_present",
            "required_scripts_present",
            "required_scripts_expected",
            "missing_scripts",
            "next_action",
            "evidence",
        ],
    )
    md = [
        "# GitHub/local tooling scorecard",
        "",
        f"Status: **{summary['status']}**",
        "",
        f"GitHub indexed audio source hours: **{summary['github_audio_source_hours']}h**",
        f"GitHub counted clean hours: **{summary['github_audio_counted_clean_hours']}h**",
        f"Local tooling ready: **{summary['local_tooling_ready']}**",
        f"k2 deployment ready: **{summary['k2_deployment_ready']}**",
        "",
        *line_table(
            ["Item", "Kind", "Status", "Candidate h", "Counted h", "Tooling", "Scripts"],
            [
                [
                    row["item"],
                    row["kind"],
                    row["status"],
                    row["candidate_hours"],
                    row["counted_clean_hours"],
                    row["tooling_present"],
                    f"{row['required_scripts_present']} / {row['required_scripts_expected']}",
                ]
                for row in rows
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"out_json": str(args.out_json), "status": summary["status"], "local_tooling_ready": local_tooling_ready}, indent=2))


if __name__ == "__main__":
    main()
