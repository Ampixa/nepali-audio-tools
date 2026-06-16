#!/usr/bin/env python3
"""Write a compact index for the current fast low-risk review route."""

from __future__ import annotations

import argparse
import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HANDOFF = CATALOG / "low_risk_labeling_handoff_20260614.json"
DEFAULT_UI_INTEGRITY = CATALOG / "low_risk_review_ui_integrity_20260614.json"
DEFAULT_ROUNDTRIP = CATALOG / "low_risk_label_apply_roundtrip_audit_20260614.json"
DEFAULT_SHARDS = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_ASSIGNMENTS = CATALOG / "low_risk_reviewer_assignments_20260614.json"
DEFAULT_PROGRESS = CATALOG / "low_risk_reviewer_progress_20260614.json"
DEFAULT_HANDOFF_PAGES = CATALOG / "low_risk_reviewer_handoffs_20260614" / "summary.json"
DEFAULT_OUT_HTML = CATALOG / "low_risk_review_now_20260614.html"
DEFAULT_OUT_MD = CATALOG / "low_risk_review_now_20260614.md"
DEFAULT_OUT_JSON = CATALOG / "low_risk_review_now_20260614.json"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def href(path: str | Path) -> str:
    return Path(path).resolve().as_uri()


def md_link(label: str, path: str | Path) -> str:
    return f"[{label}]({Path(path).resolve()})"


def status(handoff: dict[str, Any], ui: dict[str, Any], roundtrip: dict[str, Any]) -> str:
    if ui.get("status") != "ok":
        return "ui_broken"
    if roundtrip.get("status") != "ok":
        return "apply_roundtrip_broken"
    if handoff.get("exported_files_present", 0) == len(handoff.get("rows", [])):
        return "exports_ready_to_apply"
    return handoff.get("status", "unknown")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--handoff", type=Path, default=DEFAULT_HANDOFF)
    parser.add_argument("--ui-integrity", type=Path, default=DEFAULT_UI_INTEGRITY)
    parser.add_argument("--apply-roundtrip", type=Path, default=DEFAULT_ROUNDTRIP)
    parser.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    parser.add_argument("--assignments", type=Path, default=DEFAULT_ASSIGNMENTS)
    parser.add_argument("--progress", type=Path, default=DEFAULT_PROGRESS)
    parser.add_argument("--handoff-pages", type=Path, default=DEFAULT_HANDOFF_PAGES)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    handoff = read_json(args.handoff)
    ui = read_json(args.ui_integrity)
    roundtrip = read_json(args.apply_roundtrip)
    shards = read_json(args.shards) if args.shards.exists() else {}
    assignments = read_json(args.assignments) if args.assignments.exists() else {}
    progress = read_json(args.progress) if args.progress.exists() else {}
    handoff_pages = read_json(args.handoff_pages) if args.handoff_pages.exists() else {}
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    rows = handoff.get("rows", [])
    index_status = status(handoff, ui, roundtrip)

    summary = {
        "generated_at": generated_at,
        "status": index_status,
        "review_rows": handoff.get("required_low_risk_label_rows", 0),
        "labeled_rows": handoff.get("labeled_low_risk_rows", 0),
        "candidate_hours": handoff.get("candidate_hours", 0),
        "required_keep_pct": handoff.get("required_keep_pct", 0),
        "ui_status": ui.get("status", ""),
        "ui_audio_files_checked": ui.get("audio_files_checked", 0),
        "apply_roundtrip_status": roundtrip.get("status", ""),
        "apply_roundtrip_rows_to_update": roundtrip.get("rows_to_update", 0),
        "exported_files_present": handoff.get("exported_files_present", 0),
        "parallel_shard_status": shards.get("status", ""),
        "parallel_shard_rows": shards.get("shard_rows", 0),
        "assignment_status": assignments.get("status", ""),
        "assignment_reviewers": assignments.get("reviewers", 0),
        "assignment_clock_hours_at_90s_per_row": assignments.get(
            "estimated_clock_hours_if_parallel_at_90s_per_row", 0
        ),
        "reviewer_progress_status": progress.get("status", ""),
        "reviewer_progress_labeled_rows": progress.get("labeled_rows", 0),
        "reviewer_progress_assigned_rows": progress.get("assigned_rows", 0),
        "reviewer_progress_missing_shard_exports": progress.get("missing_shard_exports", 0),
        "reviewer_handoff_status": handoff_pages.get("status", ""),
        "reviewer_handoff_index_html": handoff_pages.get("index_html", ""),
        "rows": [
            {
                "order": row.get("order"),
                "name": row.get("name"),
                "required_rows": row.get("low_risk_rows_required"),
                "labeled_rows": row.get("labeled_low_risk_rows"),
                "status": row.get("status"),
                "review_html": row.get("review_html"),
                "review_sheet": row.get("review_sheet"),
                "expected_export": row.get("expected_export"),
            }
            for row in rows
        ],
        "next_command_after_exports": "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write",
        "low_level_import_command": "python3 audio_cleaning/scripts/import_low_risk_shard_exports.py --write",
        "low_level_apply_command": "python3 audio_cleaning/scripts/apply_available_shortest_path_labels.py --write --refresh",
        "source_artifacts": {
            "handoff": str(args.handoff),
            "ui_integrity": str(args.ui_integrity),
            "apply_roundtrip": str(args.apply_roundtrip),
            "shards": str(args.shards),
            "assignments": str(args.assignments),
            "progress": str(args.progress),
            "handoff_pages": str(args.handoff_pages),
        },
    }

    table_rows = "\n".join(
        "<tr>"
        f"<td>{row.get('order', '')}</td>"
        f"<td>{esc(row.get('name', ''))}</td>"
        f"<td>{row.get('labeled_low_risk_rows', 0)} / {row.get('low_risk_rows_required', 0)}</td>"
        f"<td>{esc(row.get('status', ''))}</td>"
        f"<td><a href=\"{href(row.get('review_html', ''))}\">review</a></td>"
        f"<td><a href=\"{href(row.get('review_sheet', ''))}\">sheet</a></td>"
        f"<td><code>{esc(row.get('expected_export', ''))}</code></td>"
        f"<td>{esc(row.get('review_instruction', ''))}</td>"
        "</tr>"
        for row in rows
    )
    shard_rows = "\n".join(
        "<tr>"
        f"<td>{esc(pack.get('name', ''))}</td>"
        f"<td>{shard.get('shard', '')}</td>"
        f"<td>{shard.get('rows', '')}</td>"
        f"<td><a href=\"{href(shard.get('review_html', ''))}\">review</a></td>"
        f"<td><code>{esc(shard.get('expected_shard_export', ''))}</code></td>"
        f"<td><code>{esc(pack.get('canonical_expected_export', ''))}</code></td>"
        "</tr>"
        for pack in shards.get("packs", [])
        for shard in pack.get("shards", [])
    )
    assignment_rows = "\n".join(
        "<tr>"
        f"<td>{esc(row.get('reviewer', ''))}</td>"
        f"<td>{row.get('rows', '')}</td>"
        f"<td>{row.get('shard_count', '')}</td>"
        f"<td>{row.get('estimated_hours_at_90s_per_row', '')}</td>"
        f"<td>{', '.join(esc(shard.get('pack', '')) + ' #' + esc(shard.get('shard', '')) for shard in row.get('shards', []))}</td>"
        "</tr>"
        for row in assignments.get("assignments", [])
    )
    progress_rows = "\n".join(
        "<tr>"
        f"<td>{esc(row.get('reviewer', ''))}</td>"
        f"<td>{esc(row.get('status', ''))}</td>"
        f"<td>{row.get('labeled_rows', 0)} / {row.get('assigned_rows', 0)}</td>"
        f"<td>{row.get('complete_shards', 0)} / {row.get('shards', 0)}</td>"
        f"<td>{row.get('missing_exports', 0)}</td>"
        f"<td>{row.get('estimated_remaining_hours_at_90s_per_row', 0)}</td>"
        "</tr>"
        for row in progress.get("reviewer_rows", [])
    )
    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Low-Risk Review Now</title>
  <style>
    body {{ margin:0; font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:#17212b; background:#f7f8fa; }}
    header {{ padding:16px 20px; background:#fff; border-bottom:1px solid #d7dde3; }}
    main {{ max-width:1200px; margin:0 auto; padding:18px; }}
    h1 {{ margin:0; font-size:20px; }}
    .metrics {{ display:grid; grid-template-columns:repeat(4,minmax(120px,1fr)); gap:10px; margin:16px 0; }}
    .metric {{ background:#fff; border:1px solid #d7dde3; border-radius:6px; padding:10px; }}
    .metric b {{ display:block; font-size:18px; }}
    .metric span {{ color:#5d6b78; font-size:12px; }}
    table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid #d7dde3; }}
    th, td {{ border-bottom:1px solid #d7dde3; padding:8px 10px; text-align:left; vertical-align:top; }}
    th {{ background:#eef2f6; }}
    code {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:12px; }}
    a {{ color:#124f7c; text-decoration:none; }}
    a:hover {{ text-decoration:underline; }}
  </style>
</head>
<body>
<header>
  <h1>Low-Risk Review Now</h1>
  <div>Generated {esc(generated_at)}</div>
</header>
<main>
  <section class="metrics">
    <div class="metric"><b>{handoff.get('labeled_low_risk_rows', 0)} / {handoff.get('required_low_risk_label_rows', 0)}</b><span>labels complete</span></div>
    <div class="metric"><b>{handoff.get('candidate_hours', 0)}h</b><span>candidate hours</span></div>
    <div class="metric"><b>{handoff.get('required_keep_pct', 0)}%</b><span>required keep rate</span></div>
    <div class="metric"><b>{esc(index_status)}</b><span>route status</span></div>
  </section>
  <p>Review these four packs first. They are the current fastest non-guarded path to 1000h: UI integrity is {esc(ui.get('status', 'unknown'))}, audio files checked {ui.get('audio_files_checked', 0)}, apply roundtrip {esc(roundtrip.get('status', 'unknown'))} for {roundtrip.get('rows_to_update', 0)} rows.</p>
  <table>
    <thead><tr><th>Order</th><th>Pack</th><th>Labeled</th><th>Status</th><th>Review</th><th>Sheet</th><th>Expected export</th><th>Instruction</th></tr></thead>
    <tbody>{table_rows}</tbody>
  </table>
  <h2>Parallel Shards</h2>
  <p>Optional smaller pages for parallel reviewers. Merge shard exports back to the canonical expected exports before applying labels.</p>
  <h3>Reviewer Assignments</h3>
  <p>Reviewer assignment status is {esc(assignments.get('status', 'not_built'))}; with {assignments.get('reviewers', 0)} reviewers, estimated parallel clock time at 90s/row is {assignments.get('estimated_clock_hours_if_parallel_at_90s_per_row', 0)}h.</p>
  <p>Reviewer progress is {esc(progress.get('status', 'not_built'))}: {progress.get('labeled_rows', 0)} / {progress.get('assigned_rows', 0)} rows labeled, missing shard exports {progress.get('missing_shard_exports', 0)}.</p>
  <p>Per-reviewer handoff index: <a href="{href(handoff_pages.get('index_html', ''))}">open</a>.</p>
  <table>
    <thead><tr><th>Reviewer</th><th>Rows</th><th>Shards</th><th>Estimated h at 90s/row</th><th>Assigned shard IDs</th></tr></thead>
    <tbody>{assignment_rows}</tbody>
  </table>
  <h3>Reviewer Progress</h3>
  <table>
    <thead><tr><th>Reviewer</th><th>Status</th><th>Labeled rows</th><th>Complete shards</th><th>Missing exports</th><th>Remaining h at 90s/row</th></tr></thead>
    <tbody>{progress_rows}</tbody>
  </table>
  <table>
    <thead><tr><th>Pack</th><th>Shard</th><th>Rows</th><th>Review</th><th>Expected shard export</th><th>Canonical merged export</th></tr></thead>
    <tbody>{shard_rows}</tbody>
  </table>
  <p>After all ten browser shard exports exist in Downloads, run: <code>{esc(summary['next_command_after_exports'])}</code>.</p>
  <p>The safe processor imports Downloads exports and refuses partial shard sets. The apply helper merges shard exports before applying labels. Low-level implementation commands are <code>{esc(summary['low_level_import_command'])}</code> and <code>{esc(summary['low_level_apply_command'])}</code>.</p>
</main>
</body>
</html>
"""

    md_lines = [
        "# Low-Risk Review Now",
        "",
        f"Status: **{index_status}**. Labels complete: **{handoff.get('labeled_low_risk_rows', 0)} / {handoff.get('required_low_risk_label_rows', 0)}**.",
        f"Candidate hours: **{handoff.get('candidate_hours', 0)}h**. Required keep rate: **{handoff.get('required_keep_pct', 0)}%**.",
        f"Verification: UI integrity **{ui.get('status', 'unknown')}** over **{ui.get('audio_files_checked', 0)}** audio files; apply roundtrip **{roundtrip.get('status', 'unknown')}** over **{roundtrip.get('rows_to_update', 0)}** synthetic rows.",
        f"Parallel shard route: **{shards.get('status', 'not_built')}**, **{shards.get('shard_rows', 0)}** shard pages.",
        f"Reviewer assignments: **{assignments.get('status', 'not_built')}**, **{assignments.get('reviewers', 0)}** reviewers, estimated parallel clock time **{assignments.get('estimated_clock_hours_if_parallel_at_90s_per_row', 0)}h** at 90s/row.",
        f"Reviewer progress: **{progress.get('status', 'not_built')}**, **{progress.get('labeled_rows', 0)} / {progress.get('assigned_rows', 0)}** rows labeled, missing shard exports **{progress.get('missing_shard_exports', 0)}**.",
        f"Per-reviewer handoff index: {md_link('open', handoff_pages.get('index_html', ''))}.",
        "",
        "| Order | Pack | Labeled | Status | Review | Sheet | Expected export |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        md_lines.append(
            "| "
            + " | ".join(
                [
                    str(row.get("order", "")),
                    str(row.get("name", "")),
                    f"{row.get('labeled_low_risk_rows', 0)} / {row.get('low_risk_rows_required', 0)}",
                    str(row.get("status", "")),
                    md_link("review", row.get("review_html", "")),
                    md_link("sheet", row.get("review_sheet", "")),
                    str(row.get("expected_export", "")),
                ]
            )
            + " |"
        )
    if shards:
        md_lines.extend(
            [
                "",
                "## Parallel Shards",
                "",
                "### Reviewer Assignments",
                "",
                "| Reviewer | Rows | Shards | Estimated h at 90s/row | Assigned shard IDs |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for row in assignments.get("assignments", []):
            md_lines.append(
                "| "
                + " | ".join(
                    [
                        str(row.get("reviewer", "")),
                        str(row.get("rows", "")),
                        str(row.get("shard_count", "")),
                        str(row.get("estimated_hours_at_90s_per_row", "")),
                        ", ".join(
                            f"{shard.get('pack', '')} #{shard.get('shard', '')}"
                            for shard in row.get("shards", [])
                        ),
                    ]
                )
                + " |"
            )
        md_lines.extend(
            [
                "",
                "### Reviewer Progress",
                "",
                "| Reviewer | Status | Labeled rows | Complete shards | Missing exports | Remaining h at 90s/row |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in progress.get("reviewer_rows", []):
            md_lines.append(
                "| "
                + " | ".join(
                    [
                        str(row.get("reviewer", "")),
                        str(row.get("status", "")),
                        f"{row.get('labeled_rows', 0)} / {row.get('assigned_rows', 0)}",
                        f"{row.get('complete_shards', 0)} / {row.get('shards', 0)}",
                        str(row.get("missing_exports", 0)),
                        str(row.get("estimated_remaining_hours_at_90s_per_row", 0)),
                    ]
                )
                + " |"
            )
        md_lines.extend(
            [
                "",
                "### Shard Pages",
                "",
                "| Pack | Shard | Rows | Review | Expected shard export | Canonical merged export |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for pack in shards.get("packs", []):
            for shard in pack.get("shards", []):
                md_lines.append(
                    "| "
                    + " | ".join(
                        [
                            str(pack.get("name", "")),
                            str(shard.get("shard", "")),
                            str(shard.get("rows", "")),
                            md_link("review", shard.get("review_html", "")),
                            str(shard.get("expected_shard_export", "")),
                            str(pack.get("canonical_expected_export", "")),
                        ]
                    )
                    + " |"
                )
    md_lines.extend(
        [
            "",
            "After all ten shard exports exist in Downloads, run the safe processor:",
            "",
            "```bash",
            summary["next_command_after_exports"],
            "```",
            "",
            "Low-level implementation commands, for debugging only:",
            "",
            "```bash",
            summary["low_level_import_command"],
            summary["low_level_apply_command"],
            "```",
            "",
        ]
    )

    args.out_html.write_text(html_text, encoding="utf-8")
    args.out_md.write_text("\n".join(md_lines), encoding="utf-8")
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.out_html)
    print(args.out_md)
    print(args.out_json)


if __name__ == "__main__":
    main()
