#!/usr/bin/env python3
"""Apply any available shortest-path and low-risk-backfill label exports."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_RUNBOOK = CATALOG / "shortest_path_labeling_runbook_20260614.json"
DEFAULT_BACKFILL = CATALOG / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_summary.json"
DEFAULT_FOCUSED = CATALOG / "low_risk_focused_review_packs_20260614" / "low_risk_focused_review_packs_summary.json"
DEFAULT_SHARDS = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_SHARD_MERGE = CATALOG / "low_risk_review_shard_merge_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "available_label_apply_summary_20260614.json"
DEFAULT_OUT_MD = CATALOG / "available_label_apply_summary_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def resolve(path: str) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else ROOT.parent / candidate


def run_command(cmd: list[str], *, execute: bool) -> dict[str, Any]:
    if not execute:
        return {"command": cmd, "skipped": True, "returncode": None}
    result = subprocess.run(cmd, cwd=ROOT.parent, text=True, capture_output=True, check=False)
    return {
        "command": cmd,
        "skipped": False,
        "returncode": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }


def shortest_path_jobs(runbook: dict[str, Any]) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for pack in runbook["packs"]:
        labels = resolve(pack["expected_exported_labels"])
        review_sheet = resolve(pack["review_sheet"])
        summary_json = review_sheet.parent / "label_apply_summary.json"
        commands: list[list[str]]
        if pack["group"] == "current_audio_unique_tts_silver" and pack["pack_kind"] == "base_random_master":
            commands = [
                [
                    PY,
                    str(ROOT / "scripts" / "sync_tts_master_labels_to_source_sheets.py"),
                    "--master",
                    str(labels),
                    "--out-json",
                    str(CATALOG / "tts_master_label_sync_summary_20260613.json"),
                ],
                [
                    PY,
                    str(ROOT / "scripts" / "sync_tts_master_labels_to_source_sheets.py"),
                    "--master",
                    str(labels),
                    "--out-json",
                    str(CATALOG / "tts_master_label_sync_summary_20260613.json"),
                    "--write",
                ],
            ]
        else:
            commands = [
                [
                    PY,
                    str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                    "--review-sheet",
                    str(review_sheet),
                    "--labels",
                    str(labels),
                    "--out-json",
                    str(summary_json),
                ],
                [
                    PY,
                    str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                    "--review-sheet",
                    str(review_sheet),
                    "--labels",
                    str(labels),
                    "--out-json",
                    str(summary_json),
                    "--write",
                ],
                [
                    PY,
                    str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
                    "--review-sheet",
                    str(review_sheet),
                    "--total-hours",
                    str(pack["summary_projection_hours"]),
                    "--out-json",
                    str(review_sheet.parent / "listening_label_summary.json"),
                ],
            ]
        jobs.append(
            {
                "scope": "shortest_path",
                "group": pack["group"],
                "pack": pack["pack_kind"],
                "rows": pack["rows"],
                "labels": str(labels),
                "labels_exist": labels.exists(),
                "commands": commands,
            }
        )
    return jobs


def backfill_export(pack_name: str, pack: dict[str, Any]) -> Path:
    filename = (
        "tts_low_risk_backfill_20260614.labeled.tsv"
        if pack_name == "tts_low_risk_backfill"
        else "indicvoices_low_risk_backfill_20260614.labeled.tsv"
    )
    return Path(pack["pack_dir"]) / filename


def backfill_jobs(backfill: dict[str, Any]) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for pack_name, pack in backfill.get("packs", {}).items():
        labels = backfill_export(pack_name, pack)
        review_sheet = Path(pack["review_sheet"])
        summary_json = Path(pack["pack_dir"]) / "label_apply_summary.json"
        commands = [
            [
                PY,
                str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                "--review-sheet",
                str(review_sheet),
                "--labels",
                str(labels),
                "--out-json",
                str(summary_json),
            ],
            [
                PY,
                str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                "--review-sheet",
                str(review_sheet),
                "--labels",
                str(labels),
                "--out-json",
                str(summary_json),
                "--write",
            ],
            [
                PY,
                str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
                "--review-sheet",
                str(review_sheet),
                "--total-hours",
                str(pack["sample_hours"]),
                "--out-json",
                str(pack["listening_label_summary"]),
            ],
        ]
        jobs.append(
            {
                "scope": "risk_exclusion_backfill",
                "group": "risk_exclusion_backfill",
                "pack": pack_name,
                "rows": pack["sample_rows"],
                "labels": str(labels),
                "labels_exist": labels.exists(),
                "commands": commands,
            }
        )
    return jobs


def focused_existing_jobs(focused: dict[str, Any]) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    packs = focused.get("packs", {})
    tts = packs.get("tts_existing_random_low_risk_subset")
    if tts:
        labels = Path(tts["expected_export"])
        review_sheet = CATALOG / "tts_listening_master_queue_20260613.tsv"
        summary_json = Path(tts["pack_dir"]) / "label_apply_to_master_summary.json"
        sync_json = CATALOG / "tts_master_label_sync_summary_20260613.json"
        commands = [
            [
                PY,
                str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                "--review-sheet",
                str(review_sheet),
                "--labels",
                str(labels),
                "--out-json",
                str(summary_json),
            ],
            [
                PY,
                str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                "--review-sheet",
                str(review_sheet),
                "--labels",
                str(labels),
                "--out-json",
                str(summary_json),
                "--write",
            ],
            [
                PY,
                str(ROOT / "scripts" / "sync_tts_master_labels_to_source_sheets.py"),
                "--master",
                str(review_sheet),
                "--out-json",
                str(sync_json),
            ],
            [
                PY,
                str(ROOT / "scripts" / "sync_tts_master_labels_to_source_sheets.py"),
                "--master",
                str(review_sheet),
                "--out-json",
                str(sync_json),
                "--write",
            ],
        ]
        jobs.append(
            {
                "scope": "risk_exclusion_focused",
                "group": "risk_exclusion_tts_low_risk_slice",
                "pack": "tts_existing_random_low_risk_subset",
                "rows": tts["focused_rows"],
                "labels": str(labels),
                "labels_exist": labels.exists(),
                "commands": commands,
            }
        )
    indic = packs.get("indicvoices_existing_strict_low_risk_subset")
    if indic:
        labels = Path(indic["expected_export"])
        review_sheet = CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "review_sheet.tsv"
        summary_json = Path(indic["pack_dir"]) / "label_apply_to_strict_summary.json"
        commands = [
            [
                PY,
                str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                "--review-sheet",
                str(review_sheet),
                "--labels",
                str(labels),
                "--out-json",
                str(summary_json),
            ],
            [
                PY,
                str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
                "--review-sheet",
                str(review_sheet),
                "--labels",
                str(labels),
                "--out-json",
                str(summary_json),
                "--write",
            ],
            [
                PY,
                str(ROOT / "scripts" / "summarize_tts_listening_labels.py"),
                "--review-sheet",
                str(review_sheet),
                "--total-hours",
                "103.999369",
                "--out-json",
                str(review_sheet.parent / "listening_label_summary.json"),
            ],
        ]
        jobs.append(
            {
                "scope": "risk_exclusion_focused",
                "group": "risk_exclusion_indicvoices_low_risk_slice",
                "pack": "indicvoices_existing_strict_low_risk_subset",
                "rows": indic["focused_rows"],
                "labels": str(labels),
                "labels_exist": labels.exists(),
                "commands": commands,
            }
        )
    return jobs


def merge_shard_exports(shards: Path, out_json: Path, *, write: bool) -> dict[str, Any]:
    if not shards.exists():
        return {"available": False, "status": "missing_shard_manifest", "result": None, "summary": {}}
    cmd = [
        PY,
        str(ROOT / "scripts" / "merge_low_risk_review_shard_exports.py"),
        "--shards",
        str(shards),
        "--out-json",
        str(out_json),
        "--out-md",
        str(out_json.with_suffix(".md")),
    ]
    if write:
        cmd.append("--write")
    result = run_command(cmd, execute=True)
    summary = read_json(out_json) if out_json.exists() else {}
    return {
        "available": True,
        "status": summary.get("status", "unknown"),
        "result": result,
        "summary": summary,
    }


def refresh_commands() -> list[list[str]]:
    return [
        [PY, str(ROOT / "scripts" / "write_listening_review_pack_index.py")],
        [PY, str(ROOT / "scripts" / "write_labeling_throughput_forecast.py")],
        [PY, str(ROOT / "scripts" / "write_shortest_path_labeling_runbook.py")],
        [PY, str(ROOT / "scripts" / "write_shortest_path_labeling_status.py")],
        [PY, str(ROOT / "scripts" / "write_low_risk_backfill_labeling_status.py")],
        [PY, str(ROOT / "scripts" / "build_low_risk_focused_review_packs.py")],
        [PY, str(ROOT / "scripts" / "write_low_risk_labeling_handoff.py")],
        [PY, str(ROOT / "scripts" / "audit_low_risk_review_ui_integrity.py")],
        [PY, str(ROOT / "scripts" / "audit_low_risk_label_apply_roundtrip.py")],
        [PY, str(ROOT / "scripts" / "build_low_risk_review_shards.py")],
        [PY, str(ROOT / "scripts" / "write_low_risk_reviewer_assignments.py")],
        [PY, str(ROOT / "scripts" / "write_low_risk_reviewer_progress.py")],
        [PY, str(ROOT / "scripts" / "write_low_risk_reviewer_handoff_pages.py")],
        [PY, str(ROOT / "scripts" / "import_low_risk_shard_exports.py")],
        [PY, str(ROOT / "scripts" / "audit_low_risk_shard_export_import_roundtrip.py")],
        [PY, str(ROOT / "scripts" / "merge_low_risk_review_shard_exports.py")],
        [PY, str(ROOT / "scripts" / "audit_low_risk_shard_merge_roundtrip.py")],
        [PY, str(ROOT / "scripts" / "write_low_risk_review_now_index.py")],
        [PY, str(ROOT / "scripts" / "write_risk_exclusion_acceptance_checklist.py")],
        [PY, str(ROOT / "scripts" / "write_risk_exclusion_label_yield_forecast.py")],
        [PY, str(ROOT / "scripts" / "write_legacy_podcast_requeue_preflight.py")],
        [PY, str(ROOT / "scripts" / "write_low_risk_yield_shortfall_fallback_plan.py")],
        [PY, str(ROOT / "scripts" / "write_clean_audio_current_snapshot.py")],
        [PY, str(ROOT / "scripts" / "write_clean_audio_candidate_gate_matrix.py")],
        [PY, str(ROOT / "scripts" / "write_k2_next_action_queue.py")],
        [PY, str(ROOT / "scripts" / "write_risk_exclusion_post_label_decision.py")],
        [PY, str(ROOT / "scripts" / "write_clean_audio_status_report.py")],
        [PY, str(ROOT / "scripts" / "validate_clean_audio_reports.py")],
    ]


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
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--backfill", type=Path, default=DEFAULT_BACKFILL)
    parser.add_argument("--focused", type=Path, default=DEFAULT_FOCUSED)
    parser.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    parser.add_argument("--shard-merge-json", type=Path, default=DEFAULT_SHARD_MERGE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--write", action="store_true", help="Apply label exports. Default is dry-run only.")
    parser.add_argument("--refresh", action="store_true", help="Refresh status/report artifacts after applying labels.")
    args = parser.parse_args()

    runbook = read_json(args.runbook)
    backfill = read_json(args.backfill)
    focused = read_json(args.focused) if args.focused.exists() else {}
    shard_merge = merge_shard_exports(args.shards, args.shard_merge_json, write=args.write)
    jobs = shortest_path_jobs(runbook) + focused_existing_jobs(focused) + backfill_jobs(backfill)
    runnable = [job for job in jobs if job["labels_exist"]]
    missing = [job for job in jobs if not job["labels_exist"]]
    job_results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    for job in runnable:
        commands = job["commands"]
        selected = commands[1:] if args.write else commands[:1]
        command_results = [run_command(command, execute=True) for command in selected]
        for result in command_results:
            if result["returncode"] not in (0, None):
                failures.append({"job": f"{job['scope']}:{job['pack']}", "result": result})
        job_results.append({**{key: job[key] for key in ("scope", "group", "pack", "rows", "labels")}, "results": command_results})

    refresh_results: list[dict[str, Any]] = []
    if args.write and args.refresh and not failures:
        refresh_results = [run_command(command, execute=True) for command in refresh_commands()]
        failures.extend({"job": "refresh", "result": result} for result in refresh_results if result["returncode"] != 0)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "write" if args.write else "dry_run",
        "refresh_requested": args.refresh,
        "shard_merge_status": shard_merge["status"],
        "shard_merge_missing_exports": shard_merge["summary"].get("missing_shard_exports"),
        "shard_merge_ready_pack_rows": shard_merge["summary"].get("ready_pack_rows"),
        "shard_merge_merged_rows": shard_merge["summary"].get("merged_rows"),
        "total_jobs": len(jobs),
        "available_label_exports": len(runnable),
        "missing_label_exports": len(missing),
        "applied_jobs": len(job_results) if args.write else 0,
        "dry_run_jobs": len(job_results) if not args.write else 0,
        "status": (
            "failed"
            if failures
            else "ready_to_apply"
            if runnable and not args.write
            else "waiting_for_exports"
            if not runnable
            else "ok"
        ),
        "jobs": job_results,
        "shard_merge": shard_merge,
        "missing": [{key: job[key] for key in ("scope", "group", "pack", "rows", "labels")} for job in missing],
        "refresh_results": refresh_results,
        "failures": failures,
        "counting_rule": "Applying labels updates review sheets and reports only. Hours still require policy/final acceptance gates.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Available label apply summary",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["mode", summary["mode"]],
                ["total jobs", summary["total_jobs"]],
                ["available label exports", summary["available_label_exports"]],
                ["missing label exports", summary["missing_label_exports"]],
                ["applied jobs", summary["applied_jobs"]],
                ["dry-run jobs", summary["dry_run_jobs"]],
            ],
        ),
        "",
        "## Missing Exports",
        "",
        *line_table(
            ["Scope", "Group", "Pack", "Rows", "Expected labels"],
            [[job["scope"], job["group"], job["pack"], job["rows"], job["labels"]] for job in summary["missing"]],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
