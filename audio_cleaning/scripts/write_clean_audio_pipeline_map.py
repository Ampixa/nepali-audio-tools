#!/usr/bin/env python3
"""Write a source-of-truth map of the existing clean-audio pipeline."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
LOCAL_PIPELINE_ROOT = Path("/Users/cdjk/github/llm/nepal-asr")
CATALOG = ROOT / "catalog"
DEFAULT_CANDIDATE_POOL = CATALOG / "tts_candidate_pool_rollup_20260613.json"
DEFAULT_RUNBOOK = CATALOG / "tts_listening_review_runbook_20260613.md"
DEFAULT_K2_INVENTORY = CATALOG / "k2_cleaner_deployment_inventory_20260613.json"
DEFAULT_OUT = CATALOG / "clean_audio_pipeline_map_20260613.md"

PIPELINE_STEPS = [
    (
        "source inventory and source policy",
        [
            "scripts/youtube_caption_inventory.py",
            "scripts/youtube_apply_source_policy.py",
            "scripts/youtube_make_review_sample_plan.py",
            "scripts/youtube_make_channel_bulk_plan.py",
        ],
        "Select only native/original Nepali caption sources and reject music, TV, comedy, short clips, documentaries, promos, and known unstable channels.",
    ),
    (
        "download and caption segmentation",
        [
            "scripts/youtube_caption_segments.py",
            "scripts/clean_youtube_caption_manifest.py",
            "scripts/youtube_build_download_plan.py",
        ],
        "Turn YouTube captions/audio into short trainable rows, then clean timing/text/script issues before audio gates.",
    ),
    (
        "audio event and diarization gates",
        [
            "scripts/score_audio_events_ast.py",
            "scripts/diarize_youtube_manifest.py",
            "scripts/summarize_diarization_progress.py",
        ],
        "Reject music/noise-heavy chunks and require effectively single-speaker retained segments.",
    ),
    (
        "promotion, audit, and handoff",
        [
            "scripts/promote_tts_clean_youtube_manifest.py",
            "scripts/audit_tts_clean_manifest.py",
            "scripts/export_tts_clean_samples.py",
            "scripts/build_tts_clean_handoff_report.py",
            "scripts/build_tts_listening_review_index.py",
        ],
        "Promote machine-clean rows, audit invariants, export listening samples, and create durable handoff summaries.",
    ),
    (
        "k2 runners",
        [
            "scripts/run_tts_youtube_broader_discovery_inventory_k2.sh",
            "scripts/run_tts_youtube_broader_review_plan_k2.sh",
            "scripts/run_tts_youtube_candidate_deep_inventory_k2.sh",
            "scripts/run_tts_youtube_discovery_extra_candidate_bulk_combined_k2.sh",
            "scripts/run_tts_youtube_download_extract_k2.sh",
            "scripts/run_tts_youtube_finalize_strict_k2.sh",
            "scripts/watch_tts_youtube_broader_progress_k2.sh",
        ],
        "Production launch/watch scripts for k2/T9. Guarded candidate runs must not be launched without explicit approval.",
    ),
    (
        "optional local sync helpers",
        [
            "scripts/pull_tts_youtube_broader_artifacts_k2.sh",
        ],
        "Convenience pull helper for bringing remote artifacts back locally. Missing status does not block k2 cleaning because artifacts are still inventoried by the reporting layer.",
    ),
]

TEST_FILES = [
    "tests/test_youtube_caption_segments.py",
    "tests/test_clean_youtube_caption_manifest.py",
    "tests/test_youtube_apply_source_policy.py",
    "tests/test_diarize_youtube_manifest.py",
    "tests/test_promote_tts_clean_youtube_manifest.py",
    "tests/test_audit_tts_clean_manifest.py",
    "tests/test_export_tts_clean_samples.py",
    "tests/test_build_tts_clean_handoff_report.py",
    "tests/test_build_tts_listening_review_index.py",
]

K2_ROOT = "/Volumes/T9/asr_work"
K2_PIPELINE_ROOT = "/Volumes/T9/asr_work/g2p_asr_tools/ASR"
K2_VENV = "/Volumes/T9/asr_work/venvs/tts_clean/bin/python"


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


def exists_mark(path: Path) -> str:
    return "yes" if path.exists() else "missing"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pipeline-root", type=Path, default=LOCAL_PIPELINE_ROOT)
    parser.add_argument("--candidate-pool", type=Path, default=DEFAULT_CANDIDATE_POOL)
    parser.add_argument("--listening-runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--k2-inventory", type=Path, default=DEFAULT_K2_INVENTORY)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    candidate_pool = read_json(args.candidate_pool)
    k2_inventory = read_json(args.k2_inventory) if args.k2_inventory.exists() else {}
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")

    lines: list[str] = [
        "# Clean audio pipeline map",
        "",
        f"Generated: {generated_at}",
        "",
        "## Answer",
        "",
        "The cleaner pipeline already exists. Use the `nepal-asr` scripts as the source implementation and the k2 deployed copy under `/Volumes/T9/asr_work/g2p_asr_tools/ASR` for production T9 runs. The local `audio_cleaning` scripts are the reporting, verification, public-source audit, listening queue, and accounting layer around those production artifacts.",
        "",
        "## Pipeline stages",
        "",
        *table(
            ["Stage", "Local implementation", "Present", "Purpose"],
            [
                [
                    stage,
                    "<br>".join(files),
                    "<br>".join(exists_mark(args.pipeline_root / f) for f in files),
                    purpose,
                ]
                for stage, files, purpose in PIPELINE_STEPS
            ],
        ),
        "",
        "## Tests covering the cleaner",
        "",
        *table(
            ["Test", "Present"],
            [[test, exists_mark(args.pipeline_root / test)] for test in TEST_FILES],
        ),
        "",
        "## k2 deployment",
        "",
        *table(
            ["Item", "Path / value"],
            [
                ["k2 work root", K2_ROOT],
                ["deployed pipeline root", K2_PIPELINE_ROOT],
                ["TTS cleaner venv", K2_VENV],
                ["last inventory host", k2_inventory.get("host", "not inventoried")],
                ["pipeline root status", k2_inventory.get("pipeline_root_status", "not inventoried")],
                ["venv status", k2_inventory.get("venv_status", "not inventoried")],
                ["T9 available KiB", k2_inventory.get("t9_available_kib", "not inventoried")],
                ["required runtime files present", f"{k2_inventory.get('present_file_count', 'n/a')} / {k2_inventory.get('expected_file_count', 'n/a')}"],
                ["optional helper files present", f"{k2_inventory.get('optional_present_file_count', 'n/a')} / {k2_inventory.get('optional_file_count', 'n/a')}"],
                ["expected handoffs present", f"{k2_inventory.get('present_handoff_count', 'n/a')} / {k2_inventory.get('expected_handoff_count', 'n/a')}"],
                ["current handoff root", f"{K2_ROOT}/tts_handoffs"],
                ["guarded candidate pool", "candidate_after_listening_combined"],
                ["guarded candidate hours", candidate_pool["guarded_estimated_candidate_hours"]],
            ],
        ),
        "",
        "Live k2 inventory notes:",
        "",
        *(
            [
                "- Missing expected k2 file(s): "
                + ", ".join(row["path"] for row in k2_inventory.get("files", []) if row.get("status") != "present")
                + "."
            ]
            if any(row.get("status") != "present" for row in k2_inventory.get("files", []))
            else ["- All required k2 cleaner runtime files were present at last inventory."]
        ),
        *(
            [
                "- Missing optional k2 helper(s): "
                + ", ".join(row["path"] for row in k2_inventory.get("optional_files", []) if row.get("status") != "present")
                + ". These are local sync conveniences, not remote cleaning gates."
            ]
            if any(row.get("status") != "present" for row in k2_inventory.get("optional_files", []))
            else ["- All optional k2 helper files were present at last inventory."]
        ),
        *(
            ["- All expected current k2 handoff summaries were present at last inventory."]
            if k2_inventory.get("missing_handoff_count") == 0
            else [
                "- Missing expected k2 handoff(s): "
                + ", ".join(row["name"] for row in k2_inventory.get("handoffs", []) if row.get("status") != "present")
            ]
        ),
        "",
        "Known current k2 handoff directories:",
        "",
        "- `/Volumes/T9/asr_work/tts_handoffs/broader_remaining_after_batch2_20260613_dedup_text_clean_20260613`",
        "- `/Volumes/T9/asr_work/tts_handoffs/broader_review_v1_dedup_text_clean_20260613`",
        "- `/Volumes/T9/asr_work/tts_handoffs/candidate_deep_dedup_text_clean_20260613`",
        "- `/Volumes/T9/asr_work/tts_handoffs/podcast_extra_20260613_dedup_text_clean_20260613`",
        "- `/Volumes/T9/asr_work/tts_handoffs/podcast_extra_incremental_dabali_20260613_dedup_text_clean_20260613`",
        "- `/Volumes/T9/asr_work/tts_handoffs/broader_batch2_after_active90_dedup_text_clean_20260613`",
        "",
        "## Current accounting interface",
        "",
        f"- Candidate-pool rollup: `{args.candidate_pool}`",
        f"- Listening-review runbook: `{args.listening_runbook}`",
        f"- k2 cleaner deployment inventory: `{args.k2_inventory}`",
        "- Status report: `audio_cleaning/catalog/clean_audio_status_report_20260613.md`",
        "",
        "Current counts from the candidate-pool rollup:",
        "",
        *table(
            ["Counter", "Hours / rows"],
            [
                ["verified TTS silver hours", candidate_pool["verified_tts_silver_hours"]],
                ["verified TTS silver rows", candidate_pool["verified_tts_silver_rows"]],
                ["final TTS-base-ready hours", candidate_pool["final_tts_base_ready_hours"]],
                ["active k2 gate candidate hours", candidate_pool["active_gate_candidate_hours"]],
                ["metadata-ready candidate hours", candidate_pool["metadata_ready_candidate_hours"]],
                ["guarded estimated candidate hours", candidate_pool["guarded_estimated_candidate_hours"]],
            ],
        ),
        "",
        "## Use rule",
        "",
        "Do not create a parallel cleaner unless a specific gate is missing. For new YouTube/podcast data, use the production `nepal-asr` source-policy -> caption-clean -> AST/audio-event -> diarization -> promotion -> audit -> listening/handoff path. For accounting, only trust the generated `audio_cleaning/catalog/*rollup*`, path summary, and validator outputs.",
        "",
        "The guarded `candidate_after_listening_combined` pool remains disabled unless explicitly approved and launched with the remote `ACK_LISTENING_REVIEW=1` guard.",
        "",
    ]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
