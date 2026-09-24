#!/usr/bin/env python3
"""Seal the independent gates required to count a queryable TTS package."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "queryable_counting_receipt_auditor_v4"
PUBLISHER_VERSION = "queryable_corpus_publisher_v3"
CONTRACT_AUDITOR_VERSION = "queryable_corpus_contract_auditor_v1"
OBJECT_AUDITOR_VERSION = "queryable_audio_object_auditor_v1"
LISTENING_AUDITOR_VERSION = "queryable_listening_review_auditor_v5"
PACKAGING_CHAIN_AUDITOR_VERSION = "queryable_audio_packaging_chain_auditor_v1"
QUALITY_POLICY_VERSION = "tts_final_quality_v1"
RECEIPT_SOURCE_PATH = Path(__file__).resolve()
DEPTH_METRICS = (
    "speakers_ge_10h",
    "speakers_ge_20h",
    "speakers_ge_50h",
    "female_speakers_ge_10h",
    "female_speakers_ge_20h",
    "female_speakers_ge_50h",
)
PUBLISHER_VALIDATIONS = (
    "pinned_inputs",
    "unique_segment_ids",
    "unique_speaker_ids",
    "final_speaker_ids_resolved",
    "enrichment_contracts_complete",
    "addition_contracts_complete",
    "final_contract_rights_allowed",
    "final_contract_quality_policy_enforced",
    "final_contract_audio_fingerprints_unique",
)
PACKAGING_ARTIFACT_KEYS = (
    "segments",
    "quality_ledger",
    "source_map_summary",
    "source_map",
    "stager_summary",
    "object_map",
    "object_ledger_summary",
    "object_ledger",
    "object_audit",
)
PACKAGING_SOURCE_KEYS = (
    "source_map_builder",
    "stager",
    "object_ledger_builder",
    "object_auditor",
    "packaging_auditor",
)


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
    actual_sha256 = verify_hash(path, expected_sha256, label)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must contain a JSON object")
    return value, actual_sha256


def require_equal(actual: Any, expected: Any, label: str) -> None:
    if actual != expected:
        raise ValueError(f"{label} mismatch: expected {expected!r}, got {actual!r}")


def require_true(value: Any, label: str) -> None:
    if value is not True:
        raise ValueError(f"{label} must be the JSON boolean true")


def require_finite_nonnegative(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} is not numeric") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be finite and nonnegative")
    return number


def require_nonnegative_int(value: Any, label: str) -> int:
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


def require_path(report_value: Any, expected_path: Path, label: str) -> None:
    report_path = Path(str(report_value or ""))
    if not report_path.is_absolute():
        raise ValueError(f"{label} must be an absolute path")
    require_equal(report_path.resolve(), expected_path.resolve(), label)


def bind_evidence_records(
    evidence: Any, keys: tuple[str, ...], label: str
) -> dict[str, tuple[Path, str]]:
    if not isinstance(evidence, dict):
        raise ValueError(f"{label} evidence must be a JSON object")
    if set(evidence) != set(keys):
        raise ValueError(
            f"{label} evidence keys mismatch: expected {sorted(keys)}, "
            f"got {sorted(evidence)}"
        )
    bound = {}
    for key in keys:
        record = evidence[key]
        if not isinstance(record, dict):
            raise ValueError(f"{label} {key} evidence must be a JSON object")
        path = Path(str(record.get("path") or ""))
        if not path.is_absolute() or not path.is_file():
            raise ValueError(f"{label} {key} evidence path is not an absolute file")
        expected_hash = require_sha256(
            record.get("sha256"), f"{label} {key} evidence hash"
        )
        verify_hash(path, expected_hash, f"{label} {key} evidence")
        bound[key] = (path.resolve(), expected_hash)
    return bound


def bind_review_protocols(
    paths: list[Path],
    expected_hashes: list[str],
    reported_protocols: Any,
) -> list[dict[str, str]]:
    if not paths or len(paths) != len(expected_hashes):
        raise ValueError(
            "review protocol paths and hashes must be nonempty and aligned"
        )
    if not isinstance(reported_protocols, list):
        raise ValueError("listening audit review protocols must be a list")

    bound: list[dict[str, str]] = []
    seen_paths: set[Path] = set()
    seen_hashes: set[str] = set()
    for index, (path, expected_hash) in enumerate(zip(paths, expected_hashes), 1):
        resolved = path.resolve()
        if resolved in seen_paths:
            raise ValueError(f"duplicate review protocol path at position {index}")
        actual_hash = verify_hash(path, expected_hash, f"review protocol {index}")
        if actual_hash in seen_hashes:
            raise ValueError(f"duplicate review protocol hash at position {index}")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError(f"review protocol {index} must contain a JSON object")
        version = str(value.get("version") or "").strip()
        if not version:
            raise ValueError(f"review protocol {index} version is empty")
        seen_paths.add(resolved)
        seen_hashes.add(actual_hash)
        bound.append({"path": str(resolved), "sha256": actual_hash, "version": version})

    normalized_reported: list[dict[str, str]] = []
    for index, record in enumerate(reported_protocols, 1):
        if not isinstance(record, dict):
            raise ValueError(
                f"listening audit review protocol {index} is not an object"
            )
        path = Path(str(record.get("path") or ""))
        if not path.is_absolute():
            raise ValueError(
                f"listening audit review protocol {index} path is not absolute"
            )
        normalized_reported.append(
            {
                "path": str(path.resolve()),
                "sha256": require_sha256(
                    record.get("sha256"),
                    f"listening audit review protocol {index} hash",
                ),
                "version": str(record.get("version") or "").strip(),
            }
        )
    bound.sort(key=lambda record: record["sha256"])
    normalized_reported.sort(key=lambda record: record["sha256"])
    require_equal(normalized_reported, bound, "listening audit review protocols")
    return bound


def require_passed(report: dict[str, Any], version: str, label: str) -> None:
    require_equal(report.get("status"), "passed", f"{label} status")
    require_equal(report.get("auditor_version"), version, f"{label} auditor version")
    require_true(report.get("ready_for_counting"), f"{label} readiness")
    require_equal(
        require_nonnegative_int(report.get("issue_count"), f"{label} issue count"),
        0,
        f"{label} issue count",
    )
    issue_counts = report.get("issue_counts")
    if not isinstance(issue_counts, dict) or issue_counts:
        raise ValueError(f"{label} issue map must be an empty JSON object")


def final_acceptance_group(publisher: dict[str, Any]) -> tuple[int, float]:
    groups = publisher.get("by_acceptance_status")
    if not isinstance(groups, list):
        raise ValueError("publisher acceptance groups must be a list")
    matches = [
        row
        for row in groups
        if isinstance(row, dict) and row.get("acceptance_status") == "final_accepted"
    ]
    if len(matches) != 1:
        raise ValueError("publisher must contain exactly one final_accepted group")
    row = matches[0]
    return (
        require_nonnegative_int(row.get("rows"), "publisher final row count"),
        require_finite_nonnegative(row.get("hours"), "publisher final group hours"),
    )


def audit(
    publisher_summary_path: Path,
    publisher_summary_sha256: str,
    contract_audit_path: Path,
    contract_audit_sha256: str,
    object_audit_path: Path,
    object_audit_sha256: str,
    listening_audit_path: Path,
    listening_audit_sha256: str,
    segments_path: Path,
    segments_sha256: str,
    speakers_path: Path,
    speakers_sha256: str,
    publisher_source_path: Path,
    publisher_source_sha256: str,
    contract_auditor_source_path: Path,
    contract_auditor_source_sha256: str,
    object_auditor_source_path: Path,
    object_auditor_source_sha256: str,
    listening_auditor_source_path: Path,
    listening_auditor_source_sha256: str,
    object_ledger_path: Path,
    object_ledger_sha256: str,
    review_ledger_path: Path,
    review_ledger_sha256: str,
    review_protocol_paths: list[Path],
    review_protocol_sha256s: list[str],
    packaging_chain_audit_path: Path,
    packaging_chain_audit_sha256: str,
    packaging_chain_auditor_source_path: Path,
    packaging_chain_auditor_source_sha256: str,
) -> dict[str, Any]:
    receipt_source_hash = sha256_file(RECEIPT_SOURCE_PATH)
    source_specs = (
        ("publisher", publisher_source_path, publisher_source_sha256),
        (
            "contract_auditor",
            contract_auditor_source_path,
            contract_auditor_source_sha256,
        ),
        ("object_auditor", object_auditor_source_path, object_auditor_source_sha256),
        (
            "listening_auditor",
            listening_auditor_source_path,
            listening_auditor_source_sha256,
        ),
        (
            "packaging_chain_auditor",
            packaging_chain_auditor_source_path,
            packaging_chain_auditor_source_sha256,
        ),
    )
    source_hashes = {
        label: verify_hash(path, expected, f"{label} source")
        for label, path, expected in source_specs
    }
    publisher, publisher_summary_hash = read_json(
        publisher_summary_path, publisher_summary_sha256, "publisher summary"
    )
    contract, contract_hash = read_json(
        contract_audit_path, contract_audit_sha256, "contract audit"
    )
    objects, object_hash = read_json(
        object_audit_path, object_audit_sha256, "object audit"
    )
    listening, listening_hash = read_json(
        listening_audit_path, listening_audit_sha256, "listening audit"
    )
    packaging, packaging_hash = read_json(
        packaging_chain_audit_path,
        packaging_chain_audit_sha256,
        "packaging chain audit",
    )
    segments_hash = verify_hash(segments_path, segments_sha256, "segments")
    speakers_hash = verify_hash(speakers_path, speakers_sha256, "speakers")
    object_ledger_hash = verify_hash(
        object_ledger_path, object_ledger_sha256, "object ledger"
    )
    review_ledger_hash = verify_hash(
        review_ledger_path, review_ledger_sha256, "review ledger"
    )
    review_protocols = bind_review_protocols(
        review_protocol_paths,
        review_protocol_sha256s,
        listening.get("review_protocols"),
    )

    require_equal(publisher.get("status"), "complete", "publisher status")
    require_equal(
        publisher.get("publisher_version"), PUBLISHER_VERSION, "publisher version"
    )
    require_equal(
        publisher.get("final_quality_policy_version"),
        QUALITY_POLICY_VERSION,
        "publisher final quality policy version",
    )
    validations = publisher.get("validations")
    if not isinstance(validations, dict):
        raise ValueError("publisher validations must be an object")
    missing_validations = [
        key for key in PUBLISHER_VALIDATIONS if validations.get(key) is not True
    ]
    if missing_validations:
        raise ValueError(
            f"publisher validations are not all true: {missing_validations}"
        )

    require_passed(contract, CONTRACT_AUDITOR_VERSION, "contract audit")
    require_passed(objects, OBJECT_AUDITOR_VERSION, "object audit")
    require_passed(listening, LISTENING_AUDITOR_VERSION, "listening audit")

    require_equal(packaging.get("status"), "passed", "packaging chain status")
    require_equal(
        packaging.get("auditor_version"),
        PACKAGING_CHAIN_AUDITOR_VERSION,
        "packaging chain auditor version",
    )
    require_equal(
        packaging.get("quality_policy_version"),
        QUALITY_POLICY_VERSION,
        "packaging chain quality policy",
    )
    require_true(
        packaging.get("ready_for_counting_receipt"),
        "packaging chain receipt readiness",
    )
    require_zero_hours(packaging, "packaging chain audit")
    packaging_evidence = packaging.get("evidence")
    expected_packaging_keys = set(PACKAGING_ARTIFACT_KEYS) | {"sources"}
    if not isinstance(packaging_evidence, dict) or set(packaging_evidence) != (
        expected_packaging_keys
    ):
        raise ValueError("packaging chain evidence keys mismatch")
    packaging_artifacts = bind_evidence_records(
        {key: packaging_evidence[key] for key in PACKAGING_ARTIFACT_KEYS},
        PACKAGING_ARTIFACT_KEYS,
        "packaging chain",
    )
    packaging_sources = bind_evidence_records(
        packaging_evidence.get("sources"),
        PACKAGING_SOURCE_KEYS,
        "packaging chain source",
    )
    require_equal(
        packaging_sources["object_auditor"],
        (
            object_auditor_source_path.resolve(),
            source_hashes["object_auditor"],
        ),
        "packaging chain object-auditor source",
    )
    require_equal(
        packaging_sources["packaging_auditor"],
        (
            packaging_chain_auditor_source_path.resolve(),
            source_hashes["packaging_chain_auditor"],
        ),
        "packaging chain auditor source",
    )

    for report, label in (
        (publisher, "publisher"),
        (contract, "contract audit"),
        (objects, "object audit"),
        (listening, "listening audit"),
    ):
        require_path(
            report.get("out_segments")
            if label == "publisher"
            else report.get("segments"),
            segments_path,
            f"{label} segments path",
        )
        require_equal(
            report.get("out_segments_sha256")
            if label == "publisher"
            else report.get("segments_sha256"),
            segments_hash,
            f"{label} segments hash",
        )
    for report, label in ((publisher, "publisher"), (contract, "contract audit")):
        require_path(
            report.get("out_speakers")
            if label == "publisher"
            else report.get("speakers"),
            speakers_path,
            f"{label} speakers path",
        )
        require_equal(
            report.get("out_speakers_sha256")
            if label == "publisher"
            else report.get("speakers_sha256"),
            speakers_hash,
            f"{label} speakers hash",
        )
    require_path(
        objects.get("object_ledger"), object_ledger_path, "object audit ledger path"
    )
    require_equal(
        objects.get("object_ledger_sha256"),
        object_ledger_hash,
        "object audit ledger hash",
    )
    require_equal(
        packaging_artifacts["segments"],
        (segments_path.resolve(), segments_hash),
        "packaging chain segments evidence",
    )
    require_equal(
        packaging_artifacts["object_ledger"],
        (object_ledger_path.resolve(), object_ledger_hash),
        "packaging chain object-ledger evidence",
    )
    require_equal(
        packaging_artifacts["object_audit"],
        (object_audit_path.resolve(), object_hash),
        "packaging chain object-audit evidence",
    )
    require_path(
        listening.get("review_ledger"),
        review_ledger_path,
        "listening audit review ledger path",
    )
    require_equal(
        listening.get("review_ledger_sha256"),
        review_ledger_hash,
        "listening audit review ledger hash",
    )

    publisher_rows = require_nonnegative_int(
        publisher.get("published_rows"), "publisher row count"
    )
    publisher_hours = require_finite_nonnegative(
        publisher.get("published_hours"), "publisher hours"
    )
    final_rows, grouped_final_hours = final_acceptance_group(publisher)
    final_hours = require_finite_nonnegative(
        publisher.get("final_accepted_hours"), "publisher final accepted hours"
    )
    require_equal(grouped_final_hours, final_hours, "publisher final accepted hours")
    require_equal(contract.get("rows"), publisher_rows, "contract row count")
    require_equal(contract.get("hours"), publisher_hours, "contract hours")
    require_equal(
        contract.get("contract_complete_rows"),
        publisher.get("contract_complete_rows"),
        "contract-complete row count",
    )
    require_equal(
        contract.get("final_accepted_rows"), final_rows, "contract final row count"
    )
    require_equal(
        contract.get("final_accepted_hours"),
        final_hours,
        "contract final accepted hours",
    )
    require_equal(
        contract.get("final_quality_policy_version"),
        QUALITY_POLICY_VERSION,
        "contract final quality policy version",
    )
    require_equal(
        contract.get("source_policy_sha256"),
        publisher.get("source_policy_sha256"),
        "source policy hash",
    )

    require_equal(objects.get("final_rows"), final_rows, "object audit final row count")
    require_true(
        objects.get("content_hash_verification_requested"),
        "object content-hash verification",
    )
    require_equal(
        objects.get("content_hash_verified_objects"),
        objects.get("unique_ledger_objects"),
        "verified object count",
    )
    require_equal(
        objects.get("unique_final_audio_refs"),
        final_rows,
        "final audio-reference count",
    )
    require_equal(
        require_nonnegative_int(
            packaging.get("final_rows"), "packaging chain final row count"
        ),
        final_rows,
        "packaging chain final row count",
    )
    packaging_unique_objects = require_nonnegative_int(
        packaging.get("unique_objects"), "packaging chain unique objects"
    )
    require_equal(
        packaging_unique_objects,
        require_nonnegative_int(
            objects.get("unique_ledger_objects"), "object audit unique objects"
        ),
        "packaging chain unique objects",
    )
    require_equal(
        require_nonnegative_int(
            packaging.get("content_hash_verified_objects"),
            "packaging chain verified objects",
        ),
        packaging_unique_objects,
        "packaging chain verified objects",
    )
    require_equal(
        require_nonnegative_int(
            packaging.get("unique_object_bytes"),
            "packaging chain unique object bytes",
        ),
        require_nonnegative_int(
            objects.get("content_hash_verified_bytes"),
            "object audit verified bytes",
        ),
        "packaging chain verified bytes",
    )
    require_equal(
        listening.get("segment_rows"), publisher_rows, "listening segment count"
    )
    require_equal(listening.get("final_rows"), final_rows, "listening final row count")
    require_equal(
        listening.get("final_rows_with_required_passes"),
        final_rows,
        "listening final rows with required passes",
    )
    review_rows = require_nonnegative_int(
        listening.get("review_rows"), "listening review row count"
    )
    confirmed_full_playback_rows = require_nonnegative_int(
        listening.get("full_playback_confirmed_rows"),
        "listening full-playback-confirmed row count",
    )
    require_equal(
        confirmed_full_playback_rows,
        review_rows,
        "listening full-playback confirmation coverage",
    )
    minimum_passes = require_nonnegative_int(
        listening.get("minimum_passes"), "minimum listening passes"
    )
    if minimum_passes < 1:
        raise ValueError("minimum listening passes must be at least one")

    scorecard = contract.get("scorecard")
    if not isinstance(scorecard, dict):
        raise ValueError("contract scorecard must be an object")
    depth = {}
    for metric in DEPTH_METRICS:
        contract_value = require_nonnegative_int(
            scorecard.get(metric), f"contract {metric}"
        )
        publisher_value = require_nonnegative_int(
            publisher.get(metric), f"publisher {metric}"
        )
        require_equal(contract_value, publisher_value, metric)
        depth[metric] = contract_value

    # Detect any evidence mutation that occurred while the receipt was assembled.
    closing_artifacts = (
        (
            publisher_summary_path,
            publisher_summary_hash,
            "publisher summary closing hash",
        ),
        (contract_audit_path, contract_hash, "contract audit closing hash"),
        (object_audit_path, object_hash, "object audit closing hash"),
        (listening_audit_path, listening_hash, "listening audit closing hash"),
        (
            packaging_chain_audit_path,
            packaging_hash,
            "packaging chain audit closing hash",
        ),
        (segments_path, segments_hash, "segments closing hash"),
        (speakers_path, speakers_hash, "speakers closing hash"),
        (object_ledger_path, object_ledger_hash, "object ledger closing hash"),
        (review_ledger_path, review_ledger_hash, "review ledger closing hash"),
    )
    for path, expected_hash, label in closing_artifacts:
        require_equal(sha256_file(path), expected_hash, label)
    for label, path, _ in source_specs:
        require_equal(
            sha256_file(path), source_hashes[label], f"{label} source closing hash"
        )
    for index, protocol in enumerate(review_protocols, 1):
        require_equal(
            sha256_file(Path(protocol["path"])),
            protocol["sha256"],
            f"review protocol {index} closing hash",
        )
    require_equal(
        sha256_file(RECEIPT_SOURCE_PATH),
        receipt_source_hash,
        "receipt_auditor source closing hash",
    )

    evidence = {
        "publisher_summary": {
            "path": str(publisher_summary_path.resolve()),
            "sha256": publisher_summary_hash,
        },
        "contract_audit": {
            "path": str(contract_audit_path.resolve()),
            "sha256": contract_hash,
        },
        "object_audit": {
            "path": str(object_audit_path.resolve()),
            "sha256": object_hash,
        },
        "listening_audit": {
            "path": str(listening_audit_path.resolve()),
            "sha256": listening_hash,
        },
        "packaging_chain_audit": {
            "path": str(packaging_chain_audit_path.resolve()),
            "sha256": packaging_hash,
        },
        "segments": {"path": str(segments_path.resolve()), "sha256": segments_hash},
        "speakers": {"path": str(speakers_path.resolve()), "sha256": speakers_hash},
        "object_ledger": {
            "path": str(object_ledger_path.resolve()),
            "sha256": object_ledger_hash,
        },
        "review_ledger": {
            "path": str(review_ledger_path.resolve()),
            "sha256": review_ledger_hash,
        },
        "review_protocols": review_protocols,
        "sources": {
            **{
                label: {"path": str(path.resolve()), "sha256": source_hashes[label]}
                for label, path, _ in source_specs
            },
            "receipt_auditor": {
                "path": str(RECEIPT_SOURCE_PATH),
                "sha256": receipt_source_hash,
            },
        },
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed",
        "auditor_version": AUDITOR_VERSION,
        "publisher_version": PUBLISHER_VERSION,
        "final_quality_policy_version": QUALITY_POLICY_VERSION,
        "minimum_listening_passes": minimum_passes,
        "confirmed_full_playback_reviews": confirmed_full_playback_rows,
        "published_rows": publisher_rows,
        "published_hours": publisher_hours,
        "final_accepted_rows": final_rows,
        "final_accepted_hours": final_hours,
        "counted_hours": final_hours,
        **depth,
        "evidence": evidence,
        "ready_for_counting": True,
        "counting_rule": (
            "Count only final rows jointly covered by the pinned publisher, contract, "
            "content-hashed audio-object, packaging-lineage, and provenance-bearing "
            "listening-review gates, including explicit full-playback confirmation."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--publisher-summary", type=Path, required=True)
    parser.add_argument("--publisher-summary-sha256", required=True)
    parser.add_argument("--contract-audit", type=Path, required=True)
    parser.add_argument("--contract-audit-sha256", required=True)
    parser.add_argument("--object-audit", type=Path, required=True)
    parser.add_argument("--object-audit-sha256", required=True)
    parser.add_argument("--listening-audit", type=Path, required=True)
    parser.add_argument("--listening-audit-sha256", required=True)
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256", required=True)
    parser.add_argument("--speakers", type=Path, required=True)
    parser.add_argument("--speakers-sha256", required=True)
    parser.add_argument("--publisher-source", type=Path, required=True)
    parser.add_argument("--publisher-source-sha256", required=True)
    parser.add_argument("--contract-auditor-source", type=Path, required=True)
    parser.add_argument("--contract-auditor-source-sha256", required=True)
    parser.add_argument("--object-auditor-source", type=Path, required=True)
    parser.add_argument("--object-auditor-source-sha256", required=True)
    parser.add_argument("--listening-auditor-source", type=Path, required=True)
    parser.add_argument("--listening-auditor-source-sha256", required=True)
    parser.add_argument("--object-ledger", type=Path, required=True)
    parser.add_argument("--object-ledger-sha256", required=True)
    parser.add_argument("--review-ledger", type=Path, required=True)
    parser.add_argument("--review-ledger-sha256", required=True)
    parser.add_argument("--review-protocol", type=Path, action="append", required=True)
    parser.add_argument("--review-protocol-sha256", action="append", required=True)
    parser.add_argument("--packaging-chain-audit", type=Path, required=True)
    parser.add_argument("--packaging-chain-audit-sha256", required=True)
    parser.add_argument("--packaging-chain-auditor-source", type=Path, required=True)
    parser.add_argument("--packaging-chain-auditor-source-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.publisher_summary,
        args.publisher_summary_sha256,
        args.contract_audit,
        args.contract_audit_sha256,
        args.object_audit,
        args.object_audit_sha256,
        args.listening_audit,
        args.listening_audit_sha256,
        args.segments,
        args.segments_sha256,
        args.speakers,
        args.speakers_sha256,
        args.publisher_source,
        args.publisher_source_sha256,
        args.contract_auditor_source,
        args.contract_auditor_source_sha256,
        args.object_auditor_source,
        args.object_auditor_source_sha256,
        args.listening_auditor_source,
        args.listening_auditor_source_sha256,
        args.object_ledger,
        args.object_ledger_sha256,
        args.review_ledger,
        args.review_ledger_sha256,
        args.review_protocol,
        args.review_protocol_sha256,
        args.packaging_chain_audit,
        args.packaging_chain_audit_sha256,
        args.packaging_chain_auditor_source,
        args.packaging_chain_auditor_source_sha256,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
