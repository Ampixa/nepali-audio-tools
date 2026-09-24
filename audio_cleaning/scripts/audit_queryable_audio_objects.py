#!/usr/bin/env python3
"""Audit final queryable rows against a checksummed accepted-audio object store."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq


AUDITOR_VERSION = "queryable_audio_object_auditor_v1"
FINAL_COLUMNS = {
    "id",
    "final_accepted",
    "audio_resolved_ref",
    "retrieval_id",
    "audio_fingerprint",
    "sample_rate",
    "channels",
}
LEDGER_REQUIRED_KEYS = {
    "audio_resolved_ref",
    "retrieval_id",
    "audio_fingerprint",
    "object_path",
    "object_sha256",
    "size_bytes",
    "sample_rate",
    "channels",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_sha256(value: Any) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def canonical_json_int(value: Any, minimum: int) -> int | None:
    if type(value) is not int or value < minimum:
        return None
    return value


def read_ledger(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            missing = sorted(LEDGER_REQUIRED_KEYS - row.keys())
            if missing:
                raise ValueError(f"{path}:{line_number}: missing keys {missing}")
            row["_line_number"] = line_number
            rows.append(row)
    return rows


def audit(
    segments_path: Path,
    object_ledger_path: Path,
    audio_root: Path,
    expected_segments_sha256: str | None = None,
    expected_ledger_sha256: str | None = None,
    verify_content_hashes: bool = True,
    batch_size: int = 65_536,
) -> dict[str, Any]:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    segments_sha256 = sha256_file(segments_path)
    ledger_sha256 = sha256_file(object_ledger_path)
    if expected_segments_sha256 and segments_sha256 != expected_segments_sha256:
        raise ValueError(
            f"sha256 mismatch for {segments_path}: expected {expected_segments_sha256}, "
            f"got {segments_sha256}"
        )
    if expected_ledger_sha256 and ledger_sha256 != expected_ledger_sha256:
        raise ValueError(
            f"sha256 mismatch for {object_ledger_path}: expected {expected_ledger_sha256}, "
            f"got {ledger_sha256}"
        )
    root = audio_root.resolve()
    if not root.is_dir():
        raise ValueError(f"audio root is not a directory: {audio_root}")

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, item_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": item_id, "detail": detail})

    parquet = pq.ParquetFile(segments_path)
    missing_columns = sorted(FINAL_COLUMNS - set(parquet.schema_arrow.names))
    if missing_columns:
        raise ValueError(
            f"segment index is missing required columns: {missing_columns}"
        )
    final_rows: dict[str, dict[str, Any]] = {}
    final_refs: set[str] = set()
    for batch in parquet.iter_batches(
        batch_size=batch_size, columns=sorted(FINAL_COLUMNS)
    ):
        selected = batch.filter(pc.equal(batch["final_accepted"], True))
        for row in selected.to_pylist():
            row_id = str(row.get("id") or "").strip()
            ref = str(row.get("audio_resolved_ref") or "").strip()
            if not row_id:
                issue("empty_final_id", "<unknown>", "final row ID is empty")
                continue
            if row_id in final_rows:
                issue("duplicate_final_id", row_id, "final row appears more than once")
            final_rows[row_id] = row
            if not ref:
                issue("empty_final_audio_ref", row_id, "audio_resolved_ref is empty")
            elif ref in final_refs:
                issue("duplicate_final_audio_ref", row_id, ref)
            final_refs.add(ref)

    ledger_rows = read_ledger(object_ledger_path)
    ledger_by_ref: dict[str, dict[str, Any]] = {}
    object_claims: dict[str, tuple[str, int]] = {}
    object_paths: dict[str, Path] = {}
    for row in ledger_rows:
        line_number = int(row["_line_number"])
        ref = str(row.get("audio_resolved_ref") or "").strip()
        item_id = ref or f"ledger_line:{line_number}"
        if not ref:
            issue("empty_ledger_audio_ref", item_id, "audio_resolved_ref is empty")
        elif ref in ledger_by_ref:
            issue("duplicate_ledger_audio_ref", item_id, ref)
        else:
            ledger_by_ref[ref] = row

        relative_text = str(row.get("object_path") or "").strip()
        relative = Path(relative_text)
        if not relative_text or relative.is_absolute() or ".." in relative.parts:
            issue("unsafe_object_path", item_id, relative_text)
            continue
        object_path = (root / relative).resolve()
        try:
            object_path.relative_to(root)
        except ValueError:
            issue("unsafe_object_path", item_id, relative_text)
            continue
        object_paths[relative.as_posix()] = object_path

        object_sha256 = str(row.get("object_sha256") or "")
        size_bytes = canonical_json_int(row.get("size_bytes"), 0)
        if not is_sha256(object_sha256):
            issue("invalid_object_sha256", item_id, object_sha256)
        if size_bytes is None:
            issue("invalid_object_size", item_id, str(row.get("size_bytes")))
            size_bytes = -1
        for key in ("sample_rate", "channels"):
            if canonical_json_int(row.get(key), 1) is None:
                issue(
                    f"invalid_ledger_{key}",
                    item_id,
                    f"expected a positive JSON integer, got {row.get(key)!r}",
                )
        claim = (object_sha256, size_bytes)
        previous_claim = object_claims.get(relative.as_posix())
        if previous_claim is not None and previous_claim != claim:
            issue(
                "inconsistent_shared_object_claim",
                item_id,
                f"{relative.as_posix()}: {previous_claim!r} vs {claim!r}",
            )
        object_claims[relative.as_posix()] = claim

    for row_id, row in final_rows.items():
        ref = str(row.get("audio_resolved_ref") or "").strip()
        ledger_row = ledger_by_ref.get(ref)
        if ledger_row is None:
            issue("unresolved_final_audio_ref", row_id, ref)
            continue
        for key in ("retrieval_id", "audio_fingerprint"):
            if str(row.get(key) or "") != str(ledger_row.get(key) or ""):
                issue(
                    "row_ledger_mismatch",
                    row_id,
                    f"{key}: row={row.get(key)!r}, ledger={ledger_row.get(key)!r}",
                )
        for key in ("sample_rate", "channels"):
            row_value = canonical_json_int(row.get(key), 1)
            ledger_value = canonical_json_int(ledger_row.get(key), 1)
            if row_value is None:
                issue(
                    "row_ledger_mismatch",
                    row_id,
                    f"segment {key} is not a positive integer",
                )
                continue
            if ledger_value is None:
                continue
            if row_value != ledger_value:
                issue(
                    "row_ledger_mismatch",
                    row_id,
                    f"{key}: row={row_value}, ledger={ledger_value}",
                )

    for ref in sorted(set(ledger_by_ref) - final_refs):
        issue(
            "orphan_ledger_reference",
            ref,
            "ledger reference is not used by a final row",
        )

    disk_files: dict[str, Path] = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            issue(
                "symlink_in_audio_root",
                path.relative_to(root).as_posix(),
                "accepted object stores must contain regular files only",
            )
        elif path.is_file():
            disk_files[path.relative_to(root).as_posix()] = path
    for relative in sorted(set(disk_files) - set(object_paths)):
        issue("orphan_disk_object", relative, "file is absent from the object ledger")
    for relative in sorted(set(object_paths) - set(disk_files)):
        issue(
            "missing_disk_object",
            relative,
            "ledgered object is absent from the audio root",
        )

    verified_objects = 0
    verified_bytes = 0
    if verify_content_hashes:
        for relative in sorted(set(object_paths) & set(disk_files)):
            path = disk_files[relative]
            expected_sha256, expected_size = object_claims[relative]
            if not is_sha256(expected_sha256) or expected_size < 0:
                continue
            stat_size = path.stat().st_size
            if stat_size != expected_size:
                issue(
                    "object_size_mismatch",
                    relative,
                    f"expected {expected_size}, got {stat_size}",
                )
                continue
            actual_sha256 = sha256_file(path)
            if actual_sha256 != expected_sha256:
                issue(
                    "object_sha256_mismatch",
                    relative,
                    f"expected {expected_sha256}, got {actual_sha256}",
                )
                continue
            verified_objects += 1
            verified_bytes += stat_size

    total_issues = sum(issue_counts.values())
    hash_gate_complete = verify_content_hashes and verified_objects == len(object_paths)
    ready = total_issues == 0 and hash_gate_complete
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "segments": str(segments_path.resolve()),
        "segments_sha256": segments_sha256,
        "object_ledger": str(object_ledger_path.resolve()),
        "object_ledger_sha256": ledger_sha256,
        "audio_root": str(root),
        "final_rows": len(final_rows),
        "unique_final_audio_refs": len(final_refs),
        "ledger_rows": len(ledger_rows),
        "unique_ledger_audio_refs": len(ledger_by_ref),
        "unique_ledger_objects": len(object_paths),
        "disk_objects": len(disk_files),
        "content_hash_verification_requested": verify_content_hashes,
        "content_hash_verified_objects": verified_objects,
        "content_hash_verified_bytes": verified_bytes,
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "zero_unresolved_final_audio_refs": issue_counts["unresolved_final_audio_ref"]
        == 0,
        "zero_orphan_ledger_references": issue_counts["orphan_ledger_reference"] == 0,
        "zero_orphan_disk_objects": issue_counts["orphan_disk_object"] == 0,
        "ready_for_counting": ready,
        "counting_rule": (
            "Final hours require a passed object audit with full content-hash verification."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256")
    parser.add_argument("--object-ledger", type=Path, required=True)
    parser.add_argument("--object-ledger-sha256")
    parser.add_argument("--audio-root", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--skip-content-hashes", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.segments,
        args.object_ledger,
        args.audio_root,
        args.segments_sha256,
        args.object_ledger_sha256,
        not args.skip_content_hashes,
        args.batch_size,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_for_counting"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
