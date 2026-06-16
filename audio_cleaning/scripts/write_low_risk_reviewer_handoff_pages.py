#!/usr/bin/env python3
"""Write per-reviewer handoff pages for low-risk shard review."""

from __future__ import annotations

import argparse
import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_ASSIGNMENTS = CATALOG / "low_risk_reviewer_assignments_20260614.json"
DEFAULT_PROGRESS = CATALOG / "low_risk_reviewer_progress_20260614.json"
DEFAULT_OUT_DIR = CATALOG / "low_risk_reviewer_handoffs_20260614"
SAFE_PROCESS_COMMAND = "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write"
LOW_LEVEL_IMPORT_COMMAND = "python3 audio_cleaning/scripts/import_low_risk_shard_exports.py --write"
DEFAULT_OUT_JSON = DEFAULT_OUT_DIR / "summary.json"
DEFAULT_OUT_MD = DEFAULT_OUT_DIR / "index.md"
DEFAULT_OUT_HTML = DEFAULT_OUT_DIR / "index.html"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def uri(path: str | Path) -> str:
    return Path(path).resolve().as_uri()


def md_link(label: str, path: str | Path) -> str:
    return f"[{label}]({Path(path).resolve()})"


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def write_reviewer_html(path: Path, reviewer: dict[str, Any], progress: dict[str, Any], generated_at: str) -> None:
    shard_rows = "\n".join(
        "<tr>"
        f"<td>{esc(shard['pack'])}</td>"
        f"<td>{shard['shard']}</td>"
        f"<td>{shard['rows']}</td>"
        f"<td><a href=\"{uri(shard['review_html'])}\">open</a></td>"
        f"<td><code>{esc(shard['expected_shard_export'])}</code></td>"
        "</tr>"
        for shard in reviewer["shards"]
    )
    text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(reviewer['reviewer'])} Low-Risk Review</title>
  <style>
    body {{ margin:0; font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:#17212b; background:#f7f8fa; }}
    header {{ padding:16px 20px; background:#fff; border-bottom:1px solid #d7dde3; }}
    main {{ max-width:980px; margin:0 auto; padding:18px; }}
    h1 {{ margin:0; font-size:20px; }}
    .metrics {{ display:grid; grid-template-columns:repeat(4,minmax(120px,1fr)); gap:10px; margin:16px 0; }}
    .metric {{ background:#fff; border:1px solid #d7dde3; border-radius:6px; padding:10px; }}
    .metric b {{ display:block; font-size:18px; }}
    .metric span {{ color:#5d6b78; font-size:12px; }}
    table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid #d7dde3; }}
    th, td {{ border-bottom:1px solid #d7dde3; padding:8px 10px; text-align:left; vertical-align:top; }}
    th {{ background:#eef2f6; }}
    code {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:12px; overflow-wrap:anywhere; }}
    a {{ color:#124f7c; text-decoration:none; }}
    a:hover {{ text-decoration:underline; }}
  </style>
</head>
<body>
<header>
  <h1>{esc(reviewer['reviewer'])} Low-Risk Review</h1>
  <div>Generated {esc(generated_at)}</div>
</header>
<main>
  <section class="metrics">
    <div class="metric"><b>{progress.get('labeled_rows', 0)} / {progress.get('assigned_rows', 0)}</b><span>rows labeled</span></div>
    <div class="metric"><b>{progress.get('complete_shards', 0)} / {progress.get('shards', 0)}</b><span>shards complete</span></div>
    <div class="metric"><b>{progress.get('missing_exports', 0)}</b><span>missing exports</span></div>
    <div class="metric"><b>{progress.get('estimated_remaining_hours_at_90s_per_row', 0)}h</b><span>remaining at 90s/row</span></div>
  </section>
  <p>Open each assigned review page, label every row, and export using the page export button. After all ten shard exports exist in Downloads, run <code>{esc(SAFE_PROCESS_COMMAND)}</code> from the repo root. The safe processor refuses partial shard sets before applying labels.</p>
  <table>
    <thead><tr><th>Pack</th><th>Shard</th><th>Rows</th><th>Review page</th><th>Expected export</th></tr></thead>
    <tbody>{shard_rows}</tbody>
  </table>
</main>
</body>
</html>
"""
    path.write_text(text, encoding="utf-8")


def write_reviewer_md(path: Path, reviewer: dict[str, Any], progress: dict[str, Any], generated_at: str) -> None:
    md = [
        f"# {reviewer['reviewer']} Low-Risk Review",
        "",
        f"Generated: {generated_at}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["rows labeled", f"{progress.get('labeled_rows', 0)} / {progress.get('assigned_rows', 0)}"],
                ["shards complete", f"{progress.get('complete_shards', 0)} / {progress.get('shards', 0)}"],
                ["missing exports", progress.get("missing_exports", 0)],
                ["remaining h at 90s/row", progress.get("estimated_remaining_hours_at_90s_per_row", 0)],
            ],
        ),
        "",
        "Open each assigned review page, label every row, and export using the page export button. After all ten shard exports exist in Downloads, run the safe processor from the repo root:",
        "",
        "```bash",
        SAFE_PROCESS_COMMAND,
        "```",
        "",
        *line_table(
            ["Pack", "Shard", "Rows", "Review page", "Expected export"],
            [
                [
                    shard["pack"],
                    shard["shard"],
                    shard["rows"],
                    md_link("open", shard["review_html"]),
                    shard["expected_shard_export"],
                ]
                for shard in reviewer["shards"]
            ],
        ),
        "",
    ]
    path.write_text("\n".join(md), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assignments", type=Path, default=DEFAULT_ASSIGNMENTS)
    parser.add_argument("--progress", type=Path, default=DEFAULT_PROGRESS)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    args = parser.parse_args()

    assignments = read_json(args.assignments)
    progress = read_json(args.progress)
    progress_by_reviewer = {row["reviewer"]: row for row in progress["reviewer_rows"]}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    reviewer_pages: list[dict[str, Any]] = []
    for reviewer in assignments["assignments"]:
        reviewer_id = reviewer["reviewer"]
        md_path = args.out_dir / f"{reviewer_id}.md"
        html_path = args.out_dir / f"{reviewer_id}.html"
        reviewer_progress = progress_by_reviewer[reviewer_id]
        write_reviewer_md(md_path, reviewer, reviewer_progress, generated_at)
        write_reviewer_html(html_path, reviewer, reviewer_progress, generated_at)
        reviewer_pages.append(
            {
                "reviewer": reviewer_id,
                "rows": reviewer["rows"],
                "shards": reviewer["shard_count"],
                "status": reviewer_progress["status"],
                "labeled_rows": reviewer_progress["labeled_rows"],
                "missing_exports": reviewer_progress["missing_exports"],
                "md": str(md_path),
                "html": str(html_path),
            }
        )

    summary = {
        "generated_at": generated_at,
        "status": "ready",
        "reviewers": len(reviewer_pages),
        "total_rows": assignments["total_rows"],
        "total_shards": assignments["total_shards"],
        "labeled_rows": progress["labeled_rows"],
        "missing_shard_exports": progress["missing_shard_exports"],
        "index_md": str(args.out_md),
        "index_html": str(args.out_html),
        "reviewer_pages": reviewer_pages,
        "safe_process_command": SAFE_PROCESS_COMMAND,
        "low_level_import_command": LOW_LEVEL_IMPORT_COMMAND,
        "counting_rule": "Reviewer handoff pages only organize work. Hours count only after labels are exported, merged, applied, and accepted.",
        "source_artifacts": {"assignments": str(args.assignments), "progress": str(args.progress)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_rows = [
        [
            row["reviewer"],
            row["status"],
            f"{row['labeled_rows']} / {row['rows']}",
            row["missing_exports"],
            md_link("html", row["html"]),
            md_link("md", row["md"]),
        ]
        for row in reviewer_pages
    ]
    md = [
        "# Low-risk reviewer handoffs",
        "",
        f"Generated: {generated_at}",
        "",
        f"Status: **{summary['status']}**. Reviewers: **{summary['reviewers']}**. Rows: **{summary['labeled_rows']} / {summary['total_rows']}**. Missing shard exports: **{summary['missing_shard_exports']}**.",
        f"After all ten shard exports exist in Downloads, run the safe processor with: `{SAFE_PROCESS_COMMAND}`",
        "",
        *line_table(["Reviewer", "Status", "Rows", "Missing exports", "HTML", "MD"], md_rows),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")

    html_rows = "\n".join(
        "<tr>"
        f"<td>{esc(row['reviewer'])}</td>"
        f"<td>{esc(row['status'])}</td>"
        f"<td>{row['labeled_rows']} / {row['rows']}</td>"
        f"<td>{row['missing_exports']}</td>"
        f"<td><a href=\"{uri(row['html'])}\">open</a></td>"
        f"<td><a href=\"{uri(row['md'])}\">md</a></td>"
        "</tr>"
        for row in reviewer_pages
    )
    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Low-Risk Reviewer Handoffs</title>
  <style>
    body {{ margin:0; font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:#17212b; background:#f7f8fa; }}
    header {{ padding:16px 20px; background:#fff; border-bottom:1px solid #d7dde3; }}
    main {{ max-width:980px; margin:0 auto; padding:18px; }}
    table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid #d7dde3; }}
    th, td {{ border-bottom:1px solid #d7dde3; padding:8px 10px; text-align:left; }}
    th {{ background:#eef2f6; }}
    a {{ color:#124f7c; text-decoration:none; }}
  </style>
</head>
<body>
<header><h1>Low-Risk Reviewer Handoffs</h1><div>Generated {esc(generated_at)}</div></header>
<main>
  <p>Rows labeled {summary['labeled_rows']} / {summary['total_rows']}; missing shard exports {summary['missing_shard_exports']}.</p>
  <p>After all ten shard exports exist in Downloads, run the safe processor with: <code>{esc(SAFE_PROCESS_COMMAND)}</code></p>
  <table>
    <thead><tr><th>Reviewer</th><th>Status</th><th>Rows</th><th>Missing exports</th><th>HTML</th><th>MD</th></tr></thead>
    <tbody>{html_rows}</tbody>
  </table>
</main>
</body>
</html>
"""
    args.out_html.write_text(html_text, encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    print(args.out_html)


if __name__ == "__main__":
    main()
