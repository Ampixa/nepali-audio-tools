#!/usr/bin/env python3
"""Audit private HF clean manifest accounting against accepted ASR markers.

This does not count new hours. It makes the clean-manifest ledger explicit so
accepted, excluded/superseded, legacy shard-only, and unaccounted manifests are
visible in one artifact.
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MANIFEST_ROOT = CATALOG / "hf_manifests" / "clean"
DEFAULT_RELEASE = DEFAULT_MANIFEST_ROOT / "releases" / "nepali_asr_clean_accepted_20260511.json"
DEFAULT_ACCEPTED_AUDIT = CATALOG / "hf_accepted_asr_release_audit_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "private_hf_clean_manifest_accounting_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "private_hf_clean_manifest_accounting_20260614.tsv"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def r6(value: Any) -> float | None:
    if value is None:
        return None
    return round(float(value), 6)


def rel_prefix(path: Path, root: Path) -> str:
    return f"clean/{path.parent.relative_to(root).as_posix()}"


def find_promotion_summary(manifest_path: Path) -> dict[str, Any] | None:
    promotion = manifest_path.parent / "promotion_summary.json"
    if not promotion.exists():
        return None
    return read_json(promotion)


def classify_manifest(
    *,
    prefix: str,
    manifest: dict[str, Any],
    promotion: dict[str, Any] | None,
    accepted_by_prefix: dict[str, dict[str, Any]],
    release_by_prefix: dict[str, dict[str, Any]],
    excluded_by_prefix: dict[str, dict[str, Any]],
) -> tuple[str, str, float]:
    if prefix in accepted_by_prefix:
        return "accepted_counted", "present in authoritative accepted ASR audit", float(accepted_by_prefix[prefix]["hours"])
    if prefix in release_by_prefix:
        return "accepted_release_only", "present in local release marker but not accepted audit", float(release_by_prefix[prefix]["hours"])
    if prefix in excluded_by_prefix:
        return "excluded_not_counted", excluded_by_prefix[prefix].get("reason", "listed in excluded_prefixes"), 0.0
    if "rows" not in manifest and "hours" not in manifest:
        return "legacy_shard_only_not_hour_countable", "manifest has shard bytes/files but no rows or hours", 0.0
    if promotion and promotion.get("rejected_rows") == 0 and promotion.get("accepted_rows") == manifest.get("rows"):
        return "unaccounted_with_hours_not_counted", "hour-bearing promotion exists but no accepted/excluded marker matched", 0.0
    return "unaccounted_not_counted", "not present in accepted or excluded markers", 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-root", type=Path, default=DEFAULT_MANIFEST_ROOT)
    parser.add_argument("--release", type=Path, default=DEFAULT_RELEASE)
    parser.add_argument("--accepted-audit", type=Path, default=DEFAULT_ACCEPTED_AUDIT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    release = read_json(args.release)
    accepted_audit = read_json(args.accepted_audit)

    release_by_prefix = {row["hf_prefix"]: row for row in release.get("datasets", [])}
    accepted_by_prefix = {row["hf_prefix"]: row for row in accepted_audit.get("datasets", [])}
    excluded_by_prefix = {
        row["hf_prefix"]: row
        for row in list(release.get("excluded_prefixes", [])) + list(accepted_audit.get("excluded_prefixes", []))
    }

    rows: list[dict[str, Any]] = []
    for manifest_path in sorted(args.manifest_root.glob("v*/**/manifest.json")):
        manifest = read_json(manifest_path)
        promotion = find_promotion_summary(manifest_path)
        prefix = rel_prefix(manifest_path, args.manifest_root)
        status, reason, counted_hours = classify_manifest(
            prefix=prefix,
            manifest=manifest,
            promotion=promotion,
            accepted_by_prefix=accepted_by_prefix,
            release_by_prefix=release_by_prefix,
            excluded_by_prefix=excluded_by_prefix,
        )
        accepted_row = accepted_by_prefix.get(prefix) or release_by_prefix.get(prefix) or {}
        rows.append(
            {
                "hf_prefix": prefix,
                "dataset_name": manifest.get("dataset_name") or accepted_row.get("name") or manifest_path.parent.name,
                "status": status,
                "reason": reason,
                "manifest_rows": manifest.get("rows"),
                "manifest_hours": r6(manifest.get("hours")),
                "manifest_missing_audio": manifest.get("missing_audio"),
                "manifest_payload_bytes": manifest.get("payload_bytes"),
                "manifest_shards": len(manifest.get("shards", [])),
                "promotion_accepted_rows": None if promotion is None else promotion.get("accepted_rows"),
                "promotion_rejected_rows": None if promotion is None else promotion.get("rejected_rows"),
                "promotion_accepted_hours": None if promotion is None else r6(promotion.get("accepted_hours")),
                "accepted_marker_rows": accepted_row.get("rows"),
                "accepted_marker_hours": r6(accepted_row.get("hours")),
                "counted_clean_hours": r6(counted_hours),
            }
        )

    present_prefixes = {row["hf_prefix"] for row in rows}
    missing_accepted_prefixes = [
        {
            "hf_prefix": prefix,
            "dataset_name": row["name"],
            "rows": row.get("rows"),
            "hours": r6(row.get("hours")),
            "status": "accepted_marker_missing_local_manifest",
            "reason": "accepted ASR audit counts this prefix, but local hf_manifests mirror has no manifest.json for it",
        }
        for prefix, row in sorted(accepted_by_prefix.items())
        if prefix not in present_prefixes
    ]

    unaccounted_hour_rows = [
        row
        for row in rows
        if row["status"] == "unaccounted_with_hours_not_counted" and float(row.get("manifest_hours") or 0.0) > 0
    ]
    known_holes = [
        "A local manifest proves packaging metadata, not audio cleanliness by itself.",
        "Legacy v0 manifests do not carry rows/hours, so they are not additive candidates without source manifests.",
        "The excluded YouTube silver batch has stable generated/source captions but is quarantined for rolling-caption alignment drift.",
    ]
    if missing_accepted_prefixes:
        known_holes.insert(
            1,
            "At least one accepted prefix is counted by the accepted audit but its local mirrored manifest is absent here.",
        )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "manifest_root": str(args.manifest_root),
        "release_marker": str(args.release),
        "accepted_audit": str(args.accepted_audit),
        "accepted_marker_total_hours": r6(accepted_audit["marker_total_hours"]),
        "accepted_marker_dataset_count": accepted_audit["dataset_count"],
        "local_manifest_count": len(rows),
        "local_hour_bearing_manifest_count": sum(1 for row in rows if row.get("manifest_hours") is not None),
        "accepted_counted_local_manifest_count": sum(1 for row in rows if row["status"] == "accepted_counted"),
        "accepted_counted_local_manifest_hours": r6(
            sum(float(row["counted_clean_hours"] or 0.0) for row in rows if row["status"] == "accepted_counted")
        ),
        "excluded_not_counted_manifest_count": sum(1 for row in rows if row["status"] == "excluded_not_counted"),
        "legacy_shard_only_manifest_count": sum(1 for row in rows if row["status"] == "legacy_shard_only_not_hour_countable"),
        "unaccounted_hour_bearing_manifest_count": len(unaccounted_hour_rows),
        "unaccounted_hour_bearing_manifest_hours": r6(sum(float(row["manifest_hours"] or 0.0) for row in unaccounted_hour_rows)),
        "missing_accepted_local_manifest_count": len(missing_accepted_prefixes),
        "missing_accepted_local_manifest_hours": r6(sum(float(row["hours"] or 0.0) for row in missing_accepted_prefixes)),
        "missing_accepted_prefixes": missing_accepted_prefixes,
        "rows": rows,
        "counting_rule": (
            "Only the accepted ASR marker total is counted for clean-base hours. Local clean manifests are diagnostic "
            "unless their prefix is present in the authoritative accepted audit; excluded and unaccounted manifests remain 0h."
        ),
        "known_holes": known_holes,
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "hf_prefix",
            "dataset_name",
            "status",
            "reason",
            "manifest_rows",
            "manifest_hours",
            "manifest_missing_audio",
            "manifest_payload_bytes",
            "manifest_shards",
            "promotion_accepted_rows",
            "promotion_rejected_rows",
            "promotion_accepted_hours",
            "accepted_marker_rows",
            "accepted_marker_hours",
            "counted_clean_hours",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)

    print(json.dumps({"out_json": str(args.out_json), "out_tsv": str(args.out_tsv)}, indent=2))


if __name__ == "__main__":
    main()
