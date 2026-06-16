#!/usr/bin/env python3
"""Write a unified index of clean-audio listening review packs."""

from __future__ import annotations

import argparse
import glob
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_FINAL_GATE = CATALOG / "tts_final_acceptance_gate_audit_20260614.json"
DEFAULT_CANDIDATE_GATE_MATRIX = CATALOG / "clean_audio_candidate_gate_matrix_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "listening_review_pack_index_20260614.json"
DEFAULT_OUT_MD = CATALOG / "listening_review_pack_index_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def maybe_read_json(path: Path) -> dict[str, Any]:
    return read_json(path) if path.exists() else {}


def rel(path: str | Path) -> str:
    p = Path(path)
    try:
        return str(p.resolve().relative_to(ROOT.parent))
    except Exception:
        return str(path)


def resolve_local_path(path: str | Path) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    if str(path).startswith("audio_cleaning/"):
        return ROOT.parent / p
    return p


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def pack_row(
    *,
    pack_dir: Path,
    group: str,
    pack_kind: str,
    active_gate: bool,
    unlockable_hours: float,
    blocker_class: str,
    notes: str,
) -> dict[str, Any]:
    summary = maybe_read_json(pack_dir / "review_pack_summary.json")
    labels = maybe_read_json(pack_dir / "listening_label_summary.json")
    ui = maybe_read_json(pack_dir / "review_ui_summary.json")
    review_html = summary.get("review_html") or ui.get("html") or str(pack_dir / "review.html")
    review_sheet = summary.get("review_sheet") or str(pack_dir / "review_sheet.tsv")
    if not resolve_local_path(review_html).exists() and (pack_dir / "review.html").exists():
        review_html = str(pack_dir / "review.html")
    if not resolve_local_path(review_sheet).exists() and (pack_dir / "review_sheet.tsv").exists():
        review_sheet = str(pack_dir / "review_sheet.tsv")
    sample_rows = int(labels.get("review_rows") or summary.get("sample_rows") or ui.get("rows") or 0)
    labeled_rows = int(labels.get("labeled_rows") or summary.get("labeled_rows") or 0)
    unlabeled_rows = int(labels.get("unlabeled_rows") or summary.get("unlabeled_rows") or max(sample_rows - labeled_rows, 0))
    missing_audio = int(summary.get("missing_audio_files") or ui.get("missing_audio_files") or 0)
    status = summary.get("status") or ui.get("status") or "unknown"
    review_html_exists = resolve_local_path(review_html).exists()
    review_sheet_exists = resolve_local_path(review_sheet).exists()
    label_summary_exists = (pack_dir / "listening_label_summary.json").exists()
    return {
        "group": group,
        "pack_kind": pack_kind,
        "active_gate": active_gate,
        "pack_dir": str(pack_dir),
        "status": status,
        "sample_rows": sample_rows,
        "sample_hours": float(summary.get("sample_hours") or 0.0),
        "labeled_rows": labeled_rows,
        "unlabeled_rows": unlabeled_rows,
        "decision_counts": labels.get("decision_counts") or {},
        "missing_audio_files": missing_audio,
        "review_html": str(review_html),
        "review_html_exists": review_html_exists,
        "review_sheet": str(review_sheet),
        "review_sheet_exists": review_sheet_exists,
        "label_summary": str(pack_dir / "listening_label_summary.json"),
        "label_summary_exists": label_summary_exists,
        "unlockable_hours": unlockable_hours,
        "blocker_class": blocker_class,
        "notes": notes,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--final-gate", type=Path, default=DEFAULT_FINAL_GATE)
    parser.add_argument("--candidate-gate-matrix", type=Path, default=DEFAULT_CANDIDATE_GATE_MATRIX)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    final_gate = read_json(args.final_gate)
    gate_matrix = read_json(args.candidate_gate_matrix)
    gate_by_item = {row["item"]: row for row in gate_matrix.get("rows", [])}
    final_rows = {row["lane"]: row for row in final_gate.get("rows", [])}

    rows: list[dict[str, Any]] = []
    master_review_ui = maybe_read_json(CATALOG / "tts_listening_master_review_20260613.json")
    master_review_html = str(master_review_ui.get("html") or (CATALOG / "tts_listening_master_review_20260613.html"))
    master_review_sheet = str(CATALOG / "tts_listening_master_queue_20260613.tsv")
    per_lane_label_summaries = [
        Path(row["listening_label_summary"])
        for row in final_rows.values()
        if row.get("listening_label_summary")
    ]
    rows.append(
        {
            "group": "current_audio_unique_tts_silver",
            "pack_kind": "base_random_master",
            "active_gate": True,
            "pack_dir": str(CATALOG),
            "status": master_review_ui.get("status", "unknown"),
            "sample_rows": int(final_gate["base_sample_rows"]),
            "sample_hours": 0.908354,
            "labeled_rows": int(final_gate["base_labeled_rows"]),
            "unlabeled_rows": int(final_gate["base_unlabeled_rows"]),
            "decision_counts": {"unlabeled": int(final_gate["base_unlabeled_rows"])},
            "missing_audio_files": int(master_review_ui.get("missing_audio_files") or 0),
            "review_html": master_review_html,
            "review_html_exists": resolve_local_path(master_review_html).exists(),
            "review_sheet": master_review_sheet,
            "review_sheet_exists": resolve_local_path(master_review_sheet).exists(),
            "label_summary": "six per-lane listening_label_summary.json files",
            "label_summary_exists": all(path.exists() for path in per_lane_label_summaries),
            "unlockable_hours": float(final_gate["eligible_audio_unique_hours"]),
            "blocker_class": "human_listening_labels",
            "notes": "Master 480-row UI for the six active TTS silver lanes; per-lane label summaries are synced from this sheet.",
        }
    )
    rows.append(
        pack_row(
            pack_dir=CATALOG / "tts_qc_risk_listening_pack_20260614",
            group="current_audio_unique_tts_silver",
            pack_kind="supplemental_qc_risk",
            active_gate=True,
            unlockable_hours=float(final_gate["eligible_audio_unique_hours"]),
            blocker_class="human_listening_labels",
            notes="Supplemental risk pack required before the full 190.11765h can be promoted.",
        )
    )

    indic = gate_by_item["AI4Bharat_IndicVoices_R_Nepali"]
    for kind, pack_dir in [
        ("strict_random", CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614"),
        ("supplemental_qc_risk", CATALOG / "k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614"),
    ]:
        rows.append(
            pack_row(
                pack_dir=pack_dir,
                group="AI4Bharat_IndicVoices_R_Nepali",
                pack_kind=kind,
                active_gate=True,
                unlockable_hours=float(indic["hours"]),
                blocker_class="license_policy,machine_audio_quality,human_listening_labels",
                notes="Can close the post-silver gap only after license policy, risk labels, and acceptance pass.",
            )
        )

    active_hf = [
        (
            "hf_bijay13_podcast_code_switch",
            "k2_hf_bijay13_nepali_podcast_code_switch_listening_pack_20260614",
            "random",
        ),
        (
            "hf_bijay13_podcast_code_switch",
            "k2_hf_bijay13_nepali_podcast_code_switch_qc_risk_listening_pack_20260614",
            "supplemental_qc_risk",
        ),
        (
            "hf_shunyalabs_nepali_speech_dataset",
            "k2_hf_shunyalabs_nepali_speech_dataset_listening_pack_20260614",
            "random",
        ),
        (
            "hf_shunyalabs_nepali_speech_dataset",
            "k2_hf_shunyalabs_nepali_speech_dataset_qc_risk_listening_pack_20260614",
            "supplemental_qc_risk",
        ),
        ("hf_biplov_nepali_tts_streamable", "k2_hf_biplov_nepali_tts_streamable_listening_pack_20260614", "random"),
        ("hf_lilgoose777_nepali_speech_english_translation_shuffle", "hf_lilgoose777_listening_pack_20260614", "random"),
        ("hf_lilgoose777_nepali_english_speech_data", "hf_lilgoose777_nepali_english_speech_listening_pack_20260614", "random"),
    ]
    for item, dirname, kind in active_hf:
        gate = gate_by_item[item]
        rows.append(
            pack_row(
                pack_dir=CATALOG / dirname,
                group=item,
                pack_kind=kind,
                active_gate=True,
                unlockable_hours=float(gate["hours"]),
                blocker_class=",".join(gate.get("blocking_gates") or []),
                notes="Active HF/public fallback review pack; hours remain 0 counted until all non-listening blockers close too.",
            )
        )

    for dirname, group in [
        ("k2_hf_amitpant7_nepali_speech_to_text_listening_pack_20260614", "hf_amitpant7_nepali_speech_to_text"),
        ("k2_hf_amitpant7_nepali_speech_to_text_qc_risk_listening_pack_20260614", "hf_amitpant7_nepali_speech_to_text"),
        ("k2_hf_kshitiz_nepali_asr_data_listening_pack_20260614", "hf_kshitiz_nepali_asr_data"),
        ("k2_hf_kshitiz_nepali_asr_data_qc_risk_listening_pack_20260614", "hf_kshitiz_nepali_asr_data"),
        ("k2_ai4bharat_indicvoices_r_listening_review_pack_20260614", "AI4Bharat_IndicVoices_R_Nepali_legacy_non_strict_pack"),
        ("openslr43_tts_audit_20260613/listening_review_pack_20260614", "OpenSLR_43_high_quality_nepali_tts"),
    ]:
        gate = gate_by_item.get(group, {})
        rows.append(
            pack_row(
                pack_dir=CATALOG / dirname,
                group=group,
                pack_kind="supporting_or_superseded",
                active_gate=False,
                unlockable_hours=float(gate.get("hours") or 0.0),
                blocker_class="supporting_or_superseded",
                notes="Indexed for traceability; not part of the current shortest acceptance path.",
            )
        )

    seen = {str(Path(row["pack_dir"]).resolve()) for row in rows}
    for summary_path in sorted(glob.glob(str(CATALOG / "**" / "review_pack_summary.json"), recursive=True)):
        pack_dir = str(Path(summary_path).parent.resolve())
        if pack_dir in seen:
            continue
        rows.append(
            pack_row(
                pack_dir=Path(pack_dir),
                group="unmapped_review_pack",
                pack_kind="unmapped",
                active_gate=False,
                unlockable_hours=0.0,
                blocker_class="unmapped",
                notes="Discovered by glob but not mapped to an active acceptance item.",
            )
        )

    active_rows = [row for row in rows if row["active_gate"]]
    active_groups: dict[str, dict[str, Any]] = {}
    for row in active_rows:
        group = active_groups.setdefault(
            row["group"],
            {
                "group": row["group"],
                "pack_count": 0,
                "required_label_rows": 0,
                "labeled_rows": 0,
                "unlabeled_rows": 0,
                "missing_audio_files": 0,
                "missing_review_html_files": 0,
                "missing_review_sheet_files": 0,
                "missing_label_summary_files": 0,
                "unlockable_hours": 0.0,
                "blocker_class": row["blocker_class"],
                "all_audio_ready": True,
                "all_review_files_ready": True,
            },
        )
        group["pack_count"] += 1
        group["required_label_rows"] += row["sample_rows"]
        group["labeled_rows"] += row["labeled_rows"]
        group["unlabeled_rows"] += row["unlabeled_rows"]
        group["missing_audio_files"] += row["missing_audio_files"]
        group["missing_review_html_files"] += 0 if row["review_html_exists"] else 1
        group["missing_review_sheet_files"] += 0 if row["review_sheet_exists"] else 1
        group["missing_label_summary_files"] += 0 if row["label_summary_exists"] else 1
        group["unlockable_hours"] = max(group["unlockable_hours"], row["unlockable_hours"])
        group["all_audio_ready"] = group["all_audio_ready"] and row["missing_audio_files"] == 0
        group["all_review_files_ready"] = (
            group["all_review_files_ready"]
            and row["review_html_exists"]
            and row["review_sheet_exists"]
            and row["label_summary_exists"]
        )
    group_rows = list(active_groups.values())

    shortest_path_groups = [
        "current_audio_unique_tts_silver",
        "AI4Bharat_IndicVoices_R_Nepali",
    ]
    shortest_path_unlabeled_rows = sum(active_groups[group]["unlabeled_rows"] for group in shortest_path_groups)
    shortest_path_unlockable_hours = round(sum(active_groups[group]["unlockable_hours"] for group in shortest_path_groups), 6)

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_final_gate": str(args.final_gate),
        "source_candidate_gate_matrix": str(args.candidate_gate_matrix),
        "pack_rows": len(rows),
        "active_pack_rows": len(active_rows),
        "supporting_pack_rows": len(rows) - len(active_rows),
        "active_group_rows": len(group_rows),
        "active_required_label_rows": sum(row["sample_rows"] for row in active_rows),
        "active_labeled_rows": sum(row["labeled_rows"] for row in active_rows),
        "active_unlabeled_rows": sum(row["unlabeled_rows"] for row in active_rows),
        "active_missing_audio_files": sum(row["missing_audio_files"] for row in active_rows),
        "active_missing_review_html_files": sum(0 if row["review_html_exists"] else 1 for row in active_rows),
        "active_missing_review_sheet_files": sum(0 if row["review_sheet_exists"] else 1 for row in active_rows),
        "active_missing_label_summary_files": sum(0 if row["label_summary_exists"] else 1 for row in active_rows),
        "shortest_path_groups": shortest_path_groups,
        "shortest_path_unlabeled_rows": shortest_path_unlabeled_rows,
        "shortest_path_unlockable_hours": shortest_path_unlockable_hours,
        "group_rows": group_rows,
        "rows": rows,
        "counting_rule": "This is a review-work index only. Group unlockable hours are not additive across packs in the same group, and no hours count until labels plus each group's non-listening gates pass.",
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Listening review pack index",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["review pack rows", summary["pack_rows"]],
                ["active acceptance pack rows", summary["active_pack_rows"]],
                ["supporting/superseded pack rows", summary["supporting_pack_rows"]],
                ["active required label rows", summary["active_required_label_rows"]],
                ["active labeled rows", summary["active_labeled_rows"]],
                ["active unlabeled rows", summary["active_unlabeled_rows"]],
                ["active missing audio files", summary["active_missing_audio_files"]],
                ["active missing review HTML files", summary["active_missing_review_html_files"]],
                ["active missing review sheet files", summary["active_missing_review_sheet_files"]],
                ["active missing label summary files", summary["active_missing_label_summary_files"]],
                ["shortest-path groups", ", ".join(shortest_path_groups)],
                ["shortest-path unlabeled rows", shortest_path_unlabeled_rows],
                ["shortest-path unlockable hours", shortest_path_unlockable_hours],
            ],
        ),
        "",
        "## Active Groups",
        "",
        *line_table(
            ["Group", "Packs", "Unlockable h", "Rows", "Labeled", "Unlabeled", "Missing audio", "Review files", "Blockers"],
            [
                [
                    row["group"],
                    row["pack_count"],
                    row["unlockable_hours"],
                    row["required_label_rows"],
                    row["labeled_rows"],
                    row["unlabeled_rows"],
                    row["missing_audio_files"],
                    "ready" if row["all_review_files_ready"] else "missing",
                    row["blocker_class"],
                ]
                for row in group_rows
            ],
        ),
        "",
        "## Active Packs",
        "",
        *line_table(
            ["Group", "Kind", "Rows", "Labeled", "Unlabeled", "Missing", "Files", "HTML"],
            [
                [
                    row["group"],
                    row["pack_kind"],
                    row["sample_rows"],
                    row["labeled_rows"],
                    row["unlabeled_rows"],
                    row["missing_audio_files"],
                    f"html={row['review_html_exists']}, sheet={row['review_sheet_exists']}, labels={row['label_summary_exists']}",
                    rel(row["review_html"]),
                ]
                for row in active_rows
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
