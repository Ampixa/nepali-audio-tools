#!/usr/bin/env python3
"""Write a resumable, validated basic signal-quality ledger for packaged audio."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import socket
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable

import numpy as np
import soundfile as sf


LEDGER_VERSION = "audio_manifest_quality_v1"
ERROR_STATUSES = {
    "unsafe_audio_path",
    "missing_audio",
    "decode_error",
    "sha256_mismatch",
    "size_mismatch",
}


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


def numeric(row: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = row.get(key)
        if value in (None, ""):
            continue
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            continue
        return parsed if math.isfinite(parsed) else None
    return None


def manifest_sha256(row: dict[str, Any]) -> str | None:
    value = str(row.get("sha256") or row.get("audio_sha256") or "").strip().lower()
    if not value:
        return None
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ValueError(f"manifest row {row.get('id')}: invalid audio SHA-256")
    return value


def manifest_audio_bytes(row: dict[str, Any]) -> int | None:
    value = row.get("audio_bytes") or row.get("size_bytes")
    if value in (None, ""):
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"manifest row {row.get('id')}: invalid audio byte count")
    return value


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


def read_manifest(path: Path) -> list[tuple[int, str, dict[str, Any]]]:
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
            manifest_sha256(row)
            manifest_audio_bytes(row)
            ids.add(row_id)
            rows.append((line_number, row_id, row))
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
            if row.get("quality_ledger_version") != LEDGER_VERSION:
                raise ValueError(f"{path}:{line_number}: incompatible ledger version")
            records[row_id] = row
    return records


def dbfs(value: float) -> float:
    return -120.0 if value <= 1e-12 else 20.0 * math.log10(value)


def signal_metrics(path: Path) -> dict[str, Any]:
    total_samples = 0
    sum_squares = 0.0
    peak = 0.0
    clipping_samples = 0
    near_silence_samples = 0
    with sf.SoundFile(path) as audio:
        sample_rate = int(audio.samplerate)
        channels = int(audio.channels)
        frames = int(audio.frames)
        subtype = str(audio.subtype)
        for block in audio.blocks(blocksize=65536, dtype="float32", always_2d=True):
            values = np.asarray(block, dtype=np.float64)
            absolute = np.abs(values)
            total_samples += int(values.size)
            sum_squares += float(np.square(values).sum())
            peak = max(peak, float(absolute.max(initial=0.0)))
            clipping_samples += int(np.count_nonzero(absolute >= 0.999))
            near_silence_samples += int(np.count_nonzero(absolute <= (3.0 / 32768.0)))
    rms = math.sqrt(sum_squares / total_samples) if total_samples else 0.0
    return {
        "header_duration_sec": frames / sample_rate if sample_rate else 0.0,
        "sample_rate": sample_rate,
        "channels": channels,
        "subtype": subtype,
        "rms_dbfs": dbfs(rms),
        "peak_dbfs": dbfs(peak),
        "clipping_ratio": clipping_samples / total_samples if total_samples else 0.0,
        "near_silence_ratio": near_silence_samples / total_samples if total_samples else 1.0,
        "total_samples": total_samples,
    }


def risk_flags(
    metrics: dict[str, Any],
    manifest_duration: float | None,
    expected_sample_rate: int,
    expected_channels: int,
) -> list[str]:
    flags = []
    if expected_sample_rate and metrics["sample_rate"] != expected_sample_rate:
        flags.append("sample_rate")
    if expected_channels and metrics["channels"] != expected_channels:
        flags.append("channels")
    if manifest_duration is not None and abs(metrics["header_duration_sec"] - manifest_duration) > 0.12:
        flags.append("duration_delta")
    if metrics["header_duration_sec"] < 0.5:
        flags.append("too_short")
    if metrics["header_duration_sec"] > 30.0:
        flags.append("too_long")
    if metrics["rms_dbfs"] < -45.0:
        flags.append("very_quiet")
    if metrics["rms_dbfs"] > -8.0:
        flags.append("very_loud")
    if metrics["peak_dbfs"] > -0.1 or metrics["clipping_ratio"] > 0.001:
        flags.append("clipping_risk")
    if metrics["near_silence_ratio"] > 0.60:
        flags.append("high_near_silence")
    return flags


def audit_row(
    row: dict[str, Any],
    line_number: int,
    audio_root: Path,
    expected_sample_rate: int,
    expected_channels: int,
    compute_file_sha256: bool,
) -> dict[str, Any]:
    row_id = str(row.get("id") or "").strip()
    if not row_id:
        raise ValueError(f"manifest line {line_number}: missing id")
    audio_value, resolved = resolve_audio(row, audio_root)
    expected_sha256 = manifest_sha256(row)
    expected_bytes = manifest_audio_bytes(row)
    duration = numeric(row, "duration_sec", "duration", "audio_duration")
    result: dict[str, Any] = {
        "id": row_id,
        "manifest_line": line_number,
        "audio_path": audio_value,
        "resolved_audio_path": str(resolved) if resolved else None,
        "manifest_duration_sec": duration,
        "manifest_audio_sha256": expected_sha256,
        "manifest_audio_bytes": expected_bytes,
        "expected_sample_rate": expected_sample_rate,
        "expected_channels": expected_channels,
        "compute_file_sha256": compute_file_sha256,
        "status": "ok",
        "risk_flags": [],
        "quality_ledger_version": LEDGER_VERSION,
        "audited_at": now(),
    }
    if resolved is None:
        if audio_value:
            result.update(status="unsafe_audio_path", error="audio path is not a safe relative path")
        else:
            result.update(status="missing_audio", error="audio path is missing")
        return result
    if not resolved.is_file():
        result.update(status="missing_audio", error="resolved audio object is missing")
        return result
    try:
        actual_bytes = resolved.stat().st_size
        result["audio_file_bytes"] = actual_bytes
        if expected_bytes is not None and actual_bytes != expected_bytes:
            result.update(status="size_mismatch", error="audio byte count differs from manifest")
            return result
        metrics = signal_metrics(resolved)
        result.update(metrics)
        result["risk_flags"] = risk_flags(
            metrics, duration, expected_sample_rate, expected_channels
        )
        if compute_file_sha256:
            actual_sha256 = sha256_file(resolved)
            result["audio_file_sha256"] = actual_sha256
            if expected_sha256 is not None and actual_sha256 != expected_sha256:
                result.update(status="sha256_mismatch", error="audio SHA-256 differs from manifest")
    except Exception as exc:  # noqa: BLE001 - every failed row is persisted
        result.update(status="decode_error", error=f"{type(exc).__name__}: {exc}"[:500])
    return result


def valid_finite_number(value: Any, minimum: float, maximum: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and minimum <= float(value) <= maximum
    )


def validate_existing_ledger(
    records: dict[str, dict[str, Any]],
    manifest_rows: list[tuple[int, str, dict[str, Any]]],
    audio_root: Path,
    expected_sample_rate: int,
    expected_channels: int,
    compute_file_sha256: bool,
) -> None:
    expected = {row_id: (line_number, row) for line_number, row_id, row in manifest_rows}
    if set(records) - set(expected):
        raise ValueError("existing quality ledger contains rows outside the manifest")

    for row_id, record in records.items():
        line_number, manifest_row = expected[row_id]
        audio_value, resolved = resolve_audio(manifest_row, audio_root)
        expected_resolved = str(resolved) if resolved else None
        duration = numeric(manifest_row, "duration_sec", "duration", "audio_duration")
        expected_sha256 = manifest_sha256(manifest_row)
        expected_bytes = manifest_audio_bytes(manifest_row)
        prefix = f"existing quality row {row_id}"
        exact_fields = {
            "manifest_line": line_number,
            "audio_path": audio_value,
            "resolved_audio_path": expected_resolved,
            "manifest_duration_sec": duration,
            "manifest_audio_sha256": expected_sha256,
            "manifest_audio_bytes": expected_bytes,
            "expected_sample_rate": expected_sample_rate,
            "expected_channels": expected_channels,
            "compute_file_sha256": compute_file_sha256,
        }
        for field, expected_value in exact_fields.items():
            if record.get(field) != expected_value:
                raise ValueError(f"{prefix} has wrong {field}")
        if not str(record.get("audited_at") or "").strip():
            raise ValueError(f"{prefix} has no timestamp")

        status = record.get("status")
        if status != "ok":
            if status not in ERROR_STATUSES:
                raise ValueError(f"{prefix} has invalid status")
            if not str(record.get("error") or "").strip():
                raise ValueError(f"{prefix} has no error detail")
            continue

        if resolved is None or not resolved.is_file():
            raise ValueError(f"{prefix} no longer resolves to an audio file")

        dimensions = (record.get("sample_rate"), record.get("channels"), record.get("total_samples"))
        if any(
            not isinstance(value, int) or isinstance(value, bool) or value <= 0
            for value in dimensions
        ):
            raise ValueError(f"{prefix} has invalid audio dimensions")
        if not str(record.get("subtype") or "").strip():
            raise ValueError(f"{prefix} has no audio subtype")
        if not valid_finite_number(record.get("header_duration_sec"), 0.0, 86400.0):
            raise ValueError(f"{prefix} has invalid duration")
        expected_total_samples = round(
            float(record["header_duration_sec"])
            * int(record["sample_rate"])
            * int(record["channels"])
        )
        if int(record["total_samples"]) != expected_total_samples:
            raise ValueError(f"{prefix} has inconsistent sample count")
        for field in ("rms_dbfs", "peak_dbfs"):
            if not valid_finite_number(record.get(field), -120.0, 6.0):
                raise ValueError(f"{prefix} has invalid {field}")
        for field in ("clipping_ratio", "near_silence_ratio"):
            if not valid_finite_number(record.get(field), 0.0, 1.0):
                raise ValueError(f"{prefix} has invalid {field}")
        expected_flags = risk_flags(record, duration, expected_sample_rate, expected_channels)
        if record.get("risk_flags") != expected_flags:
            raise ValueError(f"{prefix} has inconsistent risk flags")
        actual_bytes = record.get("audio_file_bytes")
        if not isinstance(actual_bytes, int) or isinstance(actual_bytes, bool) or actual_bytes <= 0:
            raise ValueError(f"{prefix} has invalid audio_file_bytes")
        if expected_bytes is not None and actual_bytes != expected_bytes:
            raise ValueError(f"{prefix} has inconsistent audio byte count")
        if resolved.stat().st_size != actual_bytes:
            raise ValueError(f"{prefix} source audio byte count changed")
        actual_sha256 = str(record.get("audio_file_sha256") or "")
        if compute_file_sha256:
            if len(actual_sha256) != 64 or any(
                character not in "0123456789abcdef" for character in actual_sha256
            ):
                raise ValueError(f"{prefix} has invalid audio SHA-256")
            if expected_sha256 is not None and actual_sha256 != expected_sha256:
                raise ValueError(f"{prefix} has inconsistent audio SHA-256")
            if sha256_file(resolved) != actual_sha256:
                raise ValueError(f"{prefix} source audio SHA-256 changed")


def summarize_records(
    ledger: Path,
    manifest: Path,
    selected_rows: list[tuple[int, str, dict[str, Any]]],
    all_rows: list[tuple[int, str, dict[str, Any]]],
    records: dict[str, dict[str, Any]],
    manifest_limit: int,
) -> dict[str, Any]:
    selected_ids = [row_id for _, row_id, _ in selected_rows]
    selected_set = set(selected_ids)
    all_ids = {row_id for _, row_id, _ in all_rows}
    selected_records = [records[row_id] for row_id in selected_ids if row_id in records]
    status_counts = Counter(str(row.get("status") or "unknown") for row in selected_records)
    risk_counts: Counter[str] = Counter()
    hours = 0.0
    risk_rows = 0
    for row in selected_records:
        hours += float(row.get("header_duration_sec") or 0.0) / 3600.0
        flags = row.get("risk_flags") or []
        if flags:
            risk_rows += 1
        risk_counts.update(str(flag) for flag in flags)
    missing_ids = selected_set - set(records)
    unexpected_ids = set(records) - all_ids
    has_audio_errors = any(status != "ok" for status in status_counts)
    if unexpected_ids:
        status = "invalid"
    elif missing_ids:
        status = "partial"
    elif has_audio_errors:
        status = "completed_with_errors"
    else:
        status = "complete"
    return {
        "status": status,
        "ledger_version": LEDGER_VERSION,
        "generated_at": now(),
        "manifest": str(manifest.resolve()),
        "manifest_sha256": sha256_file(manifest),
        "manifest_limit": manifest_limit,
        "manifest_rows": len(selected_ids),
        "full_manifest_rows": len(all_rows),
        "unique_manifest_ids": len(selected_set),
        "ledger": str(ledger.resolve()),
        "ledger_bytes": ledger.stat().st_size,
        "ledger_sha256": sha256_file(ledger),
        "rows": len(selected_records),
        "unique_ledger_ids": len(records),
        "missing_manifest_ids": len(missing_ids),
        "unexpected_ledger_ids": len(unexpected_ids),
        "duplicate_manifest_ids": 0,
        "duplicate_ledger_ids": 0,
        "coverage_complete": not missing_ids and not unexpected_ids,
        "hours": round(hours, 6),
        "status_counts": dict(sorted(status_counts.items())),
        "risk_rows": risk_rows,
        "risk_counts": dict(sorted(risk_counts.items())),
        "music_noise_status": "not_computed_by_basic_signal_audit",
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": "Basic signal evidence does not imply final TTS acceptance.",
    }


def summarize(ledger: Path, manifest: Path) -> dict[str, Any]:
    """Summarize existing artifacts without treating them as validated resume state."""
    all_rows = read_manifest(manifest)
    records: dict[str, dict[str, Any]] = {}
    with ledger.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            row_id = str(row.get("id") or "").strip()
            if not row_id or row_id in records:
                raise ValueError(f"{ledger}:{line_number}: missing or duplicate id")
            records[row_id] = row
    return summarize_records(ledger, manifest, all_rows, all_rows, records, 0)


def write_progress_summary(
    args: argparse.Namespace,
    selected_rows: list[tuple[int, str, dict[str, Any]]],
    all_rows: list[tuple[int, str, dict[str, Any]]],
    records: dict[str, dict[str, Any]],
    audited_this_run: int,
    run_state: str,
) -> dict[str, Any]:
    summary = summarize_records(
        args.ledger,
        args.manifest,
        selected_rows,
        all_rows,
        records,
        args.manifest_limit,
    )
    summary.update(
        rows_audited_this_run=audited_this_run,
        run_state=run_state,
        expected_sample_rate=args.expected_sample_rate,
        expected_channels=args.expected_channels,
        compute_file_sha256=args.compute_file_sha256,
        fail_on_row_error=args.fail_on_row_error,
    )
    write_json_atomic(args.summary, summary)
    return summary


AuditFactory = Callable[[dict[str, Any], int, Path, int, int, bool], dict[str, Any]]


def run(args: argparse.Namespace, audit_factory: AuditFactory = audit_row) -> dict[str, Any]:
    if args.manifest_limit < 0 or args.checkpoint_every <= 0:
        raise ValueError("manifest_limit must be non-negative and checkpoint_every positive")
    all_rows = read_manifest(args.manifest)
    if not all_rows:
        raise ValueError("manifest has no rows")
    selected_rows = all_rows[: args.manifest_limit] if args.manifest_limit else all_rows
    records = load_ledger(args.ledger)
    validate_existing_ledger(
        records,
        all_rows,
        args.audio_root,
        args.expected_sample_rate,
        args.expected_channels,
        args.compute_file_sha256,
    )

    audited_this_run = 0
    for line_number, row_id, row in selected_rows:
        existing = records.get(row_id)
        if existing is not None and existing.get("status") == "ok":
            continue
        result = audit_factory(
            row,
            line_number,
            args.audio_root,
            args.expected_sample_rate,
            args.expected_channels,
            args.compute_file_sha256,
        )
        if result.get("id") != row_id:
            raise ValueError(f"audit result ID mismatch for {row_id}")
        records[row_id] = result
        audited_this_run += 1
        checkpoint_due = audited_this_run % args.checkpoint_every == 0
        row_failed = result.get("status") != "ok" and args.fail_on_row_error
        if checkpoint_due or row_failed:
            write_ledger_atomic(args.ledger, all_rows, records)
            write_progress_summary(
                args,
                selected_rows,
                all_rows,
                records,
                audited_this_run,
                "failed_row" if row_failed else "running_checkpoint",
            )
        if row_failed:
            raise RuntimeError(f"quality audit failed for {row_id}: {result.get('status')}")

    write_ledger_atomic(args.ledger, all_rows, records)
    return write_progress_summary(
        args,
        selected_rows,
        all_rows,
        records,
        audited_this_run,
        "finished",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--audio-root", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--job", type=Path)
    parser.add_argument("--expected-sample-rate", type=int, default=0)
    parser.add_argument("--expected-channels", type=int, default=0)
    parser.add_argument("--compute-file-sha256", action="store_true")
    parser.add_argument("--manifest-limit", "--limit", dest="manifest_limit", type=int, default=0)
    parser.add_argument("--checkpoint-every", type=int, default=1000)
    parser.add_argument("--fail-on-row-error", action="store_true")
    args = parser.parse_args()

    started_at = now()
    job = {
        "job_id": args.job.stem if args.job else None,
        "kind": "basic_audio_manifest_quality",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "ledger_version": LEDGER_VERSION,
        "manifest": str(args.manifest.resolve()),
        "audio_root": str(args.audio_root.resolve()),
        "ledger": str(args.ledger.resolve()),
        "summary": str(args.summary.resolve()),
        "expected_sample_rate": args.expected_sample_rate,
        "expected_channels": args.expected_channels,
        "manifest_limit": args.manifest_limit,
        "checkpoint_every": args.checkpoint_every,
        "compute_file_sha256": args.compute_file_sha256,
        "fail_on_row_error": args.fail_on_row_error,
        "started_at": started_at,
        "updated_at": started_at,
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    if args.job:
        write_json_atomic(args.job, job)
    try:
        summary = run(args)
    except BaseException as exc:
        if args.job:
            finished_at = now()
            job.update(
                status="failed",
                updated_at=finished_at,
                finished_at=finished_at,
                error=f"{type(exc).__name__}: {exc}"[:1000],
            )
            write_json_atomic(args.job, job)
        raise
    if args.job:
        finished_at = now()
        job.update(
            status="complete" if summary["status"] == "complete" else "failed",
            quality_status=summary["status"],
            run_state=summary["run_state"],
            updated_at=finished_at,
            finished_at=finished_at,
            rows=summary["rows"],
            hours=summary["hours"],
            manifest_sha256=summary["manifest_sha256"],
            ledger_bytes=summary["ledger_bytes"],
            ledger_sha256=summary["ledger_sha256"],
            summary_sha256=sha256_file(args.summary),
            risk_rows=summary["risk_rows"],
            music_noise_status=summary["music_noise_status"],
        )
        write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
