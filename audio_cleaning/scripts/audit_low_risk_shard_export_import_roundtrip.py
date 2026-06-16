#!/usr/bin/env python3
"""Synthetic roundtrip for downloaded shard export import, merge, and apply."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PY = sys.executable
DEFAULT_SHARDS = CATALOG / "low_risk_review_shards_20260614.json"
DEFAULT_WORK = CATALOG / "low_risk_shard_export_import_roundtrip_work_20260614"
DEFAULT_OUT_JSON = CATALOG / "low_risk_shard_export_import_roundtrip_audit_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_shard_export_import_roundtrip_audit_20260614.md"
PASS_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker", "label_speaker_suitable_tts"]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def label_rows(sheet: Path) -> tuple[list[str], list[dict[str, str]]]:
    fieldnames, rows = read_tsv(sheet)
    out: list[dict[str, str]] = []
    for row in rows:
        item = dict(row)
        for field in PASS_FIELDS:
            if field in fieldnames:
                item[field] = "pass"
        if "notes" in fieldnames:
            item["notes"] = "shard_export_import_roundtrip_pass"
        out.append(item)
    return fieldnames, out


def run(cmd: list[str]) -> dict[str, Any]:
    result = subprocess.run(cmd, cwd=ROOT.parent, text=True, capture_output=True, check=False)
    return {
        "command": cmd,
        "returncode": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }


def rewrite_shards_and_downloads(shards: dict[str, Any], work: Path) -> dict[str, Any]:
    temp = json.loads(json.dumps(shards))
    downloads = work / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    for pack in temp["packs"]:
        pack_dir = work / pack["name"]
        pack_dir.mkdir(parents=True, exist_ok=True)
        pack["canonical_expected_export"] = str(pack_dir / Path(pack["canonical_expected_export"]).name)
        pack["canonical_review_sheet_copy"] = str(pack_dir / "canonical_review_sheet.copy.tsv")
        shutil.copy2(pack["canonical_review_sheet"], pack["canonical_review_sheet_copy"])
        for shard in pack["shards"]:
            original_export = Path(shard["expected_shard_export"])
            fields, rows = label_rows(Path(shard["review_sheet"]))
            downloaded_export = downloads / original_export.name
            write_tsv(downloaded_export, fields, rows)
            shard["expected_shard_export"] = str(pack_dir / original_export.name)
    temp["roundtrip_downloads_dir"] = str(downloads)
    return temp


def apply_merged_pack(pack: dict[str, Any], work: Path) -> dict[str, Any]:
    sheet_copy = Path(pack["canonical_review_sheet_copy"])
    canonical_export = Path(pack["canonical_expected_export"])
    out_json = work / pack["name"] / "apply_merged_summary.json"
    result = run(
        [
            PY,
            str(ROOT / "scripts" / "apply_listening_labels_to_review_sheet.py"),
            "--review-sheet",
            str(sheet_copy),
            "--labels",
            str(canonical_export),
            "--out-json",
            str(out_json),
            "--write",
        ]
    )
    apply_summary = read_json(out_json) if out_json.exists() else {}
    ok = (
        result["returncode"] == 0
        and apply_summary.get("exported_rows_with_any_label") == pack["rows"]
        and apply_summary.get("rows_to_update") == pack["rows"]
        and apply_summary.get("missing_label_rows") == []
        and apply_summary.get("duplicate_label_keys") == []
    )
    return {
        "pack": pack["name"],
        "expected_rows": pack["rows"],
        "canonical_export_exists": canonical_export.exists(),
        "apply_returncode": result["returncode"],
        "exported_rows_with_any_label": apply_summary.get("exported_rows_with_any_label"),
        "rows_to_update": apply_summary.get("rows_to_update"),
        "missing_label_rows": apply_summary.get("missing_label_rows", []),
        "duplicate_label_keys": apply_summary.get("duplicate_label_keys", []),
        "status": "ok" if ok else "broken",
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
    parser.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    if args.work_dir.exists():
        shutil.rmtree(args.work_dir)
    args.work_dir.mkdir(parents=True)
    shards = read_json(args.shards)
    temp_shards = rewrite_shards_and_downloads(shards, args.work_dir)
    downloads = Path(temp_shards["roundtrip_downloads_dir"])
    temp_shards_path = args.work_dir / "low_risk_review_shards.temp.json"
    temp_import_json = args.work_dir / "import_summary.json"
    temp_import_md = args.work_dir / "import_summary.md"
    temp_merge_json = args.work_dir / "merge_summary.json"
    temp_merge_md = args.work_dir / "merge_summary.md"
    temp_shards_path.write_text(json.dumps(temp_shards, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    import_result = run(
        [
            PY,
            str(ROOT / "scripts" / "import_low_risk_shard_exports.py"),
            "--shards",
            str(temp_shards_path),
            "--source-dir",
            str(downloads),
            "--out-json",
            str(temp_import_json),
            "--out-md",
            str(temp_import_md),
            "--write",
        ]
    )
    import_summary = read_json(temp_import_json) if temp_import_json.exists() else {}
    merge_result = run(
        [
            PY,
            str(ROOT / "scripts" / "merge_low_risk_review_shard_exports.py"),
            "--shards",
            str(temp_shards_path),
            "--out-json",
            str(temp_merge_json),
            "--out-md",
            str(temp_merge_md),
            "--write",
        ]
    )
    merge_summary = read_json(temp_merge_json) if temp_merge_json.exists() else {}
    apply_rows = [apply_merged_pack(pack, args.work_dir) for pack in temp_shards["packs"]]
    broken_apply = [row for row in apply_rows if row["status"] != "ok"]
    ok = (
        import_result["returncode"] == 0
        and import_summary.get("status") == "ok"
        and import_summary.get("mode") == "write"
        and import_summary.get("copied") == shards["shard_rows"]
        and import_summary.get("missing_source") == 0
        and import_summary.get("ambiguous_multiple_sources") == 0
        and import_summary.get("renamed_duplicate_sources") == 0
        and merge_result["returncode"] == 0
        and merge_summary.get("status") == "ready_to_apply"
        and merge_summary.get("missing_shard_exports") == 0
        and merge_summary.get("merged_rows") == shards["review_rows"]
        and not broken_apply
    )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ok" if ok else "broken",
        "mode": "temp_synthetic_download_import_pass",
        "shard_rows": shards["shard_rows"],
        "review_rows": shards["review_rows"],
        "import_returncode": import_result["returncode"],
        "import_status": import_summary.get("status"),
        "import_copied": import_summary.get("copied"),
        "import_missing_source": import_summary.get("missing_source"),
        "import_ambiguous_sources": import_summary.get("ambiguous_multiple_sources"),
        "import_renamed_duplicate_sources": import_summary.get("renamed_duplicate_sources"),
        "merge_returncode": merge_result["returncode"],
        "merge_status": merge_summary.get("status"),
        "merge_missing_shard_exports": merge_summary.get("missing_shard_exports"),
        "merge_merged_rows": merge_summary.get("merged_rows"),
        "apply_pack_rows": len(apply_rows),
        "apply_ok_pack_rows": sum(1 for row in apply_rows if row["status"] == "ok"),
        "apply_rows_to_update": sum(int(row.get("rows_to_update") or 0) for row in apply_rows),
        "apply_rows": apply_rows,
        "counting_rule": "Synthetic downloads are imported, merged, and applied only inside a temp work directory. This proves plumbing and counts 0 clean hours.",
        "source_artifacts": {"shards": str(args.shards)},
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Low-risk shard export import roundtrip audit",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", summary["status"]],
                ["shards", summary["shard_rows"]],
                ["review rows", summary["review_rows"]],
                ["import copied", summary["import_copied"]],
                ["import missing source", summary["import_missing_source"]],
                ["import ambiguous sources", summary["import_ambiguous_sources"]],
                ["import renamed duplicate sources", summary["import_renamed_duplicate_sources"]],
                ["merge status", summary["merge_status"]],
                ["merge merged rows", summary["merge_merged_rows"]],
                ["apply ok packs", f"{summary['apply_ok_pack_rows']} / {summary['apply_pack_rows']}"],
                ["apply rows to update", summary["apply_rows_to_update"]],
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if summary["status"] != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
