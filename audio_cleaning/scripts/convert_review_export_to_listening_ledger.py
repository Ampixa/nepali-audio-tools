#!/usr/bin/env python3
"""Convert a completed local-review export into an auditable listening ledger."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


CONVERTER_VERSION = "listening_review_export_converter_v2"
REQUIRED_LABEL_KEYS = (
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
)
OPTIONAL_TTS_LABEL = "label_speaker_suitable_tts"
DECISIVE_LABELS = {"pass": True, "fail": False}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_sha256(label: str, expected: str, actual: str) -> None:
    normalized = expected.strip().lower()
    if len(normalized) != 64 or any(c not in "0123456789abcdef" for c in normalized):
        raise ValueError(f"{label} must be a 64-character lowercase SHA-256")
    if normalized != actual:
        raise ValueError(f"{label} mismatch: expected {normalized}, got {actual}")


def require_timestamp(value: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError("reviewed_at must not be empty")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"reviewed_at is not ISO 8601: {text!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("reviewed_at must include an explicit UTC offset or Z")
    return text


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            row["_line_number"] = line_number
            rows.append(row)
    if not rows:
        raise ValueError(f"{path}: review export is empty")
    return rows


def read_review_sheet(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if not reader.fieldnames or "id" not in reader.fieldnames:
            raise ValueError(f"{path}: source review sheet is missing the id column")
        rows = list(reader)
    if not rows:
        raise ValueError(f"{path}: source review sheet is empty")
    return rows


def read_protocol(path: Path, expected_sha256: str, expected_version: str) -> str:
    actual_sha256 = sha256_file(path)
    require_sha256("review_protocol_sha256", expected_sha256, actual_sha256)
    try:
        protocol = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid review protocol JSON: {exc.msg}") from exc
    if not isinstance(protocol, dict):
        raise ValueError(f"{path}: review protocol must be a JSON object")
    version = str(protocol.get("version") or "").strip()
    if version != expected_version:
        raise ValueError(
            f"review protocol version mismatch: expected {expected_version!r}, got {version!r}"
        )
    return actual_sha256


def unique_ids(rows: list[dict[str, Any]], source: str) -> list[str]:
    ids = [str(row.get("id") or "").strip() for row in rows]
    empty_lines = [
        str(row.get("_line_number", index + 2))
        for index, (row, item_id) in enumerate(zip(rows, ids))
        if not item_id
    ]
    if empty_lines:
        raise ValueError(f"{source}: empty IDs at rows {', '.join(empty_lines[:10])}")
    duplicates = sorted(item_id for item_id, count in Counter(ids).items() if count > 1)
    if duplicates:
        raise ValueError(f"{source}: duplicate IDs: {duplicates[:10]}")
    return ids


def parse_label(row: dict[str, Any], key: str, item_id: str) -> bool:
    value = row.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{item_id}: {key} must be pass or fail, got {value!r}")
    normalized = value.strip().lower()
    if normalized not in DECISIVE_LABELS:
        raise ValueError(f"{item_id}: {key} must be pass or fail, got {value!r}")
    return DECISIVE_LABELS[normalized]


def review_id(row: dict[str, Any]) -> str:
    canonical = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "review_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def immutable_write(path: Path, payload: bytes) -> None:
    if path.exists():
        if path.read_bytes() == payload:
            return
        raise FileExistsError(f"refusing to overwrite different existing artifact: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def convert(args: argparse.Namespace) -> dict[str, Any]:
    reviewer_id = args.reviewer_id.strip()
    protocol = args.review_protocol_version.strip()
    if not reviewer_id:
        raise ValueError("reviewer_id must not be empty")
    if not protocol:
        raise ValueError("review_protocol_version must not be empty")
    reviewed_at = require_timestamp(args.reviewed_at)

    protocol_sha256 = read_protocol(
        args.review_protocol,
        args.review_protocol_sha256,
        protocol,
    )

    export_sha256 = sha256_file(args.review_export)
    sheet_sha256 = sha256_file(args.source_review_sheet)
    require_sha256("review_export_sha256", args.review_export_sha256, export_sha256)
    require_sha256(
        "source_review_sheet_sha256",
        args.source_review_sheet_sha256,
        sheet_sha256,
    )

    export_rows = read_jsonl(args.review_export)
    sheet_rows = read_review_sheet(args.source_review_sheet)
    export_ids = unique_ids(export_rows, str(args.review_export))
    sheet_ids = unique_ids(sheet_rows, str(args.source_review_sheet))
    if export_ids != sheet_ids:
        missing = sorted(set(sheet_ids) - set(export_ids))
        extra = sorted(set(export_ids) - set(sheet_ids))
        order_mismatch = not missing and not extra
        raise ValueError(
            "review export does not exactly match source review-sheet order: "
            f"missing={missing[:10]}, extra={extra[:10]}, order_mismatch={order_mismatch}"
        )

    require_tts_label = any(OPTIONAL_TTS_LABEL in row for row in export_rows)
    ledger_rows: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    for export_row, sheet_row, item_id in zip(export_rows, sheet_rows, export_ids):
        export_index = str(export_row.get("review_index") or "").strip()
        sheet_index = str(sheet_row.get("review_index") or "").strip()
        if export_index and sheet_index and export_index != sheet_index:
            raise ValueError(
                f"{item_id}: review_index mismatch: export={export_index!r}, "
                f"sheet={sheet_index!r}"
            )
        if export_row.get("full_playback_confirmed") is not True:
            raise ValueError(
                f"{item_id}: full_playback_confirmed must be the JSON boolean true"
            )

        labels = {key: parse_label(export_row, key, item_id) for key in REQUIRED_LABEL_KEYS}
        if require_tts_label:
            labels[OPTIONAL_TTS_LABEL] = parse_label(
                export_row, OPTIONAL_TTS_LABEL, item_id
            )
        status = "human_pass" if all(labels.values()) else "human_reject"
        status_counts[status] += 1
        provenance = {
            "segment_id": f"{args.segment_prefix}{item_id}",
            "reviewer_id": reviewer_id,
            "reviewed_at": reviewed_at,
            "review_protocol_version": protocol,
            "review_protocol_sha256": protocol_sha256,
            "full_playback_confirmed": True,
            "source_review_export_sha256": export_sha256,
            "source_review_sheet_sha256": sheet_sha256,
        }
        ledger_row: dict[str, Any] = {
            "review_id": review_id(provenance),
            **provenance,
            "review_status": status,
            **labels,
            "source_review_id": item_id,
        }
        if export_index:
            ledger_row["source_review_index"] = export_index
        notes = export_row.get("notes")
        if notes is not None and str(notes).strip():
            ledger_row["notes"] = str(notes)
        ledger_rows.append(ledger_row)

    ledger_payload = "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in ledger_rows
    ).encode("utf-8")
    ledger_sha256 = hashlib.sha256(ledger_payload).hexdigest()
    summary = {
        "status": "complete",
        "converter_version": CONVERTER_VERSION,
        "review_export": str(args.review_export.resolve()),
        "review_export_sha256": export_sha256,
        "source_review_sheet": str(args.source_review_sheet.resolve()),
        "source_review_sheet_sha256": sheet_sha256,
        "reviewer_id": reviewer_id,
        "reviewed_at": reviewed_at,
        "review_protocol_version": protocol,
        "review_protocol": str(args.review_protocol.resolve()),
        "review_protocol_sha256": protocol_sha256,
        "segment_prefix": args.segment_prefix,
        "source_rows": len(sheet_rows),
        "ledger_rows": len(ledger_rows),
        "full_playback_confirmed_rows": len(ledger_rows),
        "status_counts": dict(sorted(status_counts.items())),
        "tts_suitability_label_required": require_tts_label,
        "output_ledger": str(args.output.resolve()),
        "output_ledger_sha256": ledger_sha256,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Conversion preserves explicit human decisions and provenance only. "
            "No row counts until all publisher, rights, quality, dedupe, object, "
            "speaker, and independent listening-ledger audits pass."
        ),
    }
    summary_payload = (
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    immutable_write(args.output, ledger_payload)
    immutable_write(args.summary, summary_payload)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-export", type=Path, required=True)
    parser.add_argument("--review-export-sha256", required=True)
    parser.add_argument("--source-review-sheet", type=Path, required=True)
    parser.add_argument("--source-review-sheet-sha256", required=True)
    parser.add_argument("--reviewer-id", required=True)
    parser.add_argument("--reviewed-at", required=True)
    parser.add_argument("--review-protocol-version", required=True)
    parser.add_argument("--review-protocol", type=Path, required=True)
    parser.add_argument("--review-protocol-sha256", required=True)
    parser.add_argument("--segment-prefix", default="")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()
    summary = convert(args)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
