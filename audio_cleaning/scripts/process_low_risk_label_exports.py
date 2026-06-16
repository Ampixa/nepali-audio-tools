#!/usr/bin/env python3
"""Safely import and apply the complete low-risk label export set."""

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
DEFAULT_IMPORT_JSON = CATALOG / "low_risk_shard_export_import_20260614.json"
DEFAULT_APPLY_JSON = CATALOG / "available_label_apply_summary_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "low_risk_label_export_process_20260614.json"
DEFAULT_OUT_MD = CATALOG / "low_risk_label_export_process_20260614.md"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def run(cmd: list[str]) -> dict[str, Any]:
    result = subprocess.run(cmd, cwd=ROOT.parent, text=True, capture_output=True, check=False)
    return {
        "command": cmd,
        "returncode": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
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
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--write", action="store_true", help="Copy complete exports and apply labels if all 10 shards are present.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if the complete shard set is not present.")
    args = parser.parse_args()

    import_cmd = [PY, str(ROOT / "scripts" / "import_low_risk_shard_exports.py")]
    if args.write:
        import_cmd.append("--write")
    import_result = run(import_cmd)
    import_summary = read_json(DEFAULT_IMPORT_JSON) if DEFAULT_IMPORT_JSON.exists() else {}

    import_rows = import_summary.get("rows", [])
    expected_exports = int(import_summary.get("expected_exports") or 0)
    destination_present = sum(1 for row in import_rows if row.get("destination_exists") or row.get("status") in {"copied", "already_present"})
    complete_export_set = expected_exports > 0 and destination_present == expected_exports
    ambiguous_sources = int(import_summary.get("ambiguous_multiple_sources") or 0) + int(
        import_summary.get("renamed_duplicate_sources") or 0
    )

    apply_result: dict[str, Any] | None = None
    apply_summary: dict[str, Any] = {}
    if args.write and complete_export_set and ambiguous_sources == 0 and import_result["returncode"] == 0:
        apply_cmd = [PY, str(ROOT / "scripts" / "apply_available_shortest_path_labels.py"), "--write", "--refresh"]
        apply_result = run(apply_cmd)
        apply_summary = read_json(DEFAULT_APPLY_JSON) if DEFAULT_APPLY_JSON.exists() else {}

    if ambiguous_sources:
        status = "blocked_ambiguous_download_exports"
        next_action = "Remove duplicate matching exports from Downloads or copy the intended files manually, then rerun."
    elif not complete_export_set:
        status = "waiting_for_complete_10_shard_exports"
        next_action = "Wait for all 10 shard exports, then rerun with --write."
    elif not args.write:
        status = "ready_to_apply_complete_export_set"
        next_action = "Run this command with --write to copy exports, apply labels, refresh reports, and validate."
    elif apply_result and apply_result["returncode"] != 0:
        status = "apply_failed"
        next_action = "Inspect the apply command stderr/stdout in this artifact before rerunning."
    elif args.write:
        status = "applied_and_refreshed"
        next_action = "Inspect risk_exclusion_post_label_decision_20260614.md for the 1000h decision."
    else:
        status = "unknown"
        next_action = "Inspect generated artifacts."

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "write" if args.write else "dry_run",
        "status": status,
        "expected_exports": expected_exports,
        "destination_present": destination_present,
        "complete_export_set": complete_export_set,
        "ambiguous_sources": ambiguous_sources,
        "import_returncode": import_result["returncode"],
        "apply_returncode": apply_result["returncode"] if apply_result else None,
        "apply_status": apply_summary.get("status", ""),
        "post_apply_available_label_exports": apply_summary.get("available_label_exports", ""),
        "post_apply_missing_label_exports": apply_summary.get("missing_label_exports", ""),
        "next_action": next_action,
        "import_result": import_result,
        "apply_result": apply_result,
        "source_artifacts": {
            "import_summary": str(DEFAULT_IMPORT_JSON),
            "apply_summary": str(DEFAULT_APPLY_JSON),
        },
        "counting_rule": "This operator only imports/applies labels and refreshes reports. It does not accept hours; post-label decision, policy, packaging, and validation still control accounting.",
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Low-risk label export process",
        "",
        f"Generated: {out['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["mode", out["mode"]],
                ["status", out["status"]],
                ["expected exports", out["expected_exports"]],
                ["destination present", out["destination_present"]],
                ["complete export set", out["complete_export_set"]],
                ["ambiguous sources", out["ambiguous_sources"]],
                ["import returncode", out["import_returncode"]],
                ["apply returncode", out["apply_returncode"]],
                ["apply status", out["apply_status"]],
                ["next action", out["next_action"]],
            ],
        ),
        "",
        "Safe apply command:",
        "",
        "```bash",
        "python3 audio_cleaning/scripts/process_low_risk_label_exports.py --write",
        "```",
        "",
        f"Counting rule: {out['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)

    if args.strict and not complete_export_set:
        raise SystemExit(1)
    if apply_result and apply_result["returncode"] != 0:
        raise SystemExit(apply_result["returncode"])


if __name__ == "__main__":
    main()
