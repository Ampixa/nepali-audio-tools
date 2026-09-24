#!/usr/bin/env python3
"""Join manifest, signal, and pinned-AST evidence into publication quality fields."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


BRIDGE_VERSION = "audio_quality_contract_bridge_v2"
BASIC_LEDGER_VERSION = "audio_manifest_quality_v1"
AST_SCORER_VERSION = "audio_manifest_ast_v1"
AST_MODEL_ID = "MIT/ast-finetuned-audioset-10-10-0.4593"
AST_MODEL_REVISION = "f826b80d28226b62986cc218e5cec390b1096902"
AST_SCORE_ACTIVATION = "sigmoid_multilabel"
AST_WINDOW_SEC = 10.0
AST_HOP_SEC = 5.0
AST_MUSIC_THRESHOLD = 0.5
AST_NOISE_THRESHOLD = 0.5
FINAL_QUALITY_POLICY_VERSION = "tts_final_quality_v1"
FINAL_QUALITY_POLICY = {
    "required_cleanliness": "clean",
    "minimum_snr_proxy_db": 10.0,
    "maximum_music_score_exclusive": 0.5,
    "maximum_noise_score_exclusive": 0.5,
    "maximum_clipping_fraction_inclusive": 0.001,
    "maximum_silence_fraction_inclusive": 0.60,
}
MANIFEST_DURATION_FIELDS = (
    "duration_sec",
    "duration",
    "audio_duration",
    "header_duration_sec",
    "header_duration",
)
MANIFEST_SNR_FIELDS = (
    "quality_snr_proxy_db",
    "snr_proxy_db",
    "snr_db",
    "snr",
)
AUDIO_PATH_FIELDS = ("audio_path", "audio_filepath", "path")
MANIFEST_AUDIO_SHA256_FIELDS = ("sha256", "audio_sha256")
MANIFEST_AUDIO_BYTES_FIELDS = ("audio_bytes", "size_bytes")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl_records(path: Path, label: str) -> list[tuple[int, dict[str, Any]]]:
    records: list[tuple[int, dict[str, Any]]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{label} line {line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{label} line {line_number}: expected a JSON object")
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                raise ValueError(f"{label} line {line_number}: missing id")
            if row_id in seen:
                raise ValueError(f"{label} line {line_number}: duplicate id: {row_id}")
            seen.add(row_id)
            records.append((line_number, row))
    if not records:
        raise ValueError(f"{label} is empty: {path}")
    return records


def read_jsonl(path: Path, label: str) -> list[dict[str, Any]]:
    return [row for _, row in read_jsonl_records(path, label)]


def optional_value(row: dict[str, Any], fields: tuple[str, ...]) -> tuple[str, Any] | None:
    for field in fields:
        if field in row and row[field] not in (None, ""):
            return field, row[field]
    return None


def required_text(row: dict[str, Any], field: str, row_name: str) -> str:
    value = str(row.get(field) or "").strip()
    if not value:
        raise ValueError(f"{row_name}: missing {field}")
    return value


def required_alias_text(
    row: dict[str, Any], fields: tuple[str, ...], row_name: str
) -> tuple[str, str]:
    selected = optional_value(row, fields)
    if selected is None:
        raise ValueError(f"{row_name}: missing one of {list(fields)}")
    field, raw = selected
    value = str(raw).strip()
    if not value:
        raise ValueError(f"{row_name}: empty {field}")
    return field, value


def consistent_alias_text(
    row: dict[str, Any], fields: tuple[str, ...], row_name: str
) -> tuple[str, str]:
    values = [
        (field, str(row[field]).strip())
        for field in fields
        if field in row and row[field] not in (None, "")
    ]
    if not values:
        raise ValueError(f"{row_name}: missing one of {list(fields)}")
    if any(not value for _, value in values):
        raise ValueError(f"{row_name}: an aliased text field is empty")
    if len({value for _, value in values}) != 1:
        raise ValueError(f"{row_name}: conflicting aliases for {list(fields)}")
    return values[0]


def sha256_text(value: Any, field: str, row_name: str) -> str:
    text = str(value or "").strip()
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        raise ValueError(f"{row_name}: {field} must be a lowercase SHA-256")
    return text


def finite_number(row: dict[str, Any], field: str, row_name: str) -> float:
    value = row.get(field)
    if isinstance(value, bool):
        raise ValueError(f"{row_name}: {field} must be a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{row_name}: {field} must be a finite number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{row_name}: {field} must be a finite number")
    return number


def finite_alias_number(
    row: dict[str, Any], fields: tuple[str, ...], row_name: str
) -> tuple[str, float]:
    selected = optional_value(row, fields)
    if selected is None:
        raise ValueError(f"{row_name}: missing one of {list(fields)}")
    field, _ = selected
    return field, finite_number(row, field, row_name)


def positive_integer(row: dict[str, Any], field: str, row_name: str) -> int:
    number = finite_number(row, field, row_name)
    if number <= 0 or not number.is_integer():
        raise ValueError(f"{row_name}: {field} must be a positive integer")
    return int(number)


def consistent_alias_positive_integer(
    row: dict[str, Any], fields: tuple[str, ...], row_name: str
) -> tuple[str, int]:
    selected = [field for field in fields if field in row and row[field] not in (None, "")]
    if not selected:
        raise ValueError(f"{row_name}: missing one of {list(fields)}")
    values = [(field, positive_integer(row, field, row_name)) for field in selected]
    if len({value for _, value in values}) != 1:
        raise ValueError(f"{row_name}: conflicting aliases for {list(fields)}")
    return values[0]


def ratio(row: dict[str, Any], field: str, row_name: str) -> float:
    number = finite_number(row, field, row_name)
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"{row_name}: {field} must be in [0, 1]")
    return number


def require_close(
    left: float,
    right: float,
    tolerance: float,
    row_name: str,
    description: str,
) -> None:
    if abs(left - right) > tolerance:
        raise ValueError(
            f"{row_name}: {description} differ by {abs(left - right):.6f}s "
            f"(tolerance {tolerance:.6f}s)"
        )


def validate_coverage(
    manifest_rows: list[dict[str, Any]],
    selected_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
    label: str,
    full_coverage: bool,
) -> dict[str, dict[str, Any]]:
    manifest_ids = {str(row["id"]).strip() for row in manifest_rows}
    selected_ids = {str(row["id"]).strip() for row in selected_rows}
    by_id = {str(row["id"]).strip(): row for row in ledger_rows}
    ledger_ids = set(by_id)
    unexpected = sorted(ledger_ids - manifest_ids)
    missing = sorted(selected_ids - ledger_ids)
    if unexpected:
        raise ValueError(f"{label} has IDs absent from the manifest: {unexpected[:10]}")
    if missing:
        raise ValueError(f"{label} is missing selected manifest IDs: {missing[:10]}")
    if full_coverage:
        missing_full = sorted(manifest_ids - ledger_ids)
        if missing_full:
            raise ValueError(f"{label} is missing manifest IDs: {missing_full[:10]}")
    return by_id


def validate_manifest_row(
    row: dict[str, Any], row_id: str, manifest_line: int
) -> dict[str, Any]:
    row_name = f"manifest row {row_id}"
    path_field, audio_path = consistent_alias_text(row, AUDIO_PATH_FIELDS, row_name)
    parsed_audio_path = PurePosixPath(audio_path)
    if (
        parsed_audio_path.is_absolute()
        or str(parsed_audio_path) == "."
        or ".." in parsed_audio_path.parts
    ):
        raise ValueError(f"{row_name}: audio path must be a safe relative path")
    duration_field, duration = finite_alias_number(row, MANIFEST_DURATION_FIELDS, row_name)
    if duration <= 0:
        raise ValueError(f"{row_name}: {duration_field} must be positive")
    snr_field, snr = finite_alias_number(row, MANIFEST_SNR_FIELDS, row_name)
    sample_rate = positive_integer(row, "sample_rate", row_name)
    channels = positive_integer(row, "channels", row_name)
    sha_field, raw_sha256 = consistent_alias_text(
        row, MANIFEST_AUDIO_SHA256_FIELDS, row_name
    )
    audio_sha256 = sha256_text(raw_sha256, sha_field, row_name)
    bytes_field, audio_bytes = consistent_alias_positive_integer(
        row, MANIFEST_AUDIO_BYTES_FIELDS, row_name
    )
    return {
        "manifest_line": manifest_line,
        "audio_path_field": path_field,
        "audio_path": audio_path,
        "duration_field": duration_field,
        "duration": duration,
        "snr_field": snr_field,
        "snr": snr,
        "sample_rate": sample_rate,
        "channels": channels,
        "audio_sha256_field": sha_field,
        "audio_sha256": audio_sha256,
        "audio_bytes_field": bytes_field,
        "audio_bytes": audio_bytes,
    }


def validate_basic_row(
    row: dict[str, Any], row_id: str, manifest: dict[str, Any], tolerance: float
) -> dict[str, Any]:
    row_name = f"basic ledger row {row_id}"
    if required_text(row, "status", row_name) != "ok":
        raise ValueError(f"{row_name}: status must be ok")
    if required_text(row, "quality_ledger_version", row_name) != BASIC_LEDGER_VERSION:
        raise ValueError(f"{row_name}: quality_ledger_version is not pinned")
    if positive_integer(row, "manifest_line", row_name) != manifest["manifest_line"]:
        raise ValueError(f"{row_name}: manifest_line does not match the manifest")
    _, audio_path = required_alias_text(row, AUDIO_PATH_FIELDS, row_name)
    if audio_path != manifest["audio_path"]:
        raise ValueError(f"{row_name}: audio path does not match the manifest")
    ledger_manifest_duration = finite_number(row, "manifest_duration_sec", row_name)
    header_duration = finite_number(row, "header_duration_sec", row_name)
    if header_duration <= 0:
        raise ValueError(f"{row_name}: header_duration_sec must be positive")
    require_close(
        ledger_manifest_duration,
        manifest["duration"],
        tolerance,
        row_name,
        "manifest durations",
    )
    require_close(
        header_duration,
        manifest["duration"],
        tolerance,
        row_name,
        "header and manifest durations",
    )
    sample_rate = positive_integer(row, "sample_rate", row_name)
    channels = positive_integer(row, "channels", row_name)
    if sample_rate != manifest["sample_rate"] or channels != manifest["channels"]:
        raise ValueError(f"{row_name}: sample rate or channels do not match the manifest")
    if positive_integer(row, "expected_sample_rate", row_name) != manifest["sample_rate"]:
        raise ValueError(f"{row_name}: expected_sample_rate does not match the manifest")
    if positive_integer(row, "expected_channels", row_name) != manifest["channels"]:
        raise ValueError(f"{row_name}: expected_channels does not match the manifest")
    if row.get("compute_file_sha256") is not True:
        raise ValueError(f"{row_name}: compute_file_sha256 must be true")
    resolved_audio_path = required_text(row, "resolved_audio_path", row_name)
    if not Path(resolved_audio_path).is_absolute():
        raise ValueError(f"{row_name}: resolved_audio_path must be absolute")
    if row.get("manifest_audio_sha256") != manifest["audio_sha256"]:
        raise ValueError(f"{row_name}: manifest audio SHA-256 does not match")
    if positive_integer(row, "manifest_audio_bytes", row_name) != manifest["audio_bytes"]:
        raise ValueError(f"{row_name}: manifest audio byte count does not match")
    if sha256_text(row.get("audio_file_sha256"), "audio_file_sha256", row_name) != manifest[
        "audio_sha256"
    ]:
        raise ValueError(f"{row_name}: audio file SHA-256 does not match the manifest")
    if positive_integer(row, "audio_file_bytes", row_name) != manifest["audio_bytes"]:
        raise ValueError(f"{row_name}: audio file byte count does not match the manifest")
    required_text(row, "subtype", row_name)
    required_text(row, "audited_at", row_name)
    rms_dbfs = finite_number(row, "rms_dbfs", row_name)
    peak_dbfs = finite_number(row, "peak_dbfs", row_name)
    total_samples = positive_integer(row, "total_samples", row_name)
    expected_total_samples = round(header_duration * sample_rate * channels)
    if total_samples != expected_total_samples:
        raise ValueError(f"{row_name}: total_samples is inconsistent with duration and format")
    clipping = ratio(row, "clipping_ratio", row_name)
    silence = ratio(row, "near_silence_ratio", row_name)
    flags = row.get("risk_flags")
    if not isinstance(flags, list) or any(
        not isinstance(flag, str) or not flag.strip() for flag in flags
    ):
        raise ValueError(f"{row_name}: risk_flags must be a list of nonempty strings")
    normalized_flags = [flag.strip() for flag in flags]
    if len(normalized_flags) != len(set(normalized_flags)):
        raise ValueError(f"{row_name}: risk_flags contains duplicates")
    expected_flags = []
    if abs(header_duration - manifest["duration"]) > 0.12:
        expected_flags.append("duration_delta")
    if header_duration < 0.5:
        expected_flags.append("too_short")
    if header_duration > 30.0:
        expected_flags.append("too_long")
    if rms_dbfs < -45.0:
        expected_flags.append("very_quiet")
    if rms_dbfs > -8.0:
        expected_flags.append("very_loud")
    if peak_dbfs > -0.1 or clipping > 0.001:
        expected_flags.append("clipping_risk")
    if silence > 0.60:
        expected_flags.append("high_near_silence")
    if normalized_flags != expected_flags:
        raise ValueError(f"{row_name}: risk_flags are inconsistent with the signal metrics")
    return {
        "resolved_audio_path": resolved_audio_path,
        "audio_sha256": manifest["audio_sha256"],
        "audio_bytes": manifest["audio_bytes"],
        "header_duration": header_duration,
        "sample_rate": sample_rate,
        "channels": channels,
        "clipping": clipping,
        "silence": silence,
        "risk_flags": sorted(normalized_flags),
    }


def validate_ast_row(
    row: dict[str, Any], row_id: str, manifest: dict[str, Any], tolerance: float
) -> dict[str, Any]:
    row_name = f"AST ledger row {row_id}"
    if required_text(row, "status", row_name) != "ok":
        raise ValueError(f"{row_name}: status must be ok")
    if positive_integer(row, "manifest_line", row_name) != manifest["manifest_line"]:
        raise ValueError(f"{row_name}: manifest_line does not match the manifest")
    expected_text = {
        "scorer_version": AST_SCORER_VERSION,
        "model_id": AST_MODEL_ID,
        "model_revision": AST_MODEL_REVISION,
        "score_activation": AST_SCORE_ACTIVATION,
    }
    for field, expected in expected_text.items():
        if required_text(row, field, row_name) != expected:
            raise ValueError(f"{row_name}: {field} is not pinned to {expected}")
    expected_numbers = {
        "window_sec": AST_WINDOW_SEC,
        "hop_sec": AST_HOP_SEC,
        "music_threshold": AST_MUSIC_THRESHOLD,
        "noise_threshold": AST_NOISE_THRESHOLD,
    }
    for field, expected in expected_numbers.items():
        if finite_number(row, field, row_name) != expected:
            raise ValueError(f"{row_name}: {field} is not pinned to {expected}")
    _, audio_path = required_alias_text(row, AUDIO_PATH_FIELDS, row_name)
    if audio_path != manifest["audio_path"]:
        raise ValueError(f"{row_name}: audio path does not match the manifest")
    resolved_audio_path = required_text(row, "resolved_audio_path", row_name)
    if not Path(resolved_audio_path).is_absolute():
        raise ValueError(f"{row_name}: resolved_audio_path must be absolute")
    header_duration = finite_number(row, "header_duration_sec", row_name)
    if header_duration <= 0:
        raise ValueError(f"{row_name}: header_duration_sec must be positive")
    require_close(
        header_duration,
        manifest["duration"],
        tolerance,
        row_name,
        "header and manifest durations",
    )
    sample_rate = positive_integer(row, "source_sample_rate", row_name)
    channels = positive_integer(row, "source_channels", row_name)
    if sample_rate != manifest["sample_rate"] or channels != manifest["channels"]:
        raise ValueError(f"{row_name}: sample rate or channels do not match the manifest")
    ast_windows = positive_integer(row, "ast_windows", row_name)
    expected_windows = (
        1
        if header_duration <= AST_WINDOW_SEC
        else math.ceil((header_duration - AST_WINDOW_SEC) / AST_HOP_SEC) + 1
    )
    if ast_windows != expected_windows:
        raise ValueError(f"{row_name}: ast_windows is inconsistent with the duration")
    scores = {
        name: ratio(row, name, row_name)
        for name in ("music_score", "music_score_mean", "speech_score", "speech_score_mean", "noise_score", "noise_score_mean")
    }
    for field, score_field, threshold in (
        ("music_heavy", "music_score", AST_MUSIC_THRESHOLD),
        ("noise_heavy", "noise_score", AST_NOISE_THRESHOLD),
    ):
        if not isinstance(row.get(field), bool):
            raise ValueError(f"{row_name}: {field} must be boolean")
        if row[field] is not (scores[score_field] >= threshold):
            raise ValueError(f"{row_name}: {field} is inconsistent with {score_field}")
    for maximum_field, mean_field in (
        ("music_score", "music_score_mean"),
        ("speech_score", "speech_score_mean"),
        ("noise_score", "noise_score_mean"),
    ):
        if scores[mean_field] > scores[maximum_field]:
            raise ValueError(f"{row_name}: {mean_field} exceeds {maximum_field}")
    return {
        "resolved_audio_path": resolved_audio_path,
        "header_duration": header_duration,
        "sample_rate": sample_rate,
        "channels": channels,
        **scores,
    }


def contract_row(
    manifest_row: dict[str, Any],
    basic_row: dict[str, Any],
    ast_row: dict[str, Any],
    manifest_line: int,
    duration_tolerance_sec: float,
) -> tuple[dict[str, Any], float]:
    row_id = str(manifest_row["id"]).strip()
    manifest = validate_manifest_row(manifest_row, row_id, manifest_line)
    basic = validate_basic_row(basic_row, row_id, manifest, duration_tolerance_sec)
    ast = validate_ast_row(ast_row, row_id, manifest, duration_tolerance_sec)
    require_close(
        basic["header_duration"],
        ast["header_duration"],
        duration_tolerance_sec,
        f"quality evidence row {row_id}",
        "basic and AST header durations",
    )
    if basic["resolved_audio_path"] != ast["resolved_audio_path"]:
        raise ValueError(
            f"quality evidence row {row_id}: basic and AST resolved paths differ"
        )

    blockers = [f"basic_risk:{flag}" for flag in basic["risk_flags"]]
    if manifest["snr"] < FINAL_QUALITY_POLICY["minimum_snr_proxy_db"]:
        blockers.append("snr_below_minimum")
    if ast["music_score"] >= FINAL_QUALITY_POLICY["maximum_music_score_exclusive"]:
        blockers.append("music_at_or_above_maximum")
    if ast["noise_score"] >= FINAL_QUALITY_POLICY["maximum_noise_score_exclusive"]:
        blockers.append("noise_at_or_above_maximum")
    if basic["clipping"] > FINAL_QUALITY_POLICY["maximum_clipping_fraction_inclusive"]:
        blockers.append("clipping_above_maximum")
    if basic["silence"] > FINAL_QUALITY_POLICY["maximum_silence_fraction_inclusive"]:
        blockers.append("silence_above_maximum")
    quality_pass = not blockers
    return (
        {
            "id": row_id,
            "manifest_line": manifest_line,
            "audio_path": manifest["audio_path"],
            "resolved_audio_path": basic["resolved_audio_path"],
            "audio_sha256": basic["audio_sha256"],
            "audio_bytes": basic["audio_bytes"],
            "quality_policy_version": FINAL_QUALITY_POLICY_VERSION,
            "quality_cleanliness": "clean" if quality_pass else "needs_review",
            "quality_snr_proxy_db": manifest["snr"],
            "quality_snr_source_field": manifest["snr_field"],
            "quality_music_score": ast["music_score"],
            "quality_speech_score": ast["speech_score"],
            "noise_score": ast["noise_score"],
            "clipping_fraction": basic["clipping"],
            "silence_fraction": basic["silence"],
            "quality_pass": quality_pass,
            "quality_blockers": blockers,
            "basic_quality_ledger_version": BASIC_LEDGER_VERSION,
            "ast_scorer_version": AST_SCORER_VERSION,
            "ast_model_id": AST_MODEL_ID,
            "ast_model_revision": AST_MODEL_REVISION,
        },
        manifest["duration"],
    )


def build(
    manifest_path: Path,
    basic_ledger_path: Path,
    ast_ledger_path: Path,
    output_ledger_path: Path,
    summary_path: Path,
    manifest_limit: int = 0,
    duration_tolerance_sec: float = 0.12,
    expected_manifest_sha256: str | None = None,
    expected_basic_ledger_sha256: str | None = None,
    expected_ast_ledger_sha256: str | None = None,
) -> dict[str, Any]:
    if manifest_limit < 0:
        raise ValueError("manifest_limit must be non-negative")
    if duration_tolerance_sec < 0:
        raise ValueError("duration_tolerance_sec must be non-negative")

    inputs = {
        "manifest": manifest_path,
        "basic_ledger": basic_ledger_path,
        "ast_ledger": ast_ledger_path,
    }
    expected_hashes = {
        "manifest": expected_manifest_sha256,
        "basic_ledger": expected_basic_ledger_sha256,
        "ast_ledger": expected_ast_ledger_sha256,
    }
    for name, expected in expected_hashes.items():
        if expected is None:
            raise ValueError(f"expected SHA-256 is required for {name}")
        sha256_text(expected, f"expected_{name}_sha256", "quality contract build")
    hashes_before = {name: sha256_file(path) for name, path in inputs.items()}
    for name, expected in expected_hashes.items():
        if hashes_before[name] != expected:
            raise ValueError(
                f"sha256 mismatch for {inputs[name]}: expected {expected}, got {hashes_before[name]}"
            )

    manifest_records = read_jsonl_records(manifest_path, "manifest")
    manifest_rows = [row for _, row in manifest_records]
    basic_rows = read_jsonl(basic_ledger_path, "basic ledger")
    ast_rows = read_jsonl(ast_ledger_path, "AST ledger")
    hashes_after = {name: sha256_file(path) for name, path in inputs.items()}
    if hashes_before != hashes_after:
        raise ValueError("an input changed while the quality contract ledger was being built")

    if manifest_limit and manifest_limit > len(manifest_rows):
        raise ValueError(
            f"manifest_limit {manifest_limit} exceeds manifest rows {len(manifest_rows)}"
        )
    selected_rows = manifest_rows[:manifest_limit] if manifest_limit else manifest_rows
    full_coverage = manifest_limit == 0
    basic_by_id = validate_coverage(
        manifest_rows, selected_rows, basic_rows, "basic ledger", full_coverage
    )
    ast_by_id = validate_coverage(
        manifest_rows, selected_rows, ast_rows, "AST ledger", full_coverage
    )

    output_ledger_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_output = output_ledger_path.with_name(
        f".{output_ledger_path.name}.tmp.{os.getpid()}"
    )
    blocker_counts: Counter[str] = Counter()
    pass_rows = 0
    evaluated_seconds = 0.0
    pass_seconds = 0.0
    try:
        with temporary_output.open("w", encoding="utf-8") as output:
            selected_lines = {
                str(row["id"]).strip(): line_number
                for line_number, row in manifest_records[: len(selected_rows)]
            }
            for manifest_row in selected_rows:
                row_id = str(manifest_row["id"]).strip()
                row, duration = contract_row(
                    manifest_row,
                    basic_by_id[row_id],
                    ast_by_id[row_id],
                    selected_lines[row_id],
                    duration_tolerance_sec,
                )
                output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
                evaluated_seconds += duration
                if row["quality_pass"]:
                    pass_rows += 1
                    pass_seconds += duration
                blocker_counts.update(row["quality_blockers"])
        hashes_final = {name: sha256_file(path) for name, path in inputs.items()}
        if hashes_final != hashes_after:
            raise ValueError("an input changed while contract rows were being validated")
        output_bytes = temporary_output.stat().st_size
        output_sha256 = sha256_file(temporary_output)
        temporary_output.replace(output_ledger_path)
    except Exception:
        temporary_output.unlink(missing_ok=True)
        raise

    selected_ids = {str(row["id"]).strip() for row in selected_rows}
    summary = {
        "status": "complete" if full_coverage else "pilot_complete_not_full_coverage",
        "bridge_version": BRIDGE_VERSION,
        "generated_at": now(),
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": hashes_after["manifest"],
        "basic_ledger": str(basic_ledger_path.resolve()),
        "basic_ledger_sha256": hashes_after["basic_ledger"],
        "ast_ledger": str(ast_ledger_path.resolve()),
        "ast_ledger_sha256": hashes_after["ast_ledger"],
        "output_ledger": str(output_ledger_path.resolve()),
        "output_ledger_bytes": output_bytes,
        "output_ledger_sha256": output_sha256,
        "manifest_limit": manifest_limit,
        "manifest_rows_total": len(manifest_rows),
        "manifest_rows_selected": len(selected_rows),
        "basic_ledger_rows": len(basic_rows),
        "basic_selected_rows": len(selected_ids & set(basic_by_id)),
        "ast_ledger_rows": len(ast_rows),
        "ast_selected_rows": len(selected_ids & set(ast_by_id)),
        "coverage_complete_for_selection": True,
        "full_quality_evidence_ready": full_coverage,
        "quality_policy_version": FINAL_QUALITY_POLICY_VERSION,
        "quality_policy": FINAL_QUALITY_POLICY,
        "basic_ledger_version": BASIC_LEDGER_VERSION,
        "audio_identity_binding": {
            "manifest_sha256_and_bytes": True,
            "basic_file_sha256_and_bytes": True,
            "basic_ast_manifest_line": True,
            "basic_ast_resolved_path": True,
            "basic_ast_duration_and_format": True,
        },
        "ast_contract": {
            "scorer_version": AST_SCORER_VERSION,
            "model_id": AST_MODEL_ID,
            "model_revision": AST_MODEL_REVISION,
            "score_activation": AST_SCORE_ACTIVATION,
            "window_sec": AST_WINDOW_SEC,
            "hop_sec": AST_HOP_SEC,
            "music_threshold": AST_MUSIC_THRESHOLD,
            "noise_threshold": AST_NOISE_THRESHOLD,
        },
        "duration_tolerance_sec": duration_tolerance_sec,
        "rows": len(selected_rows),
        "quality_pass_rows": pass_rows,
        "quality_failure_rows": len(selected_rows) - pass_rows,
        "quality_blocker_counts": dict(sorted(blocker_counts.items())),
        "evaluated_hours": round(evaluated_seconds / 3600.0, 6),
        "quality_pass_evaluated_hours": round(pass_seconds / 3600.0, 6),
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Joined quality evidence is routing/readiness evidence only; it does not "
            "create candidate, counted, reviewed, or final-accepted hours."
        ),
    }
    temporary_summary = summary_path.with_name(f".{summary_path.name}.tmp.{os.getpid()}")
    try:
        temporary_summary.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary_summary.replace(summary_path)
    except Exception:
        temporary_summary.unlink(missing_ok=True)
        raise
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--basic-ledger", type=Path, required=True)
    parser.add_argument("--ast-ledger", type=Path, required=True)
    parser.add_argument("--output-ledger", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--manifest-limit", type=int, default=0)
    parser.add_argument("--duration-tolerance-sec", type=float, default=0.12)
    parser.add_argument("--expected-manifest-sha256")
    parser.add_argument("--expected-basic-ledger-sha256")
    parser.add_argument("--expected-ast-ledger-sha256")
    args = parser.parse_args()

    summary = build(
        args.manifest,
        args.basic_ledger,
        args.ast_ledger,
        args.output_ledger,
        args.summary,
        args.manifest_limit,
        args.duration_tolerance_sec,
        args.expected_manifest_sha256,
        args.expected_basic_ledger_sha256,
        args.expected_ast_ledger_sha256,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
