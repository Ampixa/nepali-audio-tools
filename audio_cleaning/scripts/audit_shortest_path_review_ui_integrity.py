#!/usr/bin/env python3
"""Audit browser-review UI integrity for the shortest labeling path."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_RUNBOOK = CATALOG / "shortest_path_labeling_runbook_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "shortest_path_review_ui_integrity_20260614.json"
DEFAULT_OUT_MD = CATALOG / "shortest_path_review_ui_integrity_20260614.md"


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
    if not match:
        return []
    return json.loads(match.group(1))


def extract_label_controls(html: str) -> list[str]:
    for name in ["labelFields", "labelKeys"]:
        match = re.search(rf"const {name} = (\[.*?\]);", html, flags=re.S)
        if match:
            return json.loads(match.group(1))
    return []


def audit_pack(pack: dict[str, Any]) -> dict[str, Any]:
    html_path = resolve(pack["review_html"])
    sheet_path = resolve(pack["review_sheet"])
    html_exists = html_path.exists()
    sheet_exists = sheet_path.exists()
    html = html_path.read_text(encoding="utf-8") if html_exists else ""
    rows = extract_rows(html) if html else []
    audio_sources = [str(row.get("audio_src") or row.get("audio_file") or "") for row in rows]
    audio_paths = [resolve(src, base=html_path.parent) for src in audio_sources if src]
    missing_audio = [str(path) for path in audio_paths if not path.exists()]
    export_format = pack["export_format"]
    expected_export_name = Path(pack["expected_exported_labels"]).name
    if export_format == "JSONL":
        export_control_ok = "export JSONL" in html and expected_export_name in html
    else:
        export_control_ok = "Export TSV" in html and expected_export_name in html
    local_storage_ok = "localStorage" in html
    audio_tag_ok = "<audio" in html
    required_label_fields = ["label_audio_clean", "label_text_match", "label_single_speaker"]
    if pack["group"] == "AI4Bharat_IndicVoices_R_Nepali" and pack["pack_kind"] == "strict_random":
        required_label_fields.append("label_speaker_suitable_tts")
    label_controls = extract_label_controls(html)
    missing_label_controls = [field for field in required_label_fields if field not in label_controls]
    row_count_matches = len(rows) == int(pack["rows"])
    status = "ok" if (
        html_exists
        and sheet_exists
        and row_count_matches
        and not missing_audio
        and export_control_ok
        and local_storage_ok
        and audio_tag_ok
        and not missing_label_controls
    ) else "broken"
    return {
        "order": pack["order"],
        "group": pack["group"],
        "pack_kind": pack["pack_kind"],
        "expected_rows": int(pack["rows"]),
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
        "export_format": export_format,
        "expected_export_name": expected_export_name,
        "export_control_ok": export_control_ok,
        "local_storage_ok": local_storage_ok,
        "audio_tag_ok": audio_tag_ok,
        "missing_label_controls": missing_label_controls,
        "label_controls": label_controls,
        "status": status,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    runbook = read_json(args.runbook)
    rows = [audit_pack(pack) for pack in runbook["packs"]]
    broken_rows = [row for row in rows if row["status"] != "ok"]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ok" if not broken_rows else "broken",
        "pack_rows": len(rows),
        "ok_pack_rows": sum(1 for row in rows if row["status"] == "ok"),
        "broken_pack_rows": len(broken_rows),
        "expected_review_rows": sum(row["expected_rows"] for row in rows),
        "embedded_review_rows": sum(row["embedded_rows"] for row in rows),
        "audio_files_checked": sum(row["audio_files_checked"] for row in rows),
        "missing_audio_files": sum(row["missing_audio_files"] for row in rows),
        "missing_html_files": sum(0 if row["html_exists"] else 1 for row in rows),
        "missing_sheet_files": sum(0 if row["sheet_exists"] else 1 for row in rows),
        "export_control_failures": sum(0 if row["export_control_ok"] else 1 for row in rows),
        "label_control_failures": sum(1 for row in rows if row["missing_label_controls"]),
        "rows": rows,
        "source_artifacts": {"runbook": str(args.runbook)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Shortest-path review UI integrity",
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
                ["label control failures", summary["label_control_failures"]],
            ],
        ),
        "",
        "## Packs",
        "",
        *line_table(
            ["Order", "Group", "Pack", "Rows", "Audio checked", "Missing audio", "Export", "Labels", "Status"],
            [
                [
                    row["order"],
                    row["group"],
                    row["pack_kind"],
                    f"{row['embedded_rows']}/{row['expected_rows']}",
                    row["audio_files_checked"],
                    row["missing_audio_files"],
                    row["export_control_ok"],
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


if __name__ == "__main__":
    main()
