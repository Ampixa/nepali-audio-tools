#!/usr/bin/env python3
"""Write a local reviewer dashboard for the shortest labeling path."""

from __future__ import annotations

import argparse
import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_RUNBOOK = CATALOG / "shortest_path_labeling_runbook_20260614.json"
DEFAULT_STATUS = CATALOG / "shortest_path_labeling_status_20260614.json"
DEFAULT_UI_INTEGRITY = CATALOG / "shortest_path_review_ui_integrity_20260614.json"
DEFAULT_BLOCKER_BOARD = CATALOG / "clean_audio_1000h_closure_blocker_board_20260614.json"
DEFAULT_LOW_RISK_BACKFILL = CATALOG / "low_risk_backfill_review_packs_20260614" / "low_risk_backfill_summary.json"
DEFAULT_LOW_RISK_HANDOFF = CATALOG / "low_risk_labeling_handoff_20260614.json"
DEFAULT_LOW_RISK_UI_INTEGRITY = CATALOG / "low_risk_review_ui_integrity_20260614.json"
DEFAULT_LOW_RISK_APPLY_ROUNDTRIP = CATALOG / "low_risk_label_apply_roundtrip_audit_20260614.json"
DEFAULT_OUT_HTML = CATALOG / "shortest_path_labeling_dashboard_20260614.html"
DEFAULT_OUT_JSON = CATALOG / "shortest_path_labeling_dashboard_20260614.json"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def resolve(path: str | Path) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    if str(path).startswith("audio_cleaning/"):
        return ROOT.parent / p
    return p


def href(path: str | Path) -> str:
    return resolve(path).resolve().as_uri()


def code_block(lines: list[str]) -> str:
    return "\n".join(esc(line) for line in lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--status", type=Path, default=DEFAULT_STATUS)
    parser.add_argument("--ui-integrity", type=Path, default=DEFAULT_UI_INTEGRITY)
    parser.add_argument("--blocker-board", type=Path, default=DEFAULT_BLOCKER_BOARD)
    parser.add_argument("--low-risk-backfill", type=Path, default=DEFAULT_LOW_RISK_BACKFILL)
    parser.add_argument("--low-risk-handoff", type=Path, default=DEFAULT_LOW_RISK_HANDOFF)
    parser.add_argument("--low-risk-ui-integrity", type=Path, default=DEFAULT_LOW_RISK_UI_INTEGRITY)
    parser.add_argument("--low-risk-apply-roundtrip", type=Path, default=DEFAULT_LOW_RISK_APPLY_ROUNDTRIP)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    runbook = read_json(args.runbook)
    status = read_json(args.status)
    ui = read_json(args.ui_integrity)
    board = read_json(args.blocker_board)
    low_risk_backfill = read_json(args.low_risk_backfill) if args.low_risk_backfill.exists() else {}
    low_risk_handoff = read_json(args.low_risk_handoff) if args.low_risk_handoff.exists() else {}
    low_risk_ui = read_json(args.low_risk_ui_integrity) if args.low_risk_ui_integrity.exists() else {}
    low_risk_roundtrip = read_json(args.low_risk_apply_roundtrip) if args.low_risk_apply_roundtrip.exists() else {}
    status_by_pack = {(row["group"], row["pack_kind"]): row for row in status["rows"]}
    ui_by_pack = {(row["group"], row["pack_kind"]): row for row in ui["rows"]}

    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    rows_html: list[str] = []
    command_sections: list[str] = []
    for pack in runbook["packs"]:
        key = (pack["group"], pack["pack_kind"])
        state = status_by_pack[key]
        ui_state = ui_by_pack[key]
        rows_html.append(
            "<tr>"
            f"<td>{pack['order']}</td>"
            f"<td>{esc(pack['group'])}</td>"
            f"<td>{esc(pack['pack_kind'])}</td>"
            f"<td>{state['labeled_rows']} / {pack['rows']}</td>"
            f"<td>{esc(pack['export_format'])}</td>"
            f"<td>{'yes' if state['exported_labels_exists'] else 'no'}</td>"
            f"<td>{'ok' if ui_state['status'] == 'ok' else esc(ui_state['status'])}</td>"
            f"<td><a href=\"{href(pack['review_html'])}\">open review</a></td>"
            f"<td><a href=\"{href(pack['review_sheet'])}\">sheet</a></td>"
            "</tr>"
        )
        command_sections.append(
            "<section class=\"commands\">"
            f"<h3>{pack['order']}. {esc(pack['group'])} / {esc(pack['pack_kind'])}</h3>"
            f"<p>Expected export: <code>{esc(pack['expected_exported_labels'])}</code></p>"
            f"<pre><code>{code_block(pack['commands_after_export'])}</code></pre>"
            "</section>"
        )

    board_rows = "\n".join(
        "<tr>"
        f"<td>{row['rank']}</td>"
        f"<td>{esc(row['item'])}</td>"
        f"<td>{esc(row['hours'])}</td>"
        f"<td>{esc(row['owner'])}</td>"
        f"<td>{esc(row['status'])}</td>"
        f"<td>{esc(row['next_action'])}</td>"
        "</tr>"
        for row in board["rows"]
    )
    low_risk_rows = "\n".join(
        "<tr>"
        f"<td>{esc(name)}</td>"
        f"<td>{pack.get('sample_rows', '')}</td>"
        f"<td>{pack.get('unlabeled_rows', '')}</td>"
        f"<td>{pack.get('missing_audio_files', '')}</td>"
        f"<td><a href=\"{href(pack.get('review_html', ''))}\">open review</a></td>"
        f"<td><a href=\"{href(pack.get('review_sheet', ''))}\">sheet</a></td>"
        "</tr>"
        for name, pack in (low_risk_backfill.get("packs") or {}).items()
    )
    focused_low_risk_rows = "\n".join(
        "<tr>"
        f"<td>{row.get('order', '')}</td>"
        f"<td>{esc(row.get('name', ''))}</td>"
        f"<td>{row.get('labeled_low_risk_rows', '')} / {row.get('low_risk_rows_required', '')}</td>"
        f"<td>{'yes' if row.get('export_exists') else 'no'}</td>"
        f"<td>{esc(row.get('status', ''))}</td>"
        f"<td><a href=\"{href(row.get('review_html', ''))}\">open review</a></td>"
        f"<td><a href=\"{href(row.get('review_sheet', ''))}\">sheet</a></td>"
        f"<td>{esc(row.get('expected_export', ''))}</td>"
        "</tr>"
        for row in low_risk_handoff.get("rows", [])
    )

    summary = {
        "generated_at": generated_at,
        "status": "ready" if ui["status"] == "ok" else "ui_broken",
        "dashboard_html": str(args.out_html),
        "packs": len(runbook["packs"]),
        "total_rows": status["total_rows"],
        "labeled_rows": status["labeled_rows"],
        "unlabeled_rows": status["unlabeled_rows"],
        "ui_status": ui["status"],
        "ui_audio_files_checked": ui["audio_files_checked"],
        "ui_missing_audio_files": ui["missing_audio_files"],
        "risk_exclusion_backfill_status": low_risk_backfill.get("status", ""),
        "risk_exclusion_backfill_rows": low_risk_backfill.get("total_backfill_rows", 0),
        "risk_exclusion_backfill_unlabeled_rows": low_risk_backfill.get("unlabeled_rows", 0),
        "fast_low_risk_status": low_risk_handoff.get("status", ""),
        "fast_low_risk_rows": low_risk_handoff.get("required_low_risk_label_rows", 0),
        "fast_low_risk_labeled_rows": low_risk_handoff.get("labeled_low_risk_rows", 0),
        "fast_low_risk_candidate_hours": low_risk_handoff.get("candidate_hours", 0),
        "fast_low_risk_required_keep_pct": low_risk_handoff.get("required_keep_pct", 0),
        "fast_low_risk_ui_status": low_risk_ui.get("status", ""),
        "fast_low_risk_ui_audio_files_checked": low_risk_ui.get("audio_files_checked", 0),
        "fast_low_risk_roundtrip_status": low_risk_roundtrip.get("status", ""),
        "fast_low_risk_roundtrip_rows_to_update": low_risk_roundtrip.get("rows_to_update", 0),
        "source_artifacts": {
            "runbook": str(args.runbook),
            "status": str(args.status),
            "ui_integrity": str(args.ui_integrity),
            "blocker_board": str(args.blocker_board),
            "low_risk_backfill": str(args.low_risk_backfill),
            "low_risk_handoff": str(args.low_risk_handoff),
            "low_risk_ui_integrity": str(args.low_risk_ui_integrity),
            "low_risk_apply_roundtrip": str(args.low_risk_apply_roundtrip),
        },
    }

    html_text = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Shortest-Path Labeling Dashboard</title>
  <style>
    :root {{ color-scheme: light; --bg:#f7f8fa; --panel:#fff; --line:#d7dde3; --ink:#17212b; --muted:#5d6b78; --accent:#124f7c; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg); }}
    header {{ position:sticky; top:0; z-index:2; padding:14px 18px; border-bottom:1px solid var(--line); background:rgba(255,255,255,.96); }}
    h1 {{ margin:0; font-size:20px; letter-spacing:0; }}
    main {{ max-width:1280px; margin:0 auto; padding:18px; display:grid; gap:22px; }}
    .metrics {{ display:grid; grid-template-columns:repeat(6,minmax(120px,1fr)); gap:10px; }}
    .metric {{ background:var(--panel); border:1px solid var(--line); padding:10px; border-radius:6px; }}
    .metric b {{ display:block; font-size:18px; }}
    .metric span {{ color:var(--muted); font-size:12px; }}
    table {{ width:100%; border-collapse:collapse; background:var(--panel); border:1px solid var(--line); }}
    th, td {{ border-bottom:1px solid var(--line); padding:8px 10px; text-align:left; vertical-align:top; }}
    th {{ background:#eef2f6; font-weight:650; }}
    a {{ color:var(--accent); text-decoration:none; }}
    a:hover {{ text-decoration:underline; }}
    h2 {{ margin:0 0 8px; font-size:17px; }}
    h3 {{ margin:0 0 6px; font-size:15px; }}
    pre {{ margin:8px 0 0; padding:10px; overflow:auto; background:#101820; color:#f3f6f8; border-radius:6px; }}
    code {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:12px; }}
    .commands {{ border-top:1px solid var(--line); padding-top:12px; }}
    @media (max-width:900px) {{ .metrics {{ grid-template-columns:repeat(2,minmax(0,1fr)); }} table {{ font-size:12px; }} }}
  </style>
</head>
<body>
<header>
  <h1>Shortest-Path Labeling Dashboard</h1>
  <div>Generated {esc(generated_at)}</div>
</header>
<main>
  <section class="metrics">
    <div class="metric"><b>{status['labeled_rows']} / {status['total_rows']}</b><span>labeled rows</span></div>
    <div class="metric"><b>{status['exported_files_present']}</b><span>exported files present</span></div>
    <div class="metric"><b>{ui['ok_pack_rows']} / {ui['pack_rows']}</b><span>review UIs ok</span></div>
    <div class="metric"><b>{ui['audio_files_checked']}</b><span>audio files checked</span></div>
    <div class="metric"><b>{ui['missing_audio_files']}</b><span>missing audio files</span></div>
    <div class="metric"><b>{low_risk_handoff.get('labeled_low_risk_rows', 0)} / {low_risk_handoff.get('required_low_risk_label_rows', 0)}</b><span>fast low-risk labels</span></div>
  </section>
  <section>
    <h2>Fast Low-Risk Route</h2>
    <p>This is the current fastest 1000h path: {low_risk_handoff.get('required_low_risk_label_rows', 0)} focused labels over {low_risk_handoff.get('candidate_hours', 0)} candidate hours, requiring {low_risk_handoff.get('required_keep_pct', 0)}% keep rate. UI integrity is {esc(low_risk_ui.get('status', 'unknown'))}; apply roundtrip is {esc(low_risk_roundtrip.get('status', 'unknown'))} for {low_risk_roundtrip.get('rows_to_update', 0)} synthetic rows.</p>
    <table>
      <thead><tr><th>Order</th><th>Pack</th><th>Labeled</th><th>Export</th><th>Status</th><th>Review</th><th>Sheet</th><th>Expected export</th></tr></thead>
      <tbody>{focused_low_risk_rows}</tbody>
    </table>
  </section>
  <section>
    <h2>Review Queue</h2>
    <table>
      <thead><tr><th>Order</th><th>Group</th><th>Pack</th><th>Labeled</th><th>Export</th><th>File</th><th>UI</th><th>Review</th><th>Sheet</th></tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>
  </section>
  <section>
    <h2>Risk-Exclusion Backfill</h2>
    <p>Use this alternate path if machine-risk rows are excluded instead of accepted. Existing random packs already cover {low_risk_backfill.get('tts_existing_low_risk_rows', 0)} TTS low-risk rows and {low_risk_backfill.get('indic_existing_low_risk_rows', 0)} IndicVoices low-risk rows; these focused packs add {low_risk_backfill.get('total_backfill_rows', 0)} labels to restore low-risk sample depth. This does not count hours by itself.</p>
    <table>
      <thead><tr><th>Pack</th><th>Rows</th><th>Unlabeled</th><th>Missing audio</th><th>Review</th><th>Sheet</th></tr></thead>
      <tbody>{low_risk_rows}</tbody>
    </table>
  </section>
  <section>
    <h2>Closure Board</h2>
    <table>
      <thead><tr><th>Rank</th><th>Item</th><th>Hours</th><th>Owner</th><th>Status</th><th>Next action</th></tr></thead>
      <tbody>{board_rows}</tbody>
    </table>
  </section>
  <section>
    <h2>Commands After Export</h2>
    {''.join(command_sections)}
  </section>
</main>
</body>
</html>
"""
    args.out_html.write_text(html_text, encoding="utf-8")
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.out_html)
    print(args.out_json)


if __name__ == "__main__":
    main()
