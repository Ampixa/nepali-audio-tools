#!/usr/bin/env python3
"""Audit queryable audio packaging lineage from quality evidence to objects."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "queryable_audio_packaging_chain_auditor_v1"
SOURCE_MAP_BUILDER_VERSION = "queryable_audio_source_map_builder_v1"
STAGER_VERSION = "queryable_audio_object_stager_v1"
OBJECT_LEDGER_BUILDER_VERSION = "queryable_audio_object_ledger_builder_v1"
OBJECT_AUDITOR_VERSION = "queryable_audio_object_auditor_v1"
QUALITY_POLICY_VERSION = "tts_final_quality_v1"
AUDITOR_SOURCE_PATH = Path(__file__).resolve()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError(f"{label} is not a lowercase SHA-256")
    return text


def verify_hash(path: Path, expected: str, label: str) -> str:
    expected = require_sha256(expected, f"expected {label} hash")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {expected}, got {actual}"
        )
    return actual


def read_json(
    path: Path, expected_sha256: str, label: str
) -> tuple[dict[str, Any], str]:
    actual = verify_hash(path, expected_sha256, label)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must contain a JSON object")
    return value, actual


def require_equal(actual: Any, expected: Any, label: str) -> None:
    if actual != expected:
        raise ValueError(f"{label} mismatch: expected {expected!r}, got {actual!r}")


def require_true(value: Any, label: str) -> None:
    if value is not True:
        raise ValueError(f"{label} must be the JSON boolean true")


def require_path(value: Any, expected: Path, label: str) -> None:
    path = Path(str(value or ""))
    if not path.is_absolute():
        raise ValueError(f"{label} is not an absolute path")
    require_equal(path.resolve(), expected.resolve(), label)


def nonnegative_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        raw = value.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"{label} {key} must be numeric zero")
        number = float(raw)
        if not math.isfinite(number) or number != 0.0:
            raise ValueError(f"{label} {key} must be zero")


def safe_package_child(root: Path, value: Any, label: str) -> Path:
    text = str(value or "").strip()
    relative = Path(text)
    if (
        not text
        or relative.is_absolute()
        or ".." in relative.parts
        or relative.as_posix() != text
        or text == "."
    ):
        raise ValueError(f"{label} is not a canonical safe relative path")
    child = (root / relative).resolve()
    try:
        child.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{label} escapes the staged package") from exc
    return child


def audit(
    segments_path: Path,
    segments_sha256: str,
    quality_ledger_path: Path,
    quality_ledger_sha256: str,
    source_map_summary_path: Path,
    source_map_summary_sha256: str,
    source_map_path: Path,
    source_map_sha256: str,
    stager_summary_path: Path,
    stager_summary_sha256: str,
    object_map_path: Path,
    object_map_sha256: str,
    object_ledger_summary_path: Path,
    object_ledger_summary_sha256: str,
    object_ledger_path: Path,
    object_ledger_sha256: str,
    object_audit_path: Path,
    object_audit_sha256: str,
    source_map_builder_source_path: Path,
    source_map_builder_source_sha256: str,
    stager_source_path: Path,
    stager_source_sha256: str,
    object_ledger_builder_source_path: Path,
    object_ledger_builder_source_sha256: str,
    object_auditor_source_path: Path,
    object_auditor_source_sha256: str,
) -> dict[str, Any]:
    auditor_source_hash = sha256_file(AUDITOR_SOURCE_PATH)
    artifacts = {
        "segments": (segments_path, segments_sha256),
        "quality_ledger": (quality_ledger_path, quality_ledger_sha256),
        "source_map": (source_map_path, source_map_sha256),
        "object_map": (object_map_path, object_map_sha256),
        "object_ledger": (object_ledger_path, object_ledger_sha256),
    }
    artifact_hashes = {
        label: verify_hash(path, expected, label)
        for label, (path, expected) in artifacts.items()
    }
    source_map_summary, source_map_summary_hash = read_json(
        source_map_summary_path,
        source_map_summary_sha256,
        "source map summary",
    )
    stager_summary, stager_summary_hash = read_json(
        stager_summary_path, stager_summary_sha256, "stager summary"
    )
    object_ledger_summary, object_ledger_summary_hash = read_json(
        object_ledger_summary_path,
        object_ledger_summary_sha256,
        "object ledger summary",
    )
    object_audit, object_audit_hash = read_json(
        object_audit_path, object_audit_sha256, "object audit"
    )
    reports = {
        "source_map_summary": (
            source_map_summary_path,
            source_map_summary_hash,
        ),
        "stager_summary": (stager_summary_path, stager_summary_hash),
        "object_ledger_summary": (
            object_ledger_summary_path,
            object_ledger_summary_hash,
        ),
        "object_audit": (object_audit_path, object_audit_hash),
    }
    sources = {
        "source_map_builder": (
            source_map_builder_source_path,
            source_map_builder_source_sha256,
        ),
        "stager": (stager_source_path, stager_source_sha256),
        "object_ledger_builder": (
            object_ledger_builder_source_path,
            object_ledger_builder_source_sha256,
        ),
        "object_auditor": (
            object_auditor_source_path,
            object_auditor_source_sha256,
        ),
    }
    source_hashes = {
        label: verify_hash(path, expected, f"{label} source")
        for label, (path, expected) in sources.items()
    }

    require_equal(source_map_summary.get("status"), "complete", "source map status")
    require_equal(
        source_map_summary.get("builder_version"),
        SOURCE_MAP_BUILDER_VERSION,
        "source map builder version",
    )
    require_equal(
        source_map_summary.get("quality_policy_version"),
        QUALITY_POLICY_VERSION,
        "source map quality policy",
    )
    require_true(
        source_map_summary.get("ready_for_remote_object_staging"),
        "source map staging readiness",
    )
    require_path(
        source_map_summary.get("segments"), segments_path, "source map segments"
    )
    require_equal(
        source_map_summary.get("segments_sha256"),
        artifact_hashes["segments"],
        "source map segments hash",
    )
    require_path(
        source_map_summary.get("quality_ledger"),
        quality_ledger_path,
        "source map quality ledger",
    )
    require_equal(
        source_map_summary.get("quality_ledger_sha256"),
        artifact_hashes["quality_ledger"],
        "source map quality ledger hash",
    )
    require_path(
        source_map_summary.get("source_map"), source_map_path, "source map output"
    )
    require_equal(
        source_map_summary.get("source_map_sha256"),
        artifact_hashes["source_map"],
        "source map output hash",
    )
    require_path(
        source_map_summary.get("builder_source"),
        source_map_builder_source_path,
        "source map builder source",
    )
    require_equal(
        source_map_summary.get("builder_source_sha256"),
        source_hashes["source_map_builder"],
        "source map builder source hash",
    )
    require_zero_hours(source_map_summary, "source map summary")

    require_equal(stager_summary.get("status"), "passed", "stager status")
    require_equal(
        stager_summary.get("stager_version"), STAGER_VERSION, "stager version"
    )
    require_path(stager_summary.get("segments"), segments_path, "stager segments")
    require_equal(
        stager_summary.get("segments_sha256"),
        artifact_hashes["segments"],
        "stager segments hash",
    )
    require_path(stager_summary.get("source_map"), source_map_path, "stager source map")
    require_equal(
        stager_summary.get("source_map_sha256"),
        artifact_hashes["source_map"],
        "stager source map hash",
    )
    require_equal(
        stager_summary.get("source_root"),
        source_map_summary.get("source_root"),
        "source root",
    )
    source_root = Path(str(source_map_summary.get("source_root") or ""))
    if not source_root.is_absolute():
        raise ValueError("source-map source root is not an absolute path")
    require_equal(str(source_root), str(source_root.resolve()), "canonical source root")
    require_path(
        stager_summary.get("stager_source"), stager_source_path, "stager source"
    )
    require_equal(
        stager_summary.get("stager_source_sha256"),
        source_hashes["stager"],
        "stager source hash",
    )
    package_root = Path(str(stager_summary.get("output_package") or ""))
    if not package_root.is_absolute():
        raise ValueError("stager output package is not an absolute path")
    package_root = package_root.resolve()
    require_path(stager_summary_path, package_root / "summary.json", "stager summary")
    expected_audio_root = safe_package_child(
        package_root, stager_summary.get("audio_root_relative"), "stager audio root"
    )
    expected_object_map = safe_package_child(
        package_root, stager_summary.get("object_map_relative"), "stager object map"
    )
    require_equal(expected_object_map, object_map_path.resolve(), "staged object map")
    require_equal(
        stager_summary.get("object_map_sha256"),
        artifact_hashes["object_map"],
        "stager object map hash",
    )
    require_zero_hours(stager_summary, "stager summary")

    require_equal(
        object_ledger_summary.get("status"), "complete", "object ledger status"
    )
    require_equal(
        object_ledger_summary.get("builder_version"),
        OBJECT_LEDGER_BUILDER_VERSION,
        "object ledger builder version",
    )
    require_path(
        object_ledger_summary.get("segments"),
        segments_path,
        "object ledger segments",
    )
    require_equal(
        object_ledger_summary.get("segments_sha256"),
        artifact_hashes["segments"],
        "object ledger segments hash",
    )
    require_path(
        object_ledger_summary.get("object_map"),
        object_map_path,
        "object ledger object map",
    )
    require_equal(
        object_ledger_summary.get("object_map_sha256"),
        artifact_hashes["object_map"],
        "object ledger object map hash",
    )
    require_path(
        object_ledger_summary.get("audio_root"),
        expected_audio_root,
        "object ledger audio root",
    )
    require_path(
        object_ledger_summary.get("ledger"),
        object_ledger_path,
        "object ledger output",
    )
    require_equal(
        object_ledger_summary.get("ledger_sha256"),
        artifact_hashes["object_ledger"],
        "object ledger output hash",
    )
    require_path(
        object_ledger_summary.get("builder_source"),
        object_ledger_builder_source_path,
        "object ledger builder source",
    )
    require_equal(
        object_ledger_summary.get("builder_source_sha256"),
        source_hashes["object_ledger_builder"],
        "object ledger builder source hash",
    )
    require_true(
        object_ledger_summary.get("ready_for_independent_object_audit"),
        "object ledger audit readiness",
    )
    require_zero_hours(object_ledger_summary, "object ledger summary")

    require_equal(object_audit.get("status"), "passed", "object audit status")
    require_equal(
        object_audit.get("auditor_version"),
        OBJECT_AUDITOR_VERSION,
        "object auditor version",
    )
    require_true(object_audit.get("ready_for_counting"), "object audit readiness")
    require_equal(
        nonnegative_int(object_audit.get("issue_count"), "object audit issue count"),
        0,
        "object audit issue count",
    )
    issue_counts = object_audit.get("issue_counts")
    if not isinstance(issue_counts, dict) or issue_counts:
        raise ValueError("object audit issues must be an empty JSON object")
    require_path(object_audit.get("segments"), segments_path, "object audit segments")
    require_equal(
        object_audit.get("segments_sha256"),
        artifact_hashes["segments"],
        "object audit segments hash",
    )
    require_path(
        object_audit.get("object_ledger"), object_ledger_path, "object audit ledger"
    )
    require_equal(
        object_audit.get("object_ledger_sha256"),
        artifact_hashes["object_ledger"],
        "object audit ledger hash",
    )
    require_path(
        object_audit.get("audio_root"), expected_audio_root, "object audit audio root"
    )
    require_true(
        object_audit.get("content_hash_verification_requested"),
        "object audit hash verification",
    )
    require_equal(
        object_audit.get("content_hash_verified_objects"),
        object_audit.get("unique_ledger_objects"),
        "object audit verified objects",
    )

    final_rows = nonnegative_int(
        source_map_summary.get("final_rows"), "source map final rows"
    )
    quality_rows = nonnegative_int(
        source_map_summary.get("quality_ledger_rows"),
        "source map quality-ledger rows",
    )
    if quality_rows < final_rows:
        raise ValueError("quality-ledger rows cannot be fewer than final rows")
    row_claims = {
        "source map matched rows": source_map_summary.get("matched_quality_rows"),
        "source map rows": source_map_summary.get("source_map_rows"),
        "stager final rows": stager_summary.get("final_rows"),
        "stager source map rows": stager_summary.get("source_map_rows"),
        "stager object map rows": stager_summary.get("object_map_rows"),
        "object ledger final rows": object_ledger_summary.get("final_rows"),
        "object ledger map rows": object_ledger_summary.get("object_map_rows"),
        "object ledger rows": object_ledger_summary.get("ledger_rows"),
        "object audit final rows": object_audit.get("final_rows"),
        "object audit ledger rows": object_audit.get("ledger_rows"),
    }
    for label, value in row_claims.items():
        require_equal(nonnegative_int(value, label), final_rows, label)

    unique_objects = nonnegative_int(
        stager_summary.get("unique_objects"), "stager unique objects"
    )
    object_claims = {
        "object ledger unique objects": object_ledger_summary.get("unique_objects"),
        "object audit unique objects": object_audit.get("unique_ledger_objects"),
        "object audit disk objects": object_audit.get("disk_objects"),
        "object audit verified objects": object_audit.get(
            "content_hash_verified_objects"
        ),
    }
    for label, value in object_claims.items():
        require_equal(nonnegative_int(value, label), unique_objects, label)
    unique_object_bytes = nonnegative_int(
        stager_summary.get("unique_object_bytes"), "stager unique object bytes"
    )
    byte_claims = {
        "object ledger unique object bytes": object_ledger_summary.get(
            "unique_object_bytes"
        ),
        "object audit verified bytes": object_audit.get("content_hash_verified_bytes"),
    }
    for label, value in byte_claims.items():
        require_equal(nonnegative_int(value, label), unique_object_bytes, label)

    closing = {
        **{
            label: (path, artifact_hashes[label])
            for label, (path, _) in artifacts.items()
        },
        **reports,
        **{
            f"{label}_source": (path, source_hashes[label])
            for label, (path, _) in sources.items()
        },
    }
    for label, (path, expected_hash) in closing.items():
        require_equal(sha256_file(path), expected_hash, f"{label} closing hash")
    require_equal(
        sha256_file(AUDITOR_SOURCE_PATH),
        auditor_source_hash,
        "packaging auditor source closing hash",
    )

    evidence = {
        **{
            label: {"path": str(path.resolve()), "sha256": artifact_hashes[label]}
            for label, (path, _) in artifacts.items()
        },
        **{
            label: {"path": str(path.resolve()), "sha256": expected_hash}
            for label, (path, expected_hash) in reports.items()
        },
        "sources": {
            **{
                label: {"path": str(path.resolve()), "sha256": source_hashes[label]}
                for label, (path, _) in sources.items()
            },
            "packaging_auditor": {
                "path": str(AUDITOR_SOURCE_PATH),
                "sha256": auditor_source_hash,
            },
        },
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed",
        "auditor_version": AUDITOR_VERSION,
        "quality_policy_version": QUALITY_POLICY_VERSION,
        "final_rows": final_rows,
        "unique_objects": unique_objects,
        "unique_object_bytes": unique_object_bytes,
        "content_hash_verified_objects": unique_objects,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "evidence": evidence,
        "ready_for_counting_receipt": True,
        "counting_rule": (
            "Packaging-chain verification is zero-hour provenance evidence. "
            "A contract audit, listening audit, and aggregate counting receipt "
            "remain required before final hours can be counted."
        ),
    }


def add_artifact_arguments(parser: argparse.ArgumentParser, name: str) -> None:
    option = name.replace("_", "-")
    parser.add_argument(f"--{option}", dest=name, type=Path, required=True)
    parser.add_argument(f"--{option}-sha256", dest=f"{name}_sha256", required=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    names = (
        "segments",
        "quality_ledger",
        "source_map_summary",
        "source_map",
        "stager_summary",
        "object_map",
        "object_ledger_summary",
        "object_ledger",
        "object_audit",
        "source_map_builder_source",
        "stager_source",
        "object_ledger_builder_source",
        "object_auditor_source",
    )
    for name in names:
        add_artifact_arguments(parser, name)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    values = []
    for name in names:
        values.extend((getattr(args, name), getattr(args, f"{name}_sha256")))
    report = audit(*values)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
