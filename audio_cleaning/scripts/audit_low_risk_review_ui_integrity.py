#!/usr/bin/env python3
"""Audit browser-review UI integrity for the focused low-risk 1000h path."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_HANDOFF = CATALOG / "low_risk_labeling_handoff_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_review_ui_integrity_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_review_ui_integrity_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def resolve(path: str | Path, *, base: Path | None = None) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    if str(path).startswith("audio_cleaning/"):
        return ROOT.parent / p
    if base is not None:
        return base / p
    return p


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def extract_rows(html: str) -> list[dict[str, Any]]:
    match = re.search(r"const rows = (\[.*?\]);\n", html, flags=re.S)
    if match:
        return json.loads(match.group(1))
    return []


def extract_label_controls(html: str) -> list[str]:
    for name in ["labelFields", "labelKeys"]:
        match = re.search(rf"const {name} = (\[.*?\]);", html, flags=re.S)
        if match:
            return json.loads(match.group(1))
    return []


def export_ok(html: str, expected_export: Path) -> bool:
    name = expected_export.name
    if name.endswith(".jsonl"):
        return "export JSONL" in html and name in html
    return "Export TSV" in html and name in html


def fast_pass_ok(html: str) -> bool:
    return any(marker in html for marker in ["markAllPassAndNext", "markAllPass()", "data-pass-row"])


def storage_scoped_ok(html: str) -> bool:
    return "localStorage" in html and "location.pathname" in html


def audit_row(row: dict[str, Any]) -> dict[str, Any]:
    html_path = resolve(row["review_html"])
    sheet_path = resolve(row["review_sheet"])
    export_path = resolve(row["expected_export"])
    html_exists = html_path.exists()
    sheet_exists = sheet_path.exists()
    html = html_path.read_text(encoding="utf-8") if html_exists else ""
    rows = extract_rows(html) if html else []
    audio_sources = [str(item.get("audio_src") or item.get("audio_file") or "") for item in rows]
    audio_paths = [resolve(src, base=html_path.parent) for src in audio_sources if src]
    missing_audio = [str(path) for path in audio_paths if not path.exists()]
    required_labels = ["label_audio_clean", "label_text_match", "label_single_speaker"]
    if row["name"].startswith("indicvoices_"):
        required_labels.append("label_speaker_suitable_tts")
    label_controls = extract_label_controls(html)
    missing_label_controls = [field for field in required_labels if field not in label_controls]
    row_count_matches = len(rows) == int(row["low_risk_rows_required"])
    ok = (
        html_exists
        and sheet_exists
        and row_count_matches
        and not missing_audio
        and export_ok(html, export_path)
        and storage_scoped_ok(html)
        and "<audio" in html
        and not missing_label_controls
        and fast_pass_ok(html)
    )
    return {
        "order": row["order"],
        "name": row["name"],
        "expected_rows": int(row["low_risk_rows_required"]),
        "html": str(html_path),
        "html_exists": html_exists,
        "sheet": str(sheet_path),
        "sheet_exists": sheet_exists,
        "embedded_rows": len(rows),
        "row_count_matches": row_count_matches,
        "audio_sources": len(audio_sources),
        "audio_files_checked": len(audio_paths),
        "missing_audio_files": len(missing_audio),
        "missing_audio_sample": missing_audio[:10],
        "expected_export_name": export_path.name,
        "export_control_ok": export_ok(html, export_path),
        "local_storage_ok": "localStorage" in html,
        "storage_scoped_ok": storage_scoped_ok(html),
        "audio_tag_ok": "<audio" in html,
        "fast_pass_control_ok": fast_pass_ok(html),
        "missing_label_controls": missing_label_controls,
        "label_controls": label_controls,
        "status": "ok" if ok else "broken",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--handoff", type=Path, default=DEFAULT_HANDOFF)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    handoff = read_json(args.handoff)
    rows = [audit_row(row) for row in handoff["rows"]]
    broken = [row for row in rows if row["status"] != "ok"]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ok" if not broken else "broken",
        "pack_rows": len(rows),
        "ok_pack_rows": sum(1 for row in rows if row["status"] == "ok"),
        "broken_pack_rows": len(broken),
        "expected_review_rows": sum(row["expected_rows"] for row in rows),
        "embedded_review_rows": sum(row["embedded_rows"] for row in rows),
        "audio_files_checked": sum(row["audio_files_checked"] for row in rows),
        "missing_audio_files": sum(row["missing_audio_files"] for row in rows),
        "missing_html_files": sum(0 if row["html_exists"] else 1 for row in rows),
        "missing_sheet_files": sum(0 if row["sheet_exists"] else 1 for row in rows),
        "export_control_failures": sum(0 if row["export_control_ok"] else 1 for row in rows),
        "storage_scope_failures": sum(0 if row["storage_scoped_ok"] else 1 for row in rows),
        "fast_pass_control_failures": sum(0 if row["fast_pass_control_ok"] else 1 for row in rows),
        "label_control_failures": sum(1 for row in rows if row["missing_label_controls"]),
        "rows": rows,
        "source_artifacts": {"handoff": str(args.handoff)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk review UI integrity",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        "## Summary",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["packs", summary["pack_rows"]],
                ["ok packs", summary["ok_pack_rows"]],
                ["broken packs", summary["broken_pack_rows"]],
                ["expected review rows", summary["expected_review_rows"]],
                ["embedded review rows", summary["embedded_review_rows"]],
                ["audio files checked", summary["audio_files_checked"]],
                ["missing audio files", summary["missing_audio_files"]],
                ["missing HTML files", summary["missing_html_files"]],
                ["missing sheets", summary["missing_sheet_files"]],
                ["export control failures", summary["export_control_failures"]],
                ["storage scope failures", summary["storage_scope_failures"]],
                ["fast pass control failures", summary["fast_pass_control_failures"]],
                ["label control failures", summary["label_control_failures"]],
            ],
        ),
        "",
        "## Packs",
        "",
        *line_table(
            ["Order", "Pack", "Rows", "Audio checked", "Missing audio", "Export", "Storage", "Fast pass", "Labels", "Status"],
            [
                [
                    row["order"],
                    row["name"],
                    f"{row['embedded_rows']}/{row['expected_rows']}",
                    row["audio_files_checked"],
                    row["missing_audio_files"],
                    row["export_control_ok"],
                    row["storage_scoped_ok"],
                    row["fast_pass_control_ok"],
                    "ok" if not row["missing_label_controls"] else ",".join(row["missing_label_controls"]),
                    row["status"],
                ]
                for row in rows
            ],
        ),
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if summary["status"] != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
