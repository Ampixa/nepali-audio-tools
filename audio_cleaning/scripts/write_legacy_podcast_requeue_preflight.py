#!/usr/bin/env python3
"""Write a conservative legacy-podcast requeue preflight and k2 plan."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_INPUTS = [
    ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_metadata_20x_high.jsonl",
    ROOT / "manifests" / "bronze" / "youtube_podcast_bronze_metadata_the_doers_100.jsonl",
]
DEFAULT_AUDIT = CATALOG / "legacy_podcast_fresh_ceiling_audit_20260614.json"
DEFAULT_OUT_DIR = CATALOG / "k2_legacy_podcast_requeue_20260614"
DEFAULT_OUT_JSON = CATALOG / "legacy_podcast_requeue_preflight_20260614.json"
DEFAULT_OUT_MD = CATALOG / "legacy_podcast_requeue_preflight_20260614.md"


PLAN_PATHS = [
    CATALOG / "k2_broader_review_audio_v1_20260612" / "plan.review_sample.jsonl",
    CATALOG / "k2_broader_review_batch2_after_active90_20260612" / "plan.review_sample_broader_batch2_after_active90.jsonl",
    CATALOG / "k2_broader_remaining_after_batch2_20260613" / "plan.broader_remaining_after_batch2.jsonl",
    CATALOG / "k2_candidate_deep_20260612" / "plan.candidate_after_listening_deep.jsonl",
    CATALOG / "k2_candidate_after_listening_combined_20260612" / "plan.candidate_after_listening_bulk_combined.jsonl",
    CATALOG / "k2_podcast_extra_gate_20260613" / "plan.podcast_extra_gate.jsonl",
    CATALOG / "k2_podcast_extra_incremental_dabali_20260613" / "plan.podcast_extra_incremental_dabali.jsonl",
]


STRICT_HANDOFF_SUMMARIES = [
    CATALOG / "k2_handoff_summaries_20260612" / "no_girish_handoff_summary.json",
    CATALOG / "k2_handoff_summaries_20260612" / "clean500_download_v1_handoff_summary.json",
    CATALOG / "k2_handoff_summaries_20260612" / "tierb_handoff_summary.json",
]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def split_langs(value: str) -> list[str]:
    out: list[str] = []
    for item in value.split(","):
        item = item.strip()
        if item and item not in out:
            out.append(item)
    return out


def native_nepali(row: dict[str, Any]) -> bool:
    native = set(split_langs(str(row.get("native_auto_caption_langs") or "")))
    manual = set(split_langs(str(row.get("manual_caption_langs") or "")))
    return bool((native | manual) & {"ne", "ne-NP", "ne-IN", "ne-orig"})


def planned_video_ids() -> set[str]:
    ids: set[str] = set()
    for path in PLAN_PATHS:
        for row in read_jsonl(path):
            video_id = str(row.get("video_id") or "")
            if video_id:
                ids.add(video_id)
    return ids


def strict_channel_hours() -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for path in STRICT_HANDOFF_SUMMARIES:
        if not path.exists():
            continue
        data = read_json(path)
        for channel, item in (data.get("channels") or {}).items():
            out[channel] += float((item.get("pass") or {}).get("hours") or 0.0)
    return {channel: round(hours, 6) for channel, hours in out.items()}


def classify_row(channel: str, video_id: str, planned_ids: set[str], strict_hours_by_channel: dict[str, float]) -> str:
    if video_id in planned_ids:
        return "already_in_current_plan"
    if channel == "Sushant Pradhan":
        return "exclude_channel_already_accepted_asr"
    if channel == "The Doers":
        return "exclude_channel_old_strict_tts_overlap"
    if strict_hours_by_channel.get(channel, 0.0) > 0:
        return "blocked_old_strict_channel_overlap_needs_video_level_dedupe"
    return "conservative_requeue_candidate"


def plan_row(row: dict[str, Any], index: int, cumulative_hours: float) -> dict[str, Any]:
    duration_hours = float(row["duration_hours"])
    native_langs = split_langs(str(row.get("native_auto_caption_langs") or ""))
    manual_langs = split_langs(str(row.get("manual_caption_langs") or ""))
    auto_langs = list(native_langs)
    if "ne" in native_langs and "ne-orig" not in auto_langs:
        auto_langs.append("ne-orig")
    caption_pick = "ne-orig" if {"ne", "ne-orig"} & set(native_langs + manual_langs) else "ne"
    return {
        "video_id": row["video_id"],
        "url": row.get("source_url") or row.get("webpage_url") or f"https://www.youtube.com/watch?v={row['video_id']}",
        "channel": row["channel"],
        "channel_id": row.get("channel_id") or "",
        "title": row.get("title") or "",
        "duration_sec": int(round(duration_hours * 3600)),
        "manual_subtitle_langs": manual_langs,
        "auto_caption_langs": auto_langs,
        "caption_class": "auto_caption",
        "asr_use": "bronze_at_ingestion_promote_to_silver_after_alignment_and_committee_agreement",
        "selected": True,
        "duration_hours": round(duration_hours, 6),
        "caption_pick": caption_pick,
        "caption_prefixes": ["ne"],
        "duration_ok": True,
        "tts_source_policy_version": "2026-06-14",
        "tts_source_policy_decision": "review",
        "tts_source_policy_reasons": ["legacy_podcast_conservative_requeue_candidate"],
        "tts_source_tier": "C",
        "tts_source_type": "podcast/legacy_requeue",
        "drop_intro_sec": 90.0,
        "drop_outro_sec": 90.0,
        "caption_pick_kind": "auto",
        "selected_index": index,
        "cumulative_selected_hours": round(cumulative_hours, 6),
        "metadata_probe_native_auto_caption_langs": native_langs,
        "metadata_probe_video_language": row.get("video_language", ""),
        "metadata_probe_upload_date": row.get("upload_date", ""),
        "metadata_probe_counted_tts_silver_hours": 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    audit = read_json(args.audit)
    planned_ids = planned_video_ids()
    strict_hours_by_channel = strict_channel_hours()
    by_video: dict[str, dict[str, Any]] = {}
    for path in DEFAULT_INPUTS:
        for row in read_jsonl(path):
            video_id = str(row.get("video_id") or "")
            if not video_id or row.get("error") or not native_nepali(row):
                continue
            current = by_video.get(video_id)
            if current is None or str(path).endswith("the_doers_100.jsonl"):
                item = dict(row)
                item["source_file"] = str(path)
                item["duration_hours"] = round(float(item.get("duration_hours") or 0.0), 6)
                item["status"] = classify_row(str(item.get("channel") or ""), video_id, planned_ids, strict_hours_by_channel)
                item["old_strict_channel_hours"] = strict_hours_by_channel.get(str(item.get("channel") or ""), 0.0)
                by_video[video_id] = item

    video_rows = sorted(by_video.values(), key=lambda row: (row["status"], row.get("channel") or "", -float(row["duration_hours"])))
    requeue_rows = [row for row in video_rows if row["status"] == "conservative_requeue_candidate"]
    blocked_old_strict_rows = [row for row in video_rows if row["status"] == "blocked_old_strict_channel_overlap_needs_video_level_dedupe"]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    plan_rows: list[dict[str, Any]] = []
    cumulative = 0.0
    for index, row in enumerate(sorted(requeue_rows, key=lambda row: (-float(row["duration_hours"]), row["channel"], row["video_id"])), start=1):
        cumulative += float(row["duration_hours"])
        plan_rows.append(plan_row(row, index, cumulative))

    plan_jsonl = args.out_dir / "plan.legacy_podcast_requeue_conservative.jsonl"
    plan_tsv = args.out_dir / "plan.legacy_podcast_requeue_conservative.tsv"
    summary_tsv = args.out_dir / "plan.legacy_podcast_requeue_conservative.summary.tsv"
    run_script = args.out_dir / "run_legacy_podcast_requeue_conservative_k2.sh"
    runbook = args.out_dir / "verification_runbook_20260614.md"

    with plan_jsonl.open("w", encoding="utf-8") as f:
        for row in plan_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    write_tsv(
        plan_tsv,
        plan_rows,
        [
            "selected_index",
            "video_id",
            "channel",
            "channel_id",
            "duration_sec",
            "duration_hours",
            "caption_pick",
            "tts_source_tier",
            "cumulative_selected_hours",
            "title",
            "url",
        ],
    )

    by_channel: dict[str, dict[str, Any]] = defaultdict(lambda: {"videos": 0, "hours": 0.0})
    for row in plan_rows:
        item = by_channel[row["channel"]]
        item["videos"] += 1
        item["hours"] += float(row["duration_hours"])
    summary_rows = [
        {"channel": channel, "videos": item["videos"], "hours": round(item["hours"], 6)}
        for channel, item in sorted(by_channel.items(), key=lambda kv: (-kv[1]["hours"], kv[0]))
    ]
    summary_rows.append(
        {
            "channel": "__total__",
            "videos": len(plan_rows),
            "hours": round(sum(float(row["duration_hours"]) for row in plan_rows), 6),
        }
    )
    write_tsv(summary_tsv, summary_rows, ["channel", "videos", "hours"])

    run_script.write_text(
        """#!/usr/bin/env bash
set -euo pipefail

if [ "${ACK_LEGACY_PODCAST_REQUEUE:-0}" != "1" ]; then
  echo "Refusing to run without ACK_LEGACY_PODCAST_REQUEUE=1" >&2
  exit 2
fi

if [ -f "${HOME}/.hf_token_env" ]; then
  source "${HOME}/.hf_token_env"
fi

TOOLS="${TOOLS:-/Volumes/T9/asr_work/g2p_asr_tools}"
ROOT="${ROOT:-/Volumes/T9/asr_work/tts_youtube_legacy_podcast_requeue_20260614}"
PY="${PY:-/Volumes/T9/asr_work/conda/youtube_ingest/bin/python}"
PYANNOTE_PY="${PYANNOTE_PY:-/Volumes/T9/asr_work/venvs/tts_clean/bin/python}"
AUDIO_EVENT_PY="${AUDIO_EVENT_PY:-/Volumes/T9/asr_work/venvs/tts_clean/bin/python}"

PLAN="${PLAN:-${ROOT}/plan_v1/plan.legacy_podcast_requeue_conservative.jsonl}"
RAW="${RAW:-${ROOT}/legacy_podcast_requeue_audio_v1/raw}"
FIXED="${FIXED:-${ROOT}/legacy_podcast_requeue_audio_v1_neorig_wordtimed_fixed120}"
WORK="${WORK:-${FIXED}/tts_clean_legacy_podcast_requeue_ast_diarized}"
LOG_DIR="${ROOT}/logs"

mkdir -p "$LOG_DIR"
export PATH="/Volumes/T9/asr_work/deno/bin:$(dirname "$PY"):$PATH"
export PYTHONPATH="$TOOLS"

printf "[%s] legacy_podcast_requeue start plan=%s raw=%s fixed=%s work=%s\\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$PLAN" "$RAW" "$FIXED" "$WORK"

ROOT="$ROOT" \\
PLAN="$PLAN" \\
RAW="$RAW" \\
FIXED="$FIXED" \\
JOBS="${JOBS:-4}" \\
"$TOOLS/ASR/scripts/run_tts_youtube_download_extract_k2.sh"

ROOT="$ROOT" \\
SOURCE_DIR="$FIXED" \\
SOURCE_MANIFEST="$FIXED/manifests/youtube_caption_segments.tts_source_filtered.cleaned.jsonl" \\
RAW_VIDEOS="$RAW/videos" \\
WORK="$WORK" \\
PY="$PY" \\
PYANNOTE_PY="$PYANNOTE_PY" \\
AUDIO_EVENT_PY="$AUDIO_EVENT_PY" \\
RUN_AUDIO_EVENTS=1 \\
RUN_DIARIZATION=1 \\
RUN_AUDIT=1 \\
AUDIT_MIN_HOURS=0 \\
"$TOOLS/ASR/scripts/run_tts_youtube_clean_promotion_k2.sh"

printf "[%s] legacy_podcast_requeue complete\\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
""",
        encoding="utf-8",
    )
    run_script.chmod(0o755)

    runbook.write_text(
        "\n".join(
            [
                "# Legacy podcast conservative requeue runbook",
                "",
                "This plan is prepared but not launched. It requires `ACK_LEGACY_PODCAST_REQUEUE=1` on k2.",
                "",
                "## Plan",
                "",
                f"- Conservative plan: `{plan_jsonl}`",
                f"- Candidate videos: `{len(plan_rows)}`",
                f"- Candidate gross hours: `{round(sum(float(row['duration_hours']) for row in plan_rows), 6)}`",
                f"- Blocked old-strict overlap review videos: `{len(blocked_old_strict_rows)}`",
                f"- Blocked old-strict overlap review hours: `{round(sum(float(row['duration_hours']) for row in blocked_old_strict_rows), 6)}`",
                "",
                "## k2 launch shape",
                "",
                "Copy the conservative plan to `$ROOT/plan_v1/plan.legacy_podcast_requeue_conservative.jsonl`, then launch:",
                "",
                "```bash",
                "ACK_LEGACY_PODCAST_REQUEUE=1 nohup $ROOT/logs/run_legacy_podcast_requeue_conservative_k2.sh > $ROOT/logs/legacy_podcast_requeue_20260614.nohup.log 2>&1 &",
                "```",
                "",
                "## Counting rule",
                "",
                "Count 0 hours until source-caption proof, text cleanup, audio-event/diarization gates, exact dedupe, listening labels, and final handoff packaging pass.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    status_counts: dict[str, int] = defaultdict(int)
    status_hours: dict[str, float] = defaultdict(float)
    for row in video_rows:
        status_counts[row["status"]] += 1
        status_hours[row["status"]] += float(row["duration_hours"])

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_optional_k2_requeue_not_launched",
        "gross_legacy_native_caption_videos": audit["gross_legacy_native_caption_videos"],
        "gross_legacy_native_caption_hours": audit["gross_legacy_native_caption_hours"],
        "conservative_requeue_videos": len(plan_rows),
        "conservative_requeue_hours": round(sum(float(row["duration_hours"]) for row in plan_rows), 6),
        "channel_adjusted_ceiling_videos": len(plan_rows) + len(blocked_old_strict_rows),
        "channel_adjusted_ceiling_hours": round(
            sum(float(row["duration_hours"]) for row in plan_rows + blocked_old_strict_rows), 6
        ),
        "blocked_old_strict_overlap_videos": len(blocked_old_strict_rows),
        "blocked_old_strict_overlap_hours": round(sum(float(row["duration_hours"]) for row in blocked_old_strict_rows), 6),
        "counted_clean_hours": 0.0,
        "approval_required_before_launch": True,
        "ack_env_var": "ACK_LEGACY_PODCAST_REQUEUE",
        "plan_jsonl": str(plan_jsonl),
        "plan_tsv": str(plan_tsv),
        "summary_tsv": str(summary_tsv),
        "run_script": str(run_script),
        "runbook": str(runbook),
        "status_counts": dict(sorted(status_counts.items())),
        "status_hours": {key: round(value, 6) for key, value in sorted(status_hours.items())},
        "candidate_channels": sorted({row["channel"] for row in plan_rows}),
        "blocked_old_strict_channels": sorted({row["channel"] for row in blocked_old_strict_rows}),
        "blocking_gates_before_counting": [
            "optional_launch_ack",
            "current_k2_gate",
            "source_caption_proof",
            "text_cleanup",
            "audio_event_gate",
            "diarization",
            "cross_corpus_dedupe",
            "listening_labels",
            "final_handoff_packaging",
        ],
        "known_holes": [
            "This plan is a fallback preflight and has not been launched.",
            "Paradygm remains excluded from the conservative plan until video-level old-strict overlap is proven clean.",
            "The run script has an ACK guard so accidental YouTube extraction cannot start from the generated file alone.",
        ],
        "source_artifacts": {
            "legacy_ceiling_audit": str(args.audit),
            "bronze_inputs": [str(path) for path in DEFAULT_INPUTS],
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Legacy podcast requeue preflight",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["gross legacy native-caption videos", summary["gross_legacy_native_caption_videos"]],
                ["gross legacy native-caption hours", summary["gross_legacy_native_caption_hours"]],
                ["conservative requeue videos", summary["conservative_requeue_videos"]],
                ["conservative requeue hours", summary["conservative_requeue_hours"]],
                ["channel-adjusted ceiling videos", summary["channel_adjusted_ceiling_videos"]],
                ["channel-adjusted ceiling hours", summary["channel_adjusted_ceiling_hours"]],
                ["blocked old-strict overlap videos", summary["blocked_old_strict_overlap_videos"]],
                ["blocked old-strict overlap hours", summary["blocked_old_strict_overlap_hours"]],
                ["counted clean hours", summary["counted_clean_hours"]],
                ["approval required before launch", summary["approval_required_before_launch"]],
                ["ACK env var", summary["ack_env_var"]],
            ],
        ),
        "",
        "## Plan Files",
        "",
        *[f"- {key}: `{value}`" for key, value in summary.items() if key in {"plan_jsonl", "plan_tsv", "summary_tsv", "run_script", "runbook"}],
        "",
        "## Status Hours",
        "",
        *table(
            ["Status", "Videos", "Hours"],
            [[key, summary["status_counts"].get(key, 0), summary["status_hours"].get(key, 0)] for key in summary["status_counts"]],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        "Counting rule: this preflight adds 0 clean hours.",
    ]
    args.out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(args.out_json)
    print(args.out_md)
    print(plan_jsonl)


if __name__ == "__main__":
    main()
