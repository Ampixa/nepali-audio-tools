#!/usr/bin/env python3
"""Build a resumable row-level exact PCM fingerprint ledger for WAV manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import wave
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


LEDGER_VERSION = "wav_pcm_fingerprint_ledger_v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def write_ledger_atomic(
    path: Path,
    manifest_rows: list[tuple[int, str, dict[str, Any]]],
    records: dict[str, dict[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        for _, row_id, _ in manifest_rows:
            record = records.get(row_id)
            if record is not None:
                output.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(path)


def is_safe_relative_path(value: Any) -> bool:
    text = str(value or "").strip()
    if not text or "://" in text or "\\" in text:
        return False
    path = PurePosixPath(text)
    return not path.is_absolute() and all(part not in {"", ".", ".."} for part in path.parts)


def resolve_audio(row: dict[str, Any], audio_root: Path) -> tuple[str, Path | None]:
    value = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
    text = str(value or "").strip()
    if not is_safe_relative_path(text):
        return text, None
    return text, audio_root / PurePosixPath(text)


def read_manifest(
    path: Path, manifest_limit: int = 0
) -> list[tuple[int, str, dict[str, Any]]]:
    rows: list[tuple[int, str, dict[str, Any]]] = []
    ids: set[str] = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                raise ValueError(f"{path}:{line_number}: missing id")
            if row_id in ids:
                raise ValueError(f"{path}:{line_number}: duplicate id {row_id}")
            ids.add(row_id)
            rows.append((line_number, row_id, row))
            if manifest_limit and len(rows) >= manifest_limit:
                break
    return rows


def load_ledger(path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return records
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                raise ValueError(f"{path}:{line_number}: missing id")
            if row_id in records:
                raise ValueError(f"{path}:{line_number}: duplicate id {row_id}")
            if row.get("ledger_version") != LEDGER_VERSION:
                raise ValueError(f"{path}:{line_number}: incompatible ledger version")
            records[row_id] = row
    return records


def validate_existing_ledger(
    records: dict[str, dict[str, Any]],
    manifest_rows: list[tuple[int, str, dict[str, Any]]],
    audio_root: Path,
    manifest_limit: int,
) -> None:
    expected = {row_id: (line_number, row) for line_number, row_id, row in manifest_rows}
    unexpected_ids = set(records) - set(expected)
    if unexpected_ids:
        raise ValueError("existing ledger contains rows outside the selected manifest")

    for row_id, record in records.items():
        line_number, manifest_row = expected[row_id]
        audio_value, resolved = resolve_audio(manifest_row, audio_root)
        expected_resolved = str(resolved) if resolved else None
        if record.get("manifest_line") != line_number:
            raise ValueError(f"existing fingerprint row {row_id} has wrong manifest_line")
        if record.get("audio_path") != audio_value:
            raise ValueError(f"existing fingerprint row {row_id} has wrong audio_path")
        if record.get("resolved_audio_path") != expected_resolved:
            raise ValueError(f"existing fingerprint row {row_id} has wrong resolved_audio_path")
        if record.get("manifest_limit") != manifest_limit:
            raise ValueError(f"existing fingerprint row {row_id} has wrong manifest_limit")
        if not str(record.get("fingerprinted_at") or "").strip():
            raise ValueError(f"existing fingerprint row {row_id} has no timestamp")

        status = record.get("status")
        if status != "ok":
            if status not in {"unsafe_audio_path", "missing_audio", "decode_error"}:
                raise ValueError(f"existing fingerprint row {row_id} has invalid status")
            if not str(record.get("error") or "").strip():
                raise ValueError(f"existing fingerprint row {row_id} has no error detail")
            continue

        pcm_sha256 = str(record.get("pcm_sha256") or "")
        if len(pcm_sha256) != 64 or any(
            character not in "0123456789abcdef" for character in pcm_sha256
        ):
            raise ValueError(f"existing fingerprint row {row_id} has invalid PCM SHA-256")
        if record.get("audio_fingerprint") != f"pcm-sha256:{pcm_sha256}":
            raise ValueError(f"existing fingerprint row {row_id} has inconsistent fingerprint")
        dimensions = {
            field: record.get(field)
            for field in (
                "sample_rate",
                "channels",
                "sample_width_bytes",
                "frames",
                "pcm_bytes",
            )
        }
        if any(
            not isinstance(value, int) or isinstance(value, bool) or value <= 0
            for value in dimensions.values()
        ):
            raise ValueError(f"existing fingerprint row {row_id} has invalid PCM dimensions")
        expected_bytes = (
            dimensions["frames"]
            * dimensions["channels"]
            * dimensions["sample_width_bytes"]
        )
        if dimensions["pcm_bytes"] != expected_bytes:
            raise ValueError(f"existing fingerprint row {row_id} has inconsistent PCM bytes")
        duration = record.get("header_duration_sec")
        if (
            not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or not math.isfinite(float(duration))
            or not math.isclose(
                float(duration),
                dimensions["frames"] / dimensions["sample_rate"],
                rel_tol=1e-12,
                abs_tol=1e-12,
            )
        ):
            raise ValueError(f"existing fingerprint row {row_id} has invalid duration")
        if record.get("compression_type") != "NONE":
            raise ValueError(f"existing fingerprint row {row_id} is not PCM WAV")


def fingerprint_wav(path: Path) -> dict[str, Any]:
    digest = hashlib.sha256()
    bytes_read = 0
    frames_read = 0
    with wave.open(str(path), "rb") as audio:
        channels = int(audio.getnchannels())
        sample_rate = int(audio.getframerate())
        sample_width = int(audio.getsampwidth())
        frames = int(audio.getnframes())
        compression_type = str(audio.getcomptype())
        if compression_type != "NONE":
            raise ValueError(f"compressed WAV is unsupported: {compression_type}")
        remaining = frames
        while remaining:
            requested = min(65536, remaining)
            data = audio.readframes(requested)
            if not data:
                break
            digest.update(data)
            bytes_read += len(data)
            decoded_frames = len(data) // max(1, channels * sample_width)
            frames_read += decoded_frames
            remaining -= decoded_frames
    expected_bytes = frames * channels * sample_width
    if frames_read != frames or bytes_read != expected_bytes:
        raise ValueError(
            f"truncated PCM: frames={frames_read}/{frames}, bytes={bytes_read}/{expected_bytes}"
        )
    pcm_sha256 = digest.hexdigest()
    return {
        "pcm_sha256": pcm_sha256,
        "audio_fingerprint": f"pcm-sha256:{pcm_sha256}",
        "sample_rate": sample_rate,
        "channels": channels,
        "sample_width_bytes": sample_width,
        "frames": frames,
        "pcm_bytes": bytes_read,
        "header_duration_sec": frames / sample_rate if sample_rate else 0.0,
        "compression_type": compression_type,
    }


def fingerprint_row(
    row: dict[str, Any], line_number: int, row_id: str, audio_root: Path
) -> dict[str, Any]:
    audio_value, resolved = resolve_audio(row, audio_root)
    result: dict[str, Any] = {
        "id": row_id,
        "manifest_line": line_number,
        "audio_path": audio_value,
        "resolved_audio_path": str(resolved) if resolved else None,
        "status": "ok",
        "ledger_version": LEDGER_VERSION,
        "fingerprinted_at": now(),
    }
    if resolved is None:
        result.update(status="unsafe_audio_path", error="audio path is not a safe relative path")
        return result
    if not resolved.is_file():
        result.update(status="missing_audio", error="resolved audio object is missing")
        return result
    try:
        result.update(fingerprint_wav(resolved))
    except Exception as exc:  # noqa: BLE001 - every failed row is persisted
        result.update(status="decode_error", error=f"{type(exc).__name__}: {exc}"[:500])
    return result


def summarize(
    manifest_path: Path,
    ledger_path: Path,
    manifest_rows: list[tuple[int, str, dict[str, Any]]],
    records: dict[str, dict[str, Any]],
    manifest_limit: int,
) -> dict[str, Any]:
    expected_ids = [row_id for _, row_id, _ in manifest_rows]
    expected_set = set(expected_ids)
    ledger_set = set(records)
    selected_records = [records[row_id] for row_id in expected_ids if row_id in records]
    status_counts = Counter(str(row.get("status") or "unknown") for row in selected_records)
    by_fingerprint: dict[str, list[str]] = defaultdict(list)
    hours = 0.0
    format_counts: Counter[str] = Counter()
    for row in selected_records:
        if row.get("status") != "ok":
            continue
        fingerprint = str(row.get("audio_fingerprint") or "")
        by_fingerprint[fingerprint].append(str(row.get("id") or ""))
        hours += float(row.get("header_duration_sec") or 0.0) / 3600.0
        format_counts[
            f"{row.get('channels')}ch_{row.get('sample_rate')}hz_{row.get('sample_width_bytes')}bytes"
        ] += 1
    duplicate_groups = [ids for ids in by_fingerprint.values() if len(ids) > 1]
    missing_ids = expected_set - ledger_set
    unexpected_ids = ledger_set - expected_set
    errors = sum(count for status, count in status_counts.items() if status != "ok")
    if unexpected_ids:
        status = "invalid"
    elif missing_ids:
        status = "partial"
    elif errors:
        status = "completed_with_errors"
    elif duplicate_groups:
        status = "duplicates_found"
    else:
        status = "complete"
    return {
        "status": status,
        "ledger_version": LEDGER_VERSION,
        "generated_at": now(),
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": sha256_file(manifest_path),
        "manifest_limit": manifest_limit,
        "manifest_rows": len(expected_ids),
        "unique_manifest_ids": len(expected_set),
        "ledger": str(ledger_path.resolve()),
        "ledger_bytes": ledger_path.stat().st_size,
        "ledger_sha256": sha256_file(ledger_path),
        "rows": len(selected_records),
        "unique_ledger_ids": len(ledger_set),
        "missing_manifest_ids": len(missing_ids),
        "unexpected_ledger_ids": len(unexpected_ids),
        "duplicate_manifest_ids": len(expected_ids) - len(expected_set),
        "duplicate_ledger_ids": len(selected_records) - len(ledger_set),
        "coverage_complete": not missing_ids and not unexpected_ids,
        "status_counts": dict(sorted(status_counts.items())),
        "fingerprinted_rows": status_counts.get("ok", 0),
        "unique_audio_fingerprints": len(by_fingerprint),
        "exact_pcm_duplicate_groups": len(duplicate_groups),
        "exact_pcm_duplicate_rows": sum(len(ids) for ids in duplicate_groups),
        "exact_pcm_duplicate_surplus_rows": sum(len(ids) - 1 for ids in duplicate_groups),
        "duplicate_samples": duplicate_groups[:10],
        "format_counts": dict(sorted(format_counts.items())),
        "fingerprinted_hours": round(hours, 6),
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Row-level PCM fingerprints close exact-audio identity only. They do not imply "
            "quality, transcript, rights, review, or final acceptance."
        ),
    }


def write_progress_summary(
    args: argparse.Namespace,
    manifest_rows: list[tuple[int, str, dict[str, Any]]],
    records: dict[str, dict[str, Any]],
    fingerprinted_this_run: int,
    run_state: str,
) -> dict[str, Any]:
    summary = summarize(
        args.manifest,
        args.ledger,
        manifest_rows,
        records,
        args.manifest_limit,
    )
    summary["rows_fingerprinted_this_run"] = fingerprinted_this_run
    summary["run_state"] = run_state
    write_json_atomic(args.summary, summary)
    return summary


def run(args: argparse.Namespace, fingerprint_factory=fingerprint_row) -> dict[str, Any]:
    if args.manifest_limit < 0 or args.checkpoint_every <= 0:
        raise ValueError("manifest_limit must be non-negative and checkpoint_every positive")
    manifest_rows = read_manifest(args.manifest, args.manifest_limit)
    if not manifest_rows:
        raise ValueError("manifest has no selected rows")
    records = load_ledger(args.ledger)
    validate_existing_ledger(records, manifest_rows, args.audio_root, args.manifest_limit)

    fingerprinted_this_run = 0
    for line_number, row_id, row in manifest_rows:
        existing = records.get(row_id)
        if existing is not None and existing.get("status") == "ok":
            continue
        records[row_id] = fingerprint_factory(row, line_number, row_id, args.audio_root)
        records[row_id]["manifest_limit"] = args.manifest_limit
        fingerprinted_this_run += 1
        if fingerprinted_this_run % args.checkpoint_every == 0:
            write_ledger_atomic(args.ledger, manifest_rows, records)
            write_progress_summary(
                args,
                manifest_rows,
                records,
                fingerprinted_this_run,
                "running_checkpoint",
            )
    write_ledger_atomic(args.ledger, manifest_rows, records)
    return write_progress_summary(
        args,
        manifest_rows,
        records,
        fingerprinted_this_run,
        "finished",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--audio-root", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--manifest-limit", type=int, default=0)
    parser.add_argument("--checkpoint-every", type=int, default=1000)
    args = parser.parse_args()
    summary = run(args)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
