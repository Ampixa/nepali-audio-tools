#!/usr/bin/env python3
"""Build a fail-closed checkpoint for the active Nepali TTS program."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEPTH_METRICS = (
    "speakers_ge_10h",
    "speakers_ge_20h",
    "speakers_ge_50h",
    "female_speakers_ge_10h",
    "female_speakers_ge_20h",
    "female_speakers_ge_50h",
)

REMOTE_LIVENESS_AUDIT_VERSION = "remote_job_liveness_audit_v1"
REMOTE_PROGRESS_AUDIT_VERSION = "remote_job_liveness_progress_audit_v1"
REMOTE_CONTINUITY_AUDIT_VERSION = "remote_job_liveness_continuity_audit_v1"
REMOTE_ROLLOVER_AUDIT_VERSION = "remote_job_liveness_rollover_audit_v1"
REMOTE_PHASE_TRANSITION_AUDIT_VERSION = "remote_job_liveness_phase_transition_audit_v1"
REMOTE_COMPLETION_AUDIT_VERSION = "remote_job_liveness_completion_audit_v1"
OMAC_TRANSFER_RESUME_AUDIT_VERSION = "omac_transfer_resume_audit_v2"
OMAC_DOWNSTREAM_RELAUNCH_AUDIT_VERSION = "omac_downstream_relaunch_audit_v1"
OMAC_DOWNSTREAM_DEPLOYMENT_VERSION = "omac_downstream_runner_deployment_v1"
REMOTE_HOST_AVAILABILITY_AUDIT_VERSION = "remote_host_availability_audit_v2"
OMAC_SSH_VISIBILITY_OBSERVATION_VERSION = "omac_ssh_reachability_observation_v1"
OMAC_DOWNSTREAM_SLEEP_GUARD_READINESS_VERSION = (
    "omac_downstream_sleep_guard_readiness_v1"
)
OMAC_REPEATED_TIMEOUT_AUDIT_VERSION = "omac_repeated_timeout_audit_v1"
K2_SENDER_STALL_AUDIT_VERSION = "k2_sender_stall_audit_v1"
OMAC_K2_CROSS_ENDPOINT_STALL_AUDIT_VERSION = "omac_k2_cross_endpoint_stall_audit_v1"
HF_DISCOVERY_DRIFT_AUDIT_VERSION = "hf_discovery_revision_drift_audit_v1"
HF_AUDIT_COVERAGE_GAP_VERSION = "hf_audit_coverage_gap_v1"
QUERYABLE_COUNTING_RECEIPT_VERSION = "queryable_counting_receipt_auditor_v4"
QUERYABLE_PUBLISHER_VERSION = "queryable_corpus_publisher_v3"
QUERYABLE_CONTRACT_AUDITOR_VERSION = "queryable_corpus_contract_auditor_v1"
QUERYABLE_OBJECT_AUDITOR_VERSION = "queryable_audio_object_auditor_v1"
QUERYABLE_LISTENING_AUDITOR_VERSION = "queryable_listening_review_auditor_v5"
QUERYABLE_PACKAGING_CHAIN_AUDITOR_VERSION = "queryable_audio_packaging_chain_auditor_v1"
QUERYABLE_PACKAGING_ARTIFACT_KEYS = (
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
QUERYABLE_PACKAGING_SOURCE_KEYS = (
    "source_map_builder",
    "stager",
    "object_ledger_builder",
    "object_auditor",
    "packaging_auditor",
)
EXPECTED_OMAC_DOWNSTREAM_RUNNERS = {
    "run_omac_post_transfer_audits.sh",
    "run_omac_queryable_reproduction_audit.sh",
    "run_omac_indicvoices_ast_pilot.sh",
    "run_omac_indicvoices_fingerprint_audit.sh",
    "run_omac_indicvoices_ast_full_quality.sh",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def validate_optional_receipt_pin(
    path: Path | None, expected_sha256: str | None
) -> str | None:
    if (path is None) != (expected_sha256 is None):
        raise ValueError(
            "queryable counting receipt path and SHA-256 must be supplied together"
        )
    if path is None:
        return None
    return validate_expected_file_pin(
        path, expected_sha256, "queryable counting receipt"
    )


def validate_expected_file_pin(
    path: Path, expected_sha256: str | None, label: str
) -> str:
    expected = str(expected_sha256 or "").strip()
    if len(expected) != 64 or any(
        char not in "0123456789abcdef" for char in expected
    ):
        raise ValueError(f"{label} expected SHA-256 is invalid")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} must be a regular non-symlink file")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"{label} SHA-256 mismatch: expected {expected}, got {actual}"
        )
    return actual


def validate_promotion_pins(
    publisher_path: Path,
    publisher_expected_sha256: str | None,
    receipt_path: Path | None,
    receipt_expected_sha256: str | None,
) -> tuple[str | None, str | None]:
    receipt_hash = validate_optional_receipt_pin(
        receipt_path, receipt_expected_sha256
    )
    publisher_hash = (
        validate_expected_file_pin(
            publisher_path,
            publisher_expected_sha256,
            "publisher summary",
        )
        if publisher_expected_sha256 is not None
        else None
    )
    if receipt_hash is not None and publisher_hash is None:
        raise ValueError(
            "publisher summary SHA-256 is required with a queryable counting receipt"
        )
    return publisher_hash, receipt_hash


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    if path.is_symlink():
        raise ValueError("checkpoint output path must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def source_record(path: Path) -> dict[str, str]:
    return {"path": str(path.resolve()), "sha256": sha256_file(path)}


def require_nonnegative_json_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative JSON integer")
    return value


def validate_receipt_record(record: Any, label: str) -> tuple[Path, str]:
    if not isinstance(record, dict):
        raise ValueError(
            f"queryable counting receipt {label} evidence is not an object"
        )
    path = Path(str(record.get("path") or ""))
    if not path.is_absolute():
        raise ValueError(f"queryable counting receipt {label} path is not absolute")
    if not path.is_file():
        raise ValueError(f"queryable counting receipt {label} path is not a file")
    expected_hash = str(record.get("sha256") or "")
    if len(expected_hash) != 64 or any(
        char not in "0123456789abcdef" for char in expected_hash
    ):
        raise ValueError(f"queryable counting receipt {label} hash is invalid")
    if sha256_file(path) != expected_hash:
        raise ValueError(f"queryable counting receipt {label} hash mismatch")
    return path.resolve(), expected_hash


def validate_receipt_evidence_record(
    evidence: dict[str, Any], key: str, label: str
) -> tuple[Path, str]:
    if key not in evidence:
        raise ValueError(f"queryable counting receipt is missing {label} evidence")
    return validate_receipt_record(evidence[key], label)


def require_passed_receipt_audit(
    report: dict[str, Any], expected_version: str, label: str
) -> None:
    if report.get("status") != "passed":
        raise ValueError(f"queryable counting receipt {label} is not passed")
    if report.get("auditor_version") != expected_version:
        raise ValueError(f"queryable counting receipt {label} version mismatch")
    if report.get("ready_for_counting") is not True:
        raise ValueError(f"queryable counting receipt {label} is not ready")
    issue_count = report.get("issue_count")
    issue_counts = report.get("issue_counts")
    if (
        type(issue_count) is not int
        or issue_count != 0
        or not isinstance(issue_counts, dict)
        or issue_counts
    ):
        raise ValueError(f"queryable counting receipt {label} has issues")


def build_queryable_counting_summary(
    value: dict[str, Any], publisher_path: Path, publisher: dict[str, Any]
) -> dict[str, Any]:
    if value.get("status") != "passed":
        raise ValueError("queryable counting receipt is not passed")
    if value.get("auditor_version") != QUERYABLE_COUNTING_RECEIPT_VERSION:
        raise ValueError("queryable counting receipt version mismatch")
    if value.get("ready_for_counting") is not True:
        raise ValueError("queryable counting receipt is not ready for counting")
    if value.get("publisher_version") != QUERYABLE_PUBLISHER_VERSION:
        raise ValueError("queryable counting receipt publisher version mismatch")
    if value.get("final_quality_policy_version") != "tts_final_quality_v1":
        raise ValueError("queryable counting receipt quality policy mismatch")

    evidence = value.get("evidence")
    if not isinstance(evidence, dict):
        raise ValueError("queryable counting receipt evidence must be an object")
    artifact_records = {
        key: validate_receipt_evidence_record(evidence, key, label)
        for key, label in (
            ("publisher_summary", "publisher summary"),
            ("contract_audit", "contract audit"),
            ("object_audit", "object audit"),
            ("listening_audit", "listening audit"),
            ("packaging_chain_audit", "packaging chain audit"),
            ("segments", "segments"),
            ("speakers", "speakers"),
            ("object_ledger", "object ledger"),
            ("review_ledger", "review ledger"),
        )
    }
    if artifact_records["publisher_summary"][0] != publisher_path.resolve():
        raise ValueError("queryable counting receipt publisher path mismatch")

    source_evidence = evidence.get("sources")
    if not isinstance(source_evidence, dict):
        raise ValueError("queryable counting receipt source evidence must be an object")
    source_records = {
        key: validate_receipt_evidence_record(source_evidence, key, label)
        for key, label in (
            ("publisher", "publisher source"),
            ("contract_auditor", "contract auditor source"),
            ("object_auditor", "object auditor source"),
            ("listening_auditor", "listening auditor source"),
            ("packaging_chain_auditor", "packaging chain auditor source"),
            ("receipt_auditor", "receipt auditor source"),
        )
    }
    expected_source_paths = {
        "publisher": Path(__file__).with_name("publish_queryable_corpus.py").resolve(),
        "contract_auditor": Path(__file__)
        .with_name("audit_queryable_corpus_contract.py")
        .resolve(),
        "object_auditor": Path(__file__)
        .with_name("audit_queryable_audio_objects.py")
        .resolve(),
        "listening_auditor": Path(__file__)
        .with_name("audit_queryable_listening_reviews.py")
        .resolve(),
        "packaging_chain_auditor": Path(__file__)
        .with_name("audit_queryable_audio_packaging_chain.py")
        .resolve(),
        "receipt_auditor": Path(__file__)
        .with_name("audit_queryable_counting_receipt.py")
        .resolve(),
    }
    for key, expected_path in expected_source_paths.items():
        if source_records[key][0] != expected_path:
            raise ValueError(f"queryable counting receipt {key} source path mismatch")

    protocol_evidence = evidence.get("review_protocols")
    if not isinstance(protocol_evidence, list) or not protocol_evidence:
        raise ValueError(
            "queryable counting receipt review protocol evidence must be nonempty"
        )
    protocol_records: list[dict[str, str]] = []
    seen_protocol_hashes: set[str] = set()
    seen_protocol_paths: set[Path] = set()
    for index, record in enumerate(protocol_evidence, 1):
        path, expected_hash = validate_receipt_record(
            record, f"review protocol {index}"
        )
        version = str(record.get("version") or "").strip()
        protocol = load_json(path)
        if not version or str(protocol.get("version") or "").strip() != version:
            raise ValueError(
                f"queryable counting receipt review protocol {index} version mismatch"
            )
        if path in seen_protocol_paths or expected_hash in seen_protocol_hashes:
            raise ValueError(
                "queryable counting receipt has duplicate review protocols"
            )
        seen_protocol_paths.add(path)
        seen_protocol_hashes.add(expected_hash)
        protocol_records.append(
            {"path": str(path), "sha256": expected_hash, "version": version}
        )
    protocol_records.sort(key=lambda record: record["sha256"])

    contract = load_json(artifact_records["contract_audit"][0])
    objects = load_json(artifact_records["object_audit"][0])
    listening = load_json(artifact_records["listening_audit"][0])
    packaging = load_json(artifact_records["packaging_chain_audit"][0])
    require_passed_receipt_audit(
        contract, QUERYABLE_CONTRACT_AUDITOR_VERSION, "contract audit"
    )
    require_passed_receipt_audit(
        objects, QUERYABLE_OBJECT_AUDITOR_VERSION, "object audit"
    )
    require_passed_receipt_audit(
        listening, QUERYABLE_LISTENING_AUDITOR_VERSION, "listening audit"
    )
    if packaging.get("status") != "passed":
        raise ValueError("queryable counting receipt packaging chain is not passed")
    if packaging.get("auditor_version") != QUERYABLE_PACKAGING_CHAIN_AUDITOR_VERSION:
        raise ValueError("queryable counting receipt packaging chain version mismatch")
    if packaging.get("quality_policy_version") != "tts_final_quality_v1":
        raise ValueError("queryable counting receipt packaging chain policy mismatch")
    if packaging.get("ready_for_counting_receipt") is not True:
        raise ValueError("queryable counting receipt packaging chain is not ready")
    require_zero_audit_hours(packaging, "queryable counting receipt packaging chain")

    packaging_evidence = packaging.get("evidence")
    expected_packaging_keys = set(QUERYABLE_PACKAGING_ARTIFACT_KEYS) | {"sources"}
    if not isinstance(packaging_evidence, dict) or set(packaging_evidence) != (
        expected_packaging_keys
    ):
        raise ValueError("queryable counting receipt packaging evidence keys mismatch")
    packaging_artifact_records = {
        key: validate_receipt_evidence_record(
            packaging_evidence, key, f"packaging {key}"
        )
        for key in QUERYABLE_PACKAGING_ARTIFACT_KEYS
    }
    packaging_source_evidence = packaging_evidence.get("sources")
    if not isinstance(packaging_source_evidence, dict) or set(
        packaging_source_evidence
    ) != set(QUERYABLE_PACKAGING_SOURCE_KEYS):
        raise ValueError("queryable counting receipt packaging source keys mismatch")
    packaging_source_records = {
        key: validate_receipt_evidence_record(
            packaging_source_evidence, key, f"packaging {key} source"
        )
        for key in QUERYABLE_PACKAGING_SOURCE_KEYS
    }
    expected_packaging_source_paths = {
        "source_map_builder": Path(__file__)
        .with_name("build_queryable_audio_source_map.py")
        .resolve(),
        "stager": Path(__file__)
        .with_name("stage_queryable_audio_objects.py")
        .resolve(),
        "object_ledger_builder": Path(__file__)
        .with_name("build_queryable_audio_object_ledger.py")
        .resolve(),
        "object_auditor": expected_source_paths["object_auditor"],
        "packaging_auditor": expected_source_paths["packaging_chain_auditor"],
    }
    for key, expected_path in expected_packaging_source_paths.items():
        if packaging_source_records[key][0] != expected_path:
            raise ValueError(
                f"queryable counting receipt packaging {key} source path mismatch"
            )
    if packaging_source_records["object_auditor"] != source_records["object_auditor"]:
        raise ValueError(
            "queryable counting receipt packaging object-auditor source mismatch"
        )
    if (
        packaging_source_records["packaging_auditor"]
        != source_records["packaging_chain_auditor"]
    ):
        raise ValueError("queryable counting receipt packaging auditor source mismatch")

    segments_path, segments_hash = artifact_records["segments"]
    speakers_path, speakers_hash = artifact_records["speakers"]
    for report, label in (
        (publisher, "publisher"),
        (contract, "contract audit"),
        (objects, "object audit"),
        (listening, "listening audit"),
    ):
        report_path_key = "out_segments" if label == "publisher" else "segments"
        report_hash_key = (
            "out_segments_sha256" if label == "publisher" else "segments_sha256"
        )
        if Path(str(report.get(report_path_key) or "")).resolve() != segments_path:
            raise ValueError(
                f"queryable counting receipt {label} segments path mismatch"
            )
        if report.get(report_hash_key) != segments_hash:
            raise ValueError(
                f"queryable counting receipt {label} segments hash mismatch"
            )
    for report, label in ((publisher, "publisher"), (contract, "contract audit")):
        report_path_key = "out_speakers" if label == "publisher" else "speakers"
        report_hash_key = (
            "out_speakers_sha256" if label == "publisher" else "speakers_sha256"
        )
        if Path(str(report.get(report_path_key) or "")).resolve() != speakers_path:
            raise ValueError(
                f"queryable counting receipt {label} speakers path mismatch"
            )
        if report.get(report_hash_key) != speakers_hash:
            raise ValueError(
                f"queryable counting receipt {label} speakers hash mismatch"
            )

    object_ledger_path, object_ledger_hash = artifact_records["object_ledger"]
    if Path(str(objects.get("object_ledger") or "")).resolve() != object_ledger_path:
        raise ValueError("queryable counting receipt object ledger path mismatch")
    if objects.get("object_ledger_sha256") != object_ledger_hash:
        raise ValueError("queryable counting receipt object ledger hash mismatch")
    if packaging_artifact_records["segments"] != artifact_records["segments"]:
        raise ValueError(
            "queryable counting receipt packaging segments evidence mismatch"
        )
    if packaging_artifact_records["object_ledger"] != artifact_records["object_ledger"]:
        raise ValueError(
            "queryable counting receipt packaging object ledger evidence mismatch"
        )
    if packaging_artifact_records["object_audit"] != artifact_records["object_audit"]:
        raise ValueError(
            "queryable counting receipt packaging object audit evidence mismatch"
        )
    review_ledger_path, review_ledger_hash = artifact_records["review_ledger"]
    if Path(str(listening.get("review_ledger") or "")).resolve() != review_ledger_path:
        raise ValueError("queryable counting receipt review ledger path mismatch")
    if listening.get("review_ledger_sha256") != review_ledger_hash:
        raise ValueError("queryable counting receipt review ledger hash mismatch")
    reported_protocols = listening.get("review_protocols")
    if not isinstance(reported_protocols, list):
        raise ValueError(
            "queryable counting receipt listening protocols are not a list"
        )
    normalized_reported_protocols = []
    for index, record in enumerate(reported_protocols, 1):
        if not isinstance(record, dict):
            raise ValueError(
                f"queryable counting receipt listening protocol {index} is not an object"
            )
        normalized_reported_protocols.append(
            {
                "path": str(Path(str(record.get("path") or "")).resolve()),
                "sha256": str(record.get("sha256") or ""),
                "version": str(record.get("version") or "").strip(),
            }
        )
    normalized_reported_protocols.sort(key=lambda record: record["sha256"])
    if normalized_reported_protocols != protocol_records:
        raise ValueError("queryable counting receipt review protocols mismatch")

    final_hours = float(publisher.get("final_accepted_hours") or 0.0)
    if float(value.get("final_accepted_hours") or 0.0) != final_hours:
        raise ValueError("queryable counting receipt final accepted hours mismatch")
    if float(value.get("counted_hours") or 0.0) != final_hours:
        raise ValueError("queryable counting receipt counted hours mismatch")
    if int(value.get("published_rows") or 0) != int(
        publisher.get("published_rows") or 0
    ):
        raise ValueError("queryable counting receipt published rows mismatch")
    if float(value.get("published_hours") or 0.0) != float(
        publisher.get("published_hours") or 0.0
    ):
        raise ValueError("queryable counting receipt published hours mismatch")
    final_rows = int(value.get("final_accepted_rows") or 0)
    if int(contract.get("final_accepted_rows") or 0) != final_rows:
        raise ValueError("queryable counting receipt contract final rows mismatch")
    if float(contract.get("final_accepted_hours") or 0.0) != final_hours:
        raise ValueError("queryable counting receipt contract final hours mismatch")
    if int(contract.get("rows") or 0) != int(value.get("published_rows") or 0):
        raise ValueError("queryable counting receipt contract published rows mismatch")
    if float(contract.get("hours") or 0.0) != float(
        value.get("published_hours") or 0.0
    ):
        raise ValueError("queryable counting receipt contract published hours mismatch")
    if int(objects.get("final_rows") or 0) != final_rows:
        raise ValueError("queryable counting receipt object final rows mismatch")
    if objects.get("content_hash_verification_requested") is not True:
        raise ValueError("queryable counting receipt object hashes were not requested")
    if int(objects.get("content_hash_verified_objects") or 0) != int(
        objects.get("unique_ledger_objects") or 0
    ):
        raise ValueError("queryable counting receipt object hashes are incomplete")
    packaging_final_rows = require_nonnegative_json_int(
        packaging.get("final_rows"),
        "queryable counting receipt packaging final rows",
    )
    if packaging_final_rows != final_rows:
        raise ValueError("queryable counting receipt packaging final rows mismatch")
    packaging_unique_objects = require_nonnegative_json_int(
        packaging.get("unique_objects"),
        "queryable counting receipt packaging unique objects",
    )
    object_unique_objects = require_nonnegative_json_int(
        objects.get("unique_ledger_objects"),
        "queryable counting receipt object unique objects",
    )
    if packaging_unique_objects != object_unique_objects:
        raise ValueError("queryable counting receipt packaging object count mismatch")
    packaging_verified_objects = require_nonnegative_json_int(
        packaging.get("content_hash_verified_objects"),
        "queryable counting receipt packaging verified objects",
    )
    if packaging_verified_objects != packaging_unique_objects:
        raise ValueError("queryable counting receipt packaging hashes are incomplete")
    packaging_unique_bytes = require_nonnegative_json_int(
        packaging.get("unique_object_bytes"),
        "queryable counting receipt packaging unique bytes",
    )
    object_verified_bytes = require_nonnegative_json_int(
        objects.get("content_hash_verified_bytes"),
        "queryable counting receipt object verified bytes",
    )
    if packaging_unique_bytes != object_verified_bytes:
        raise ValueError("queryable counting receipt packaging byte count mismatch")
    if int(listening.get("segment_rows") or 0) != int(value.get("published_rows") or 0):
        raise ValueError("queryable counting receipt listening segment rows mismatch")
    if int(listening.get("final_rows") or 0) != final_rows:
        raise ValueError("queryable counting receipt listening final rows mismatch")
    if int(listening.get("final_rows_with_required_passes") or 0) != final_rows:
        raise ValueError("queryable counting receipt listening passes are incomplete")
    review_rows = require_nonnegative_json_int(
        listening.get("review_rows"),
        "queryable counting receipt listening review rows",
    )
    confirmed_full_playback_rows = require_nonnegative_json_int(
        listening.get("full_playback_confirmed_rows"),
        "queryable counting receipt full-playback-confirmed rows",
    )
    if confirmed_full_playback_rows != review_rows:
        raise ValueError(
            "queryable counting receipt full-playback confirmation is incomplete"
        )
    for metric in DEPTH_METRICS:
        if int(value.get(metric) or 0) != int(publisher.get(metric) or 0):
            raise ValueError(f"queryable counting receipt {metric} mismatch")
        if int((contract.get("scorecard") or {}).get(metric) or 0) != int(
            value.get(metric) or 0
        ):
            raise ValueError(f"queryable counting receipt contract {metric} mismatch")
    minimum_passes = int(value.get("minimum_listening_passes") or 0)
    if minimum_passes < 1:
        raise ValueError("queryable counting receipt has no required listening pass")
    if int(listening.get("minimum_passes") or 0) != minimum_passes:
        raise ValueError("queryable counting receipt minimum listening passes mismatch")

    return {
        "status": value["status"],
        "auditor_version": value["auditor_version"],
        "final_accepted_rows": final_rows,
        "final_accepted_hours": final_hours,
        "counted_hours": final_hours,
        "minimum_listening_passes": minimum_passes,
        "confirmed_full_playback_reviews": confirmed_full_playback_rows,
        "review_protocol_count": len(protocol_records),
        "packaging_chain_verified": True,
        "ready_for_counting": True,
    }


def require_zero_audit_hours(value: dict[str, Any], label: str) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if field not in value:
            raise ValueError(f"{label} is missing {field}")
        if float(value[field]) != 0.0:
            raise ValueError(f"{label} must remain zero-hour: {field}")


def build_remote_access_visibility_summary(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("audit_version") != OMAC_SSH_VISIBILITY_OBSERVATION_VERSION:
        raise ValueError("remote access visibility observation version mismatch")
    if value.get("status") != "jump_reachable_omac_ssh_banner_timeout":
        raise ValueError("remote access visibility status mismatch")
    require_zero_audit_hours(value, "remote access visibility observation")
    if value.get("audit_scope") != "client_side_ssh_reachability_only":
        raise ValueError("remote access visibility scope changed")
    if (
        value.get("target_alias") != "omac"
        or value.get("jump_host_alias") != "k2"
        or value.get("jump_authentication_observed") is not True
        or value.get("omac_ssh_banner_observed") is not False
        or value.get("omac_remote_command_executed") is not False
        or value.get("remote_runtime_state_observed") is not False
        or value.get("remote_state_changed_by_observation") is not False
    ):
        raise ValueError("remote access visibility observation is inconsistent")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError("remote access visibility unexpectedly requires intervention")
    if (
        value.get("safe_next_action")
        != "retry_read_only_observation_without_restart_or_parallel_launch"
    ):
        raise ValueError("remote access visibility safe action changed")
    if value.get("terminal_error") != "Connection timed out during banner exchange":
        raise ValueError("remote access visibility terminal error changed")
    probe_count = int(value.get("probe_count") or 0)
    connect_timeout_sec = int(value.get("probe_connect_timeout_sec") or 0)
    if probe_count < 3 or connect_timeout_sec <= 0:
        raise ValueError("remote access visibility probe evidence is insufficient")
    captured_at_raw = str(value.get("captured_at") or "")
    try:
        captured_at = datetime.fromisoformat(captured_at_raw.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("remote access visibility captured_at is invalid") from error
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise ValueError("remote access visibility captured_at is not timezone-aware")

    return {
        "status": "jump_reachable_omac_ssh_banner_timeout",
        "observation_version": value["audit_version"],
        "captured_at": captured_at.isoformat(),
        "target_alias": "omac",
        "jump_host_alias": "k2",
        "jump_authentication_observed": True,
        "omac_ssh_banner_observed": False,
        "omac_remote_command_executed": False,
        "remote_runtime_state_observed": False,
        "probe_count": probe_count,
        "probe_connect_timeout_sec": connect_timeout_sec,
        "terminal_error": value["terminal_error"],
        "operator_intervention_required_now": False,
        "safe_next_action": value["safe_next_action"],
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_downstream_sleep_guard_readiness_summary(
    value: dict[str, Any],
) -> dict[str, Any]:
    if value.get("audit_version") != OMAC_DOWNSTREAM_SLEEP_GUARD_READINESS_VERSION:
        raise ValueError("downstream sleep-guard readiness version mismatch")
    if (
        value.get("status")
        != "verified_local_sources_not_deployed_remote_state_unobservable"
    ):
        raise ValueError("downstream sleep-guard readiness status mismatch")
    require_zero_audit_hours(value, "downstream sleep-guard readiness")
    if (
        value.get("local_source_status")
        != "verified_process_bound_sleep_guards_prepared"
        or value.get("deployed_to_omac") is not False
        or value.get("active_remote_chain_modified") is not False
        or value.get("current_remote_chain_guard_coverage_verified") is not False
    ):
        raise ValueError("downstream sleep-guard readiness is internally inconsistent")

    generated_at_raw = str(value.get("generated_at") or "")
    try:
        generated_at = datetime.fromisoformat(generated_at_raw.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("downstream sleep-guard generated_at is invalid") from error
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("downstream sleep-guard generated_at is not timezone-aware")

    records = value.get("local_source_records")
    if not isinstance(records, list) or len(records) != len(
        EXPECTED_OMAC_DOWNSTREAM_RUNNERS
    ):
        raise ValueError("downstream sleep-guard runner record count mismatch")
    script_hashes: dict[str, str] = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("downstream sleep-guard runner record is not an object")
        script_path = Path(str(record.get("path") or ""))
        script_name = script_path.name
        expected_sha256 = str(record.get("sha256") or "")
        if script_name not in EXPECTED_OMAC_DOWNSTREAM_RUNNERS:
            raise ValueError("downstream sleep-guard runner set mismatch")
        if script_name in script_hashes:
            raise ValueError("downstream sleep-guard runner is duplicated")
        if len(expected_sha256) != 64:
            raise ValueError("downstream sleep-guard runner SHA-256 is invalid")
        try:
            int(expected_sha256, 16)
        except ValueError as error:
            raise ValueError(
                "downstream sleep-guard runner SHA-256 is invalid"
            ) from error
        if not script_path.is_file() or sha256_file(script_path) != expected_sha256:
            raise ValueError(
                f"downstream sleep-guard runner hash mismatch: {script_name}"
            )
        script_hashes[script_name] = expected_sha256
    if set(script_hashes) != EXPECTED_OMAC_DOWNSTREAM_RUNNERS:
        raise ValueError("downstream sleep-guard runner set mismatch")

    validation = value.get("validation") or {}
    if (
        validation.get("test_result") != "pass"
        or int(validation.get("focused_runner_tests") or 0) < 31
        or int(validation.get("full_repository_tests") or 0) < 653
        or int(validation.get("shell_syntax_checked_scripts") or 0)
        != len(EXPECTED_OMAC_DOWNSTREAM_RUNNERS)
    ):
        raise ValueError("downstream sleep-guard validation evidence is insufficient")

    observation = value.get("remote_observation") or {}
    if (
        observation.get("target_alias") != "omac"
        or observation.get("configured_proxyjump_result")
        != "ssh_banner_exchange_timeout"
        or observation.get("direct_private_endpoint_result") != "tcp_connect_timeout"
        or observation.get("cdjk_relay_result") != "omac_target_name_not_resolvable"
        or observation.get("omac_remote_command_executed") is not False
        or observation.get("remote_runtime_state_observed") is not False
        or observation.get("remote_state_changed_by_observation") is not False
    ):
        raise ValueError("downstream sleep-guard remote observation is inconsistent")
    safe_next_action = (
        "capture_read_only_omac_state_then_deploy_only_at_a_verified_terminal_"
        "chain_boundary_before_any_relaunch"
    )
    if value.get("safe_next_action") != safe_next_action:
        raise ValueError("downstream sleep-guard safe action mismatch")

    return {
        "status": value["status"],
        "readiness_version": value["audit_version"],
        "generated_at": generated_at.isoformat(),
        "local_source_status": value["local_source_status"],
        "runner_count": len(script_hashes),
        "runner_sha256": dict(sorted(script_hashes.items())),
        "focused_runner_tests": int(validation["focused_runner_tests"]),
        "full_repository_tests": int(validation["full_repository_tests"]),
        "shell_syntax_checked_scripts": int(validation["shell_syntax_checked_scripts"]),
        "deployed_to_omac": False,
        "active_remote_chain_modified": False,
        "current_remote_chain_guard_coverage_verified": False,
        "remote_runtime_state_observed": False,
        "operator_intervention_required_now": False,
        "safe_next_action": safe_next_action,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_remote_host_availability_summary(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("audit_version") != REMOTE_HOST_AVAILABILITY_AUDIT_VERSION:
        raise ValueError("remote host availability audit version mismatch")
    require_zero_audit_hours(value, "remote host availability audit")
    status = value.get("status")
    ready = value.get("week_scale_job_ready")
    blocked_statuses = {
        "blocked_recent_system_sleep_observed",
        "blocked_sleep_enabled_without_system_sleep_prevention",
        "blocked_unbound_system_sleep_prevention",
    }
    pending_status = "guard_active_sleep_free_observation_pending"
    if status == "verified_long_running_host_availability":
        if (
            ready is not True
            or value.get("operator_intervention_required_now") is not False
        ):
            raise ValueError(
                "verified remote host availability is internally inconsistent"
            )
        if value.get("blocker") is not None:
            raise ValueError(
                "verified remote host availability unexpectedly has a blocker"
            )
        expected_action = "continue_existing_jobs_without_power_changes"
    elif status in blocked_statuses:
        if (
            ready is not False
            or value.get("operator_intervention_required_now") is not True
        ):
            raise ValueError(
                "blocked remote host availability is internally inconsistent"
            )
        if not str(value.get("blocker") or "").strip():
            raise ValueError("blocked remote host availability has no blocker")
        expected_action = (
            "obtain_authorized_power_availability_remediation_or_migrate_worker"
        )
    elif status == pending_status:
        if (
            ready is not False
            or value.get("operator_intervention_required_now") is not False
        ):
            raise ValueError(
                "pending remote host availability is internally inconsistent"
            )
        if not str(value.get("blocker") or "").strip():
            raise ValueError("pending remote host availability has no blocker")
        expected_action = "observe_guarded_host_until_lookback_window_is_sleep_free"
    else:
        raise ValueError("remote host availability audit status mismatch")
    if value.get("safe_next_action") != expected_action:
        raise ValueError("remote host availability safe action mismatch")
    if value.get("remote_state_changed_by_audit") is not False:
        raise ValueError("remote host availability audit changed remote state")
    if "omac" not in str(value.get("host") or "").casefold():
        raise ValueError("remote host availability audit host is not omac")
    evidence_sha256 = str(value.get("evidence_sha256") or "")
    if len(evidence_sha256) != 64:
        raise ValueError("remote host availability evidence SHA-256 is invalid")
    if value.get("sleep_log_lookback_coverage_verified") is not True:
        raise ValueError("remote host availability sleep-log coverage is not verified")
    ac_sleep_minutes = int(value.get("ac_system_sleep_minutes") or 0)
    availability_basis = value.get("availability_basis")
    guard_binding = value.get("guard_binding_verified")
    guard_spans_lookback = value.get("guard_spans_lookback")
    if availability_basis == "bounded_controller_guard":
        if value.get("prevent_system_sleep_assertion") is not True:
            raise ValueError("bounded guard basis has no PreventSystemSleep assertion")
        if guard_binding is not True:
            raise ValueError("bounded guard basis is not provenance-bound")
        guard_pid = int(value.get("guard_pid") or 0)
        controller_pid = int(value.get("guard_controller_pid") or 0)
        if guard_pid <= 0 or controller_pid <= 0:
            raise ValueError("bounded guard process identity is invalid")
        if value.get("guard_controller_id") != "k2_to_omac_controller_20260715":
            raise ValueError("bounded guard controller ID is invalid")
        if value.get("guard_command") != f"/usr/bin/caffeinate -s -w {controller_pid}":
            raise ValueError("bounded guard command is invalid")
        guard_evidence_sha256 = str(value.get("guard_evidence_sha256") or "")
        if len(guard_evidence_sha256) != 64:
            raise ValueError("bounded guard evidence SHA-256 is invalid")
        guard_duration_value = value.get("guard_observation_duration_sec")
        guard_duration = (
            float(guard_duration_value) if guard_duration_value is not None else -1.0
        )
        if guard_duration < 0:
            raise ValueError("bounded guard observation duration is invalid")
        expected_spans = (
            guard_duration >= float(value.get("lookback_hours") or 0.0) * 3600
        )
        if guard_spans_lookback is not expected_spans:
            raise ValueError("bounded guard lookback coverage is inconsistent")
        if status == "verified_long_running_host_availability" and not expected_spans:
            raise ValueError("verified bounded guard does not span the lookback")
    elif availability_basis == "ac_sleep_disabled":
        if ac_sleep_minutes != 0:
            raise ValueError("AC-sleep-disabled basis has a nonzero sleep setting")
    elif availability_basis == "unverified":
        if guard_binding is not False or guard_spans_lookback is not False:
            raise ValueError("unverified availability basis claims a bound guard")
        if status in {pending_status, "verified_long_running_host_availability"}:
            raise ValueError("unverified availability basis cannot be pending or ready")
    else:
        raise ValueError("remote host availability basis mismatch")
    return {
        key: value.get(key)
        for key in (
            "audit_version",
            "status",
            "captured_at",
            "host",
            "evidence_sha256",
            "lookback_hours",
            "ac_system_sleep_minutes",
            "prevent_system_sleep_assertion",
            "prevent_user_idle_system_sleep_assertion",
            "availability_basis",
            "guard_evidence",
            "guard_evidence_sha256",
            "guard_captured_at",
            "guard_pid",
            "guard_controller_id",
            "guard_controller_pid",
            "guard_command",
            "guard_binding_verified",
            "guard_observation_duration_sec",
            "guard_spans_lookback",
            "recent_ac_sleep_event_count",
            "recent_ac_sleep_duration_sec",
            "sleep_log_lookback_coverage_verified",
            "earliest_sleep_event_started_at",
            "week_scale_job_ready",
            "blocker",
            "operator_intervention_required_now",
            "safe_next_action",
            "remote_state_changed_by_audit",
            "candidate_audio_hours",
            "counted_hours",
            "final_accepted_hours",
        )
    }


def build_hf_discovery_drift_summary(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("audit_version") != HF_DISCOVERY_DRIFT_AUDIT_VERSION:
        raise ValueError("Hugging Face discovery drift audit version mismatch")
    if (
        value.get("status")
        != "verified_no_repository_revision_inventory_or_rights_drift"
    ):
        raise ValueError("Hugging Face discovery drift audit is not verified")
    require_zero_audit_hours(value, "Hugging Face discovery drift audit")
    baseline_count = int(value.get("baseline_source_count") or 0)
    current_count = int(value.get("current_source_count") or 0)
    if baseline_count <= 0 or current_count != baseline_count:
        raise ValueError("Hugging Face discovery source counts do not reconcile")
    repository_ids = value.get("current_repository_ids")
    if not isinstance(repository_ids, list) or len(repository_ids) != current_count:
        raise ValueError("Hugging Face discovery repository IDs do not reconcile")
    normalized_repository_ids = [str(repo_id).casefold() for repo_id in repository_ids]
    if any(repo_id.count("/") != 1 for repo_id in normalized_repository_ids) or len(
        set(normalized_repository_ids)
    ) != len(normalized_repository_ids):
        raise ValueError(
            "Hugging Face discovery repository IDs are invalid or duplicated"
        )
    authoritative_count = int(value.get("authoritative_coverage_source_count") or 0)
    if authoritative_count < current_count:
        raise ValueError("Hugging Face authoritative coverage count is inconsistent")
    expected_complete = current_count == authoritative_count
    if value.get("authoritative_coverage_complete") is not expected_complete:
        raise ValueError(
            "Hugging Face authoritative coverage completeness is inconsistent"
        )
    if value.get("repository_set_unchanged") is not True:
        raise ValueError("Hugging Face discovery repository set changed")
    for field in (
        "new_repository_count",
        "missing_repository_count",
        "changed_repository_count",
        "revision_drift_count",
        "inventory_drift_count",
        "rights_or_access_drift_count",
    ):
        if int(value.get(field) or 0) != 0:
            raise ValueError(f"Hugging Face discovery drift audit has nonzero {field}")
    for field in (
        "new_repositories",
        "missing_repositories",
        "changed_repositories",
    ):
        if value.get(field) != []:
            raise ValueError(
                f"Hugging Face discovery drift audit has unexpected {field}"
            )
    if value.get("payload_retrieval_status") != "not_retrieved_metadata_only":
        raise ValueError("Hugging Face discovery drift audit retrieved payloads")
    if value.get("remote_state_changed_by_audit") is not False:
        raise ValueError("Hugging Face discovery drift audit changed remote state")
    if (
        value.get("safe_next_action")
        != "continue_using_authoritative_revision_bound_registry"
    ):
        raise ValueError("Hugging Face discovery drift audit safe action changed")
    inputs = value.get("inputs")
    expected_inputs = {
        "baseline_discovery",
        "current_discovery",
        "current_summary",
        "authoritative_coverage",
    }
    if not isinstance(inputs, dict) or set(inputs) != expected_inputs:
        raise ValueError("Hugging Face discovery drift inputs are incomplete")
    for label, record in inputs.items():
        if not isinstance(record, dict) or not str(record.get("path") or ""):
            raise ValueError(
                f"Hugging Face discovery drift input path missing: {label}"
            )
        sha256 = str(record.get("sha256") or "")
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ValueError(
                f"Hugging Face discovery drift input hash invalid: {label}"
            )
    return {
        key: value.get(key)
        for key in (
            "audit_version",
            "status",
            "generated_at",
            "baseline_source_count",
            "current_source_count",
            "current_repository_ids",
            "authoritative_coverage_source_count",
            "authoritative_coverage_complete",
            "baseline_coverage_counts",
            "repository_set_unchanged",
            "new_repository_count",
            "missing_repository_count",
            "changed_repository_count",
            "revision_drift_count",
            "inventory_drift_count",
            "rights_or_access_drift_count",
            "payload_retrieval_status",
            "remote_state_changed_by_audit",
            "safe_next_action",
            "candidate_audio_hours",
            "counted_hours",
            "final_accepted_hours",
            "inputs",
        )
    }


def build_hf_discovery_freshness_summary(
    values: list[dict[str, Any]],
) -> dict[str, Any]:
    summaries = [build_hf_discovery_drift_summary(value) for value in values]
    if len(summaries) == 1:
        return summaries[0]

    authoritative_counts = {
        int(summary["authoritative_coverage_source_count"]) for summary in summaries
    }
    coverage_hashes = {
        summary["inputs"]["authoritative_coverage"]["sha256"] for summary in summaries
    }
    current_discovery_hashes = [
        summary["inputs"]["current_discovery"]["sha256"] for summary in summaries
    ]
    if len(authoritative_counts) != 1 or len(coverage_hashes) != 1:
        raise ValueError(
            "Hugging Face drift audits do not share authoritative coverage"
        )
    if len(set(current_discovery_hashes)) != len(current_discovery_hashes):
        raise ValueError("Hugging Face drift audits repeat a current discovery")

    observed_repository_ids = [
        str(repo_id)
        for summary in summaries
        for repo_id in summary["current_repository_ids"]
    ]
    repositories_by_key = {
        repo_id.casefold(): repo_id for repo_id in observed_repository_ids
    }
    authoritative_count = authoritative_counts.pop()
    if len(repositories_by_key) != authoritative_count:
        raise ValueError(
            "Hugging Face drift audit union does not cover the authoritative repository set"
        )
    unique_repository_ids = [
        repositories_by_key[key] for key in sorted(repositories_by_key)
    ]
    return {
        "audit_version": "hf_discovery_revision_freshness_union_v1",
        "status": "verified_full_authoritative_repository_freshness",
        "audit_count": len(summaries),
        "current_source_observation_count": len(observed_repository_ids),
        "overlap_repository_count": (
            len(observed_repository_ids) - len(unique_repository_ids)
        ),
        "current_source_count": len(unique_repository_ids),
        "current_repository_ids": unique_repository_ids,
        "authoritative_coverage_source_count": authoritative_count,
        "authoritative_coverage_complete": True,
        "repository_set_unchanged": True,
        "changed_repository_count": 0,
        "revision_drift_count": 0,
        "inventory_drift_count": 0,
        "rights_or_access_drift_count": 0,
        "payload_retrieval_status": "not_retrieved_metadata_only",
        "remote_state_changed_by_audit": False,
        "safe_next_action": "continue_using_authoritative_revision_bound_registry",
        "audits": summaries,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_hf_expanded_coverage_summary(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("report_version") != HF_AUDIT_COVERAGE_GAP_VERSION:
        raise ValueError("expanded Hugging Face coverage report version mismatch")
    if value.get("status") != "verified_revision_bound_coverage_gap":
        raise ValueError("expanded Hugging Face coverage report is not verified")
    require_zero_audit_hours(value, "expanded Hugging Face coverage report")

    inputs = value.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != {
        "discovery",
        "registry",
        "triage",
        "policy",
    }:
        raise ValueError("expanded Hugging Face coverage inputs are incomplete")
    discovery_inputs = inputs.get("discovery")
    if not isinstance(discovery_inputs, list) or not discovery_inputs:
        raise ValueError("expanded Hugging Face coverage has no discovery input")
    input_records = [
        *discovery_inputs,
        inputs.get("registry"),
        inputs.get("triage"),
        inputs.get("policy"),
    ]
    for record in input_records:
        if not isinstance(record, dict) or not str(record.get("path") or ""):
            raise ValueError("expanded Hugging Face coverage input path is missing")
        sha256 = str(record.get("sha256") or "")
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ValueError("expanded Hugging Face coverage input hash is invalid")
        input_path = Path(str(record["path"]))
        if not input_path.is_file() or sha256_file(input_path) != sha256:
            raise ValueError("expanded Hugging Face coverage input hash does not match")

    sources = value.get("sources")
    unclassified_queue = value.get("unclassified_queue")
    if not isinstance(sources, list) or not isinstance(unclassified_queue, list):
        raise ValueError("expanded Hugging Face coverage source queues are missing")
    discovered_count = int(value.get("discovered_source_count") or 0)
    unclassified_count = int(value.get("unclassified_source_count") or 0)
    if discovered_count <= 0 or discovered_count != len(sources):
        raise ValueError(
            "expanded Hugging Face discovered source count does not reconcile"
        )
    if unclassified_count != len(unclassified_queue):
        raise ValueError(
            "expanded Hugging Face unclassified source count does not reconcile"
        )

    valid_states = {
        "authoritative_registry",
        "policy_governed_not_registry",
        "triage_decision_not_registry",
        "unclassified_not_registry",
    }
    observed_counts = {state: 0 for state in valid_states}
    source_rows_by_id: dict[str, dict[str, Any]] = {}
    discovered_bytes = 0
    for row in sources:
        if not isinstance(row, dict):
            raise ValueError(
                "expanded Hugging Face coverage source row is not an object"
            )
        repo_id = str(row.get("repo_id") or "")
        key = repo_id.casefold()
        if not repo_id or key in source_rows_by_id:
            raise ValueError(
                "expanded Hugging Face coverage has missing or duplicate repository IDs"
            )
        revision = str(row.get("revision") or "")
        if len(revision) != 40 or any(
            char not in "0123456789abcdef" for char in revision
        ):
            raise ValueError(
                f"expanded Hugging Face coverage revision is invalid: {repo_id}"
            )
        state = row.get("coverage_state")
        if state not in valid_states:
            raise ValueError(
                f"expanded Hugging Face coverage state is invalid: {repo_id}"
            )
        require_zero_audit_hours(row, f"expanded Hugging Face source {repo_id}")
        repository_bytes = int(row.get("repository_bytes") or 0)
        if repository_bytes < 0:
            raise ValueError(
                f"expanded Hugging Face repository bytes are invalid: {repo_id}"
            )
        source_rows_by_id[key] = row
        observed_counts[state] += 1
        discovered_bytes += repository_bytes

    coverage_counts = value.get("coverage_counts")
    if coverage_counts != dict(sorted(observed_counts.items())):
        raise ValueError("expanded Hugging Face coverage counts do not reconcile")
    if sum(observed_counts.values()) != discovered_count:
        raise ValueError("expanded Hugging Face coverage count sum does not reconcile")
    if int(value.get("discovered_repository_bytes") or 0) != discovered_bytes:
        raise ValueError("expanded Hugging Face discovered bytes do not reconcile")

    expected_unclassified = sorted(
        (
            row
            for row in sources
            if row["coverage_state"] == "unclassified_not_registry"
        ),
        key=lambda row: (
            int(row.get("audit_priority_tier") or 0),
            -int(row.get("repository_bytes") or 0),
            str(row["repo_id"]).casefold(),
        ),
    )
    if [row.get("repo_id") for row in unclassified_queue] != [
        row.get("repo_id") for row in expected_unclassified
    ]:
        raise ValueError("expanded Hugging Face unclassified queue does not reconcile")
    if unclassified_count != observed_counts["unclassified_not_registry"]:
        raise ValueError("expanded Hugging Face unclassified coverage count differs")
    unclassified_bytes = sum(
        int(row.get("repository_bytes") or 0) for row in unclassified_queue
    )
    if int(value.get("unclassified_repository_bytes") or 0) != unclassified_bytes:
        raise ValueError("expanded Hugging Face unclassified bytes do not reconcile")
    registry_bytes = sum(
        int(row.get("repository_bytes") or 0)
        for row in sources
        if row["coverage_state"] == "authoritative_registry"
    )
    if int(value.get("registry_coverage_bytes") or 0) != registry_bytes:
        raise ValueError(
            "expanded Hugging Face registry coverage bytes do not reconcile"
        )

    return {
        "report_version": value["report_version"],
        "status": value["status"],
        "generated_at": value.get("generated_at"),
        "discovered_source_count": discovered_count,
        "discovered_repository_bytes": discovered_bytes,
        "coverage_counts": dict(sorted(observed_counts.items())),
        "registry_coverage_bytes": registry_bytes,
        "unclassified_source_count": unclassified_count,
        "unclassified_repository_bytes": unclassified_bytes,
        "unclassified_queue": [
            {
                "repo_id": row.get("repo_id"),
                "revision": row.get("revision"),
                "repository_bytes": row.get("repository_bytes"),
                "declared_license": row.get("declared_license"),
                "rights_status": row.get("rights_status"),
                "audit_priority_tier": row.get("audit_priority_tier"),
                "audit_priority_reason": row.get("audit_priority_reason"),
            }
            for row in unclassified_queue
        ],
        "inputs": inputs,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_remote_liveness_summary(
    liveness: dict[str, Any],
    progress: dict[str, Any],
    continuity: dict[str, Any] | list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if liveness.get("audit_version") != REMOTE_LIVENESS_AUDIT_VERSION:
        raise ValueError("remote liveness audit version mismatch")
    if liveness.get("status") != "verified_live_transfer_with_stale_superseded_records":
        raise ValueError("remote liveness audit status is not verified")
    if progress.get("audit_version") != REMOTE_PROGRESS_AUDIT_VERSION:
        raise ValueError("remote progress audit version mismatch")
    if progress.get("status") != "verified_retry_progress_with_active_rsync":
        raise ValueError("remote progress audit status is not verified")
    require_zero_audit_hours(liveness, "remote liveness audit")
    require_zero_audit_hours(progress, "remote progress audit")

    if liveness.get("operator_intervention_required_now") is not False:
        raise ValueError("remote liveness audit requires operator intervention")
    if progress.get("operator_intervention_required_now") is not False:
        raise ValueError("remote progress audit requires operator intervention")
    if progress.get("transfer_completion_verified") is not False:
        raise ValueError(
            "remote progress audit unexpectedly claims transfer completion"
        )
    if (
        liveness.get("safe_next_action")
        != "continue_observation_without_parallel_launch"
    ):
        raise ValueError("remote liveness audit safe action changed")
    if (
        progress.get("safe_next_action")
        != "continue_observation_without_parallel_launch"
    ):
        raise ValueError("remote progress audit safe action changed")

    identity_fields = (
        ("controller_id", "controller_id"),
        ("controller_pid", "controller_pid"),
        ("current_transfer_job_id", "current_transfer_job_id"),
        ("current_transfer_pid", "current_transfer_pid"),
    )
    for liveness_field, progress_field in identity_fields:
        if liveness.get(liveness_field) != progress.get(progress_field):
            raise ValueError(f"remote liveness identity mismatch: {liveness_field}")

    if liveness.get("snapshot_sha256") != progress.get("after_snapshot_sha256"):
        raise ValueError(
            "remote progress after-snapshot does not match liveness snapshot"
        )
    snapshot_sha256 = str(liveness.get("snapshot_sha256") or "")
    if len(snapshot_sha256) != 64:
        raise ValueError("remote liveness snapshot SHA-256 is invalid")

    before_attempts = int(progress.get("attempts_completed_before") or 0)
    after_attempts = int(progress.get("attempts_completed_after") or 0)
    attempt_advance = int(progress.get("attempt_advance") or 0)
    max_attempts = int(progress.get("max_attempts") or 0)
    remaining = int(progress.get("attempts_remaining_after") or 0)
    if attempt_advance <= 0 or after_attempts - before_attempts != attempt_advance:
        raise ValueError("remote progress attempt advance is inconsistent")
    if max_attempts <= 0 or after_attempts >= max_attempts:
        raise ValueError("remote progress retry budget is exhausted or invalid")
    if max_attempts - after_attempts != remaining:
        raise ValueError("remote progress remaining-attempt count is inconsistent")
    if int(liveness.get("current_transfer_attempts_completed") or 0) != after_attempts:
        raise ValueError("remote liveness and progress attempt counts differ")
    if int(liveness.get("current_transfer_max_attempts") or 0) != max_attempts:
        raise ValueError("remote liveness and progress retry budgets differ")
    if int(liveness.get("current_transfer_attempts_remaining") or 0) != remaining:
        raise ValueError("remote liveness and progress remaining attempts differ")
    if int(progress.get("active_direct_rsync_child_count") or 0) <= 0:
        raise ValueError("remote progress audit has no active direct rsync child")
    if float(progress.get("observation_interval_sec") or 0.0) <= 0.0:
        raise ValueError("remote progress observation interval is invalid")

    liveness_stale = sorted(liveness.get("stale_superseded_running_records") or [])
    progress_stale = sorted(progress.get("stale_superseded_running_records") or [])
    if liveness_stale != progress_stale:
        raise ValueError("remote liveness stale-record sets differ")
    if int(liveness.get("stale_superseded_running_record_count") or -1) != len(
        liveness_stale
    ):
        raise ValueError("remote liveness stale-record count is inconsistent")
    if int(progress.get("stale_superseded_running_record_count") or -1) != len(
        progress_stale
    ):
        raise ValueError("remote progress stale-record count is inconsistent")
    dependent_count = int(liveness.get("dependent_job_count") or 0)
    if dependent_count <= 0 or dependent_count != int(
        progress.get("dependent_job_count") or 0
    ):
        raise ValueError("remote liveness dependent-job counts differ")

    continuity_summaries_by_position: dict[str, dict[str, Any]] = {}
    continuities = (
        continuity
        if isinstance(continuity, list)
        else [continuity]
        if continuity
        else []
    )
    if continuities:
        progress_before_sha256 = str(progress.get("before_snapshot_sha256") or "")
        if (
            len(progress_before_sha256) != 64
            or progress_before_sha256 == snapshot_sha256
        ):
            raise ValueError("remote progress snapshot SHA-256 window is invalid")

        for index, continuity_row in enumerate(continuities):
            label = f"remote continuity audit {index + 1}"
            if continuity_row.get("audit_version") != REMOTE_CONTINUITY_AUDIT_VERSION:
                raise ValueError("remote continuity audit version mismatch")
            if continuity_row.get("status") != "verified_same_attempt_rsync_continuity":
                raise ValueError("remote continuity audit status is not verified")
            require_zero_audit_hours(continuity_row, label)
            if continuity_row.get("operator_intervention_required_now") is not False:
                raise ValueError(
                    "remote continuity audit requires operator intervention"
                )
            if continuity_row.get("transfer_completion_verified") is not False:
                raise ValueError(
                    "remote continuity audit unexpectedly claims transfer completion"
                )
            if (
                continuity_row.get("safe_next_action")
                != "continue_observation_without_parallel_launch"
            ):
                raise ValueError("remote continuity audit safe action changed")
            for liveness_field in (
                "controller_id",
                "controller_pid",
                "current_transfer_job_id",
                "current_transfer_pid",
            ):
                if liveness.get(liveness_field) != continuity_row.get(liveness_field):
                    raise ValueError(
                        f"remote continuity identity mismatch: {liveness_field}"
                    )
            continuity_before_sha256 = str(
                continuity_row.get("before_snapshot_sha256") or ""
            )
            continuity_after_sha256 = str(
                continuity_row.get("after_snapshot_sha256") or ""
            )
            if (
                len(continuity_before_sha256) != 64
                or len(continuity_after_sha256) != 64
                or continuity_before_sha256 == continuity_after_sha256
            ):
                raise ValueError("remote continuity snapshot SHA-256 chain is invalid")
            if int(continuity_row.get("max_attempts") or 0) != max_attempts:
                raise ValueError("remote continuity retry budget differs")
            continuity_stale = sorted(
                continuity_row.get("stale_superseded_running_records") or []
            )
            if continuity_stale != progress_stale:
                raise ValueError("remote continuity stale-record set differs")
            if int(
                continuity_row.get("stale_superseded_running_record_count") or -1
            ) != len(continuity_stale):
                raise ValueError("remote continuity stale-record count is inconsistent")
            if int(continuity_row.get("dependent_job_count") or 0) != dependent_count:
                raise ValueError("remote continuity dependent-job count differs")
            direct_rsync_pid = int(continuity_row.get("direct_rsync_pid") or 0)
            if direct_rsync_pid <= 0:
                raise ValueError("remote continuity audit has no direct rsync PID")
            if (
                float(continuity_row.get("direct_rsync_elapsed_advance_sec") or 0.0)
                <= 0.0
            ):
                raise ValueError("remote continuity rsync elapsed time did not advance")
            if float(continuity_row.get("observation_interval_sec") or 0.0) <= 0.0:
                raise ValueError("remote continuity observation interval is invalid")

        split_indexes = []
        for split_index in range(len(continuities) + 1):
            preceding_rows = continuities[:split_index]
            latest_rows = continuities[split_index:]
            if preceding_rows and (
                preceding_rows[-1].get("after_snapshot_sha256")
                != progress_before_sha256
            ):
                continue
            if latest_rows and (
                latest_rows[0].get("before_snapshot_sha256") != snapshot_sha256
            ):
                continue
            split_indexes.append(split_index)
        if len(split_indexes) != 1:
            raise ValueError(
                "remote continuity snapshots do not adjoin progress window"
            )

        split_index = split_indexes[0]
        continuity_chains = (
            (
                continuities[:split_index],
                "before_current_progress",
                before_attempts,
            ),
            (
                continuities[split_index:],
                "after_current_progress",
                after_attempts,
            ),
        )
        seen_chain_snapshots: set[str] = set()
        for (
            continuity_rows,
            continuity_position,
            continuity_anchor_attempts,
        ) in continuity_chains:
            if not continuity_rows:
                continue
            continuity_summaries = []
            expected_before_sha256 = str(
                continuity_rows[0].get("before_snapshot_sha256") or ""
            )
            chain_snapshot_sha256: set[str] = set()
            expected_direct_rsync_pid = 0
            for chain_index, continuity_row in enumerate(continuity_rows):
                continuity_before_sha256 = str(
                    continuity_row.get("before_snapshot_sha256") or ""
                )
                continuity_after_sha256 = str(
                    continuity_row.get("after_snapshot_sha256") or ""
                )
                if chain_index and continuity_before_sha256 != expected_before_sha256:
                    raise ValueError("remote continuity audit chain is not contiguous")
                if continuity_before_sha256 in chain_snapshot_sha256:
                    raise ValueError("remote continuity audit chain repeats a snapshot")
                chain_snapshot_sha256.add(continuity_before_sha256)
                expected_before_sha256 = continuity_after_sha256
                continuity_before_attempts = int(
                    continuity_row.get("attempts_completed_before") or 0
                )
                continuity_after_attempts = int(
                    continuity_row.get("attempts_completed_after") or 0
                )
                if (
                    continuity_before_attempts != continuity_anchor_attempts
                    or continuity_after_attempts != continuity_anchor_attempts
                    or int(continuity_row.get("attempt_advance") or 0) != 0
                ):
                    raise ValueError(
                        "remote continuity attempt counts are inconsistent"
                    )
                continuity_remaining = max_attempts - continuity_anchor_attempts
                if (
                    int(continuity_row.get("attempts_remaining_after") or 0)
                    != continuity_remaining
                ):
                    raise ValueError(
                        "remote continuity remaining-attempt count differs"
                    )
                direct_rsync_pid = int(continuity_row.get("direct_rsync_pid") or 0)
                if (
                    expected_direct_rsync_pid
                    and direct_rsync_pid != expected_direct_rsync_pid
                ):
                    raise ValueError(
                        "remote continuity direct rsync PID changed within chain"
                    )
                expected_direct_rsync_pid = direct_rsync_pid
                continuity_summaries.append(
                    {
                        "status": continuity_row.get("status"),
                        "audit_version": continuity_row.get("audit_version"),
                        "position": continuity_position,
                        "before_snapshot_sha256": continuity_before_sha256,
                        "after_snapshot_sha256": continuity_after_sha256,
                        "before_captured_at": continuity_row.get("before_captured_at"),
                        "after_captured_at": continuity_row.get("after_captured_at"),
                        "observation_interval_sec": continuity_row.get(
                            "observation_interval_sec"
                        ),
                        "attempts_completed_before": continuity_before_attempts,
                        "attempts_completed_after": continuity_after_attempts,
                        "attempt_advance": 0,
                        "direct_rsync_pid": direct_rsync_pid,
                        "direct_rsync_elapsed_advance_sec": continuity_row.get(
                            "direct_rsync_elapsed_advance_sec"
                        ),
                        "transfer_completion_verified": False,
                        "candidate_audio_hours": 0.0,
                        "counted_hours": 0.0,
                        "final_accepted_hours": 0.0,
                    }
                )
            if expected_before_sha256 in chain_snapshot_sha256:
                raise ValueError("remote continuity audit chain repeats a snapshot")
            chain_snapshot_sha256.add(expected_before_sha256)
            if seen_chain_snapshots.intersection(chain_snapshot_sha256):
                raise ValueError("remote continuity chains repeat a snapshot")
            seen_chain_snapshots.update(chain_snapshot_sha256)
            continuity_summary = continuity_summaries[-1]
            continuity_summary.update(
                chain_length=len(continuity_summaries),
                chain_before_snapshot_sha256=continuity_summaries[0][
                    "before_snapshot_sha256"
                ],
                chain_after_snapshot_sha256=continuity_summaries[-1][
                    "after_snapshot_sha256"
                ],
                chain_observation_interval_sec=sum(
                    float(row["observation_interval_sec"])
                    for row in continuity_summaries
                ),
            )
            continuity_summaries_by_position[continuity_position] = continuity_summary

    summary = {
        "status": "verified_retry_progress_not_complete",
        "point_audit_version": liveness["audit_version"],
        "progress_audit_version": progress["audit_version"],
        "snapshot_host": liveness.get("snapshot_host"),
        "before_snapshot_sha256": progress.get("before_snapshot_sha256"),
        "after_snapshot_sha256": snapshot_sha256,
        "before_captured_at": progress.get("before_captured_at"),
        "after_captured_at": progress.get("after_captured_at"),
        "observation_interval_sec": progress.get("observation_interval_sec"),
        "controller_id": liveness.get("controller_id"),
        "controller_pid": liveness.get("controller_pid"),
        "current_transfer_job_id": liveness.get("current_transfer_job_id"),
        "current_transfer_pid": liveness.get("current_transfer_pid"),
        "attempts_completed_before": before_attempts,
        "attempts_completed_after": after_attempts,
        "attempt_advance": attempt_advance,
        "max_attempts": max_attempts,
        "attempts_remaining_after": remaining,
        "after_transfer_activity_age_sec": progress.get(
            "after_transfer_activity_age_sec"
        ),
        "active_direct_rsync_child_count": progress.get(
            "active_direct_rsync_child_count"
        ),
        "stale_superseded_running_record_count": len(progress_stale),
        "stale_superseded_running_records": progress_stale,
        "dependent_job_count": dependent_count,
        "dependent_chain_status": progress.get("dependent_chain_status"),
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_observation_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    continuity_keys = {
        "before_current_progress": "preceding_same_attempt_continuity",
        "after_current_progress": "latest_same_attempt_continuity",
    }
    for position, continuity_summary in continuity_summaries_by_position.items():
        summary[continuity_keys[position]] = continuity_summary
    return summary


def build_omac_repeated_timeout_summary(
    value: dict[str, Any],
    remote_liveness: dict[str, Any],
    remote_availability: dict[str, Any],
    selected_progress_sha256: str,
    selected_availability_sha256: str,
) -> dict[str, Any]:
    if value.get("audit_version") != OMAC_REPEATED_TIMEOUT_AUDIT_VERSION:
        raise ValueError("OMAC repeated-timeout audit version mismatch")
    if value.get("status") != "verified_three_consecutive_guarded_rsync_poll_timeouts":
        raise ValueError("OMAC repeated-timeout audit status mismatch")
    require_zero_audit_hours(value, "OMAC repeated-timeout audit")
    if value.get("transfer_completion_verified") is not False:
        raise ValueError("OMAC repeated-timeout audit claims transfer completion")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError("OMAC repeated-timeout audit requires operator intervention")
    if value.get("remote_state_changed_by_audit") is not False:
        raise ValueError("OMAC repeated-timeout audit changed remote state")
    if (
        value.get("safe_next_action")
        != "continue_existing_transfer_without_parallel_launch"
    ):
        raise ValueError("OMAC repeated-timeout audit safe action mismatch")

    timeout_count = int(value.get("timeout_event_count") or 0)
    attempts_completed = int(value.get("attempts_completed") or 0)
    active_attempt = int(value.get("active_attempt_number") or 0)
    max_attempts = int(value.get("max_attempts") or 0)
    attempts_remaining = int(value.get("attempts_remaining") or -1)
    configured_timeout = int(value.get("configured_rsync_timeout_sec") or 0)
    if (
        timeout_count != 3
        or attempts_completed != timeout_count
        or active_attempt != timeout_count + 1
        or max_attempts <= attempts_completed
        or attempts_remaining != max_attempts - attempts_completed
        or configured_timeout != 1800
    ):
        raise ValueError("OMAC repeated-timeout retry counts are inconsistent")
    retry_delays = value.get("retry_delay_sequence_sec")
    runtimes = value.get("estimated_active_runtime_sequence_sec")
    if retry_delays != [30, 60, 120]:
        raise ValueError("OMAC repeated-timeout retry delays are inconsistent")
    if (
        not isinstance(runtimes, list)
        or len(runtimes) != timeout_count
        or any(
            not configured_timeout <= float(runtime) <= configured_timeout + 30
            for runtime in runtimes
        )
    ):
        raise ValueError("OMAC repeated-timeout runtimes are inconsistent")
    timing_rows = value.get("timeout_attempts")
    if not isinstance(timing_rows, list) or len(timing_rows) != timeout_count:
        raise ValueError("OMAC repeated-timeout timing rows are incomplete")
    for index, row in enumerate(timing_rows, start=1):
        if (
            not isinstance(row, dict)
            or int(row.get("attempt") or 0) != index
            or int(row.get("configured_timeout_sec") or 0) != configured_timeout
            or int(row.get("retry_delay_sec") or 0) != retry_delays[index - 1]
            or float(row.get("estimated_active_runtime_sec") or 0.0)
            != float(runtimes[index - 1])
            or int(row.get("timeout_rsync_pid") or 0) <= 0
        ):
            raise ValueError("OMAC repeated-timeout timing row is inconsistent")

    if (
        value.get("system_sleep_event_observed_during_series") is not False
        or value.get("guard_covers_full_timeout_series") is not True
        or int(value.get("transport_localized_attempt_number") or 0) != 3
        or value.get("transport_localization")
        != "upstream_of_omac_payload_write_observation"
        or value.get("root_cause_status") != "not_identified"
        or value.get("root_cause_not_distinguished_between")
        != [
            "k2_sender_or_source_storage_responsiveness",
            "network_path_responsiveness",
        ]
    ):
        raise ValueError("OMAC repeated-timeout diagnosis is not fail closed")

    identity_fields = (
        "controller_id",
        "controller_pid",
        "current_transfer_job_id",
        "current_transfer_pid",
    )
    for field in identity_fields:
        if value.get(field) != remote_liveness.get(field):
            raise ValueError(
                f"OMAC repeated-timeout liveness identity mismatch: {field}"
            )
    if attempts_completed != int(remote_liveness.get("attempts_completed_after") or -1):
        raise ValueError("OMAC repeated-timeout attempt count differs from liveness")
    if max_attempts != int(remote_liveness.get("max_attempts") or 0):
        raise ValueError("OMAC repeated-timeout retry budget differs from liveness")
    if attempts_remaining != int(remote_liveness.get("attempts_remaining_after") or -1):
        raise ValueError("OMAC repeated-timeout remaining retries differ from liveness")
    latest_continuity = remote_liveness.get("latest_same_attempt_continuity") or {}
    if (
        int(value.get("active_direct_rsync_pid") or 0) <= 0
        or int(value.get("active_direct_rsync_pid") or 0)
        != int(latest_continuity.get("direct_rsync_pid") or 0)
        or int(latest_continuity.get("attempts_completed_after") or -1)
        != attempts_completed
    ):
        raise ValueError("OMAC repeated-timeout active rsync differs from continuity")
    if (
        remote_availability.get("status") != "verified_long_running_host_availability"
        or remote_availability.get("guard_spans_lookback") is not True
        or int(remote_availability.get("recent_ac_sleep_event_count") or 0) != 0
    ):
        raise ValueError("OMAC repeated-timeout availability is not verified")

    inputs = value.get("inputs")
    expected_inputs = {
        "transfer_log",
        "snapshot",
        "progress_audit",
        "transport_audit",
        "availability_audit",
    }
    if not isinstance(inputs, dict) or set(inputs) != expected_inputs:
        raise ValueError("OMAC repeated-timeout inputs are incomplete")
    for label, record in inputs.items():
        if not isinstance(record, dict) or not str(record.get("path") or ""):
            raise ValueError(f"OMAC repeated-timeout input path missing: {label}")
        sha256 = str(record.get("sha256") or "")
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ValueError(f"OMAC repeated-timeout input hash invalid: {label}")
    if inputs["snapshot"]["sha256"] != remote_liveness.get("after_snapshot_sha256"):
        raise ValueError("OMAC repeated-timeout snapshot does not match liveness")
    if inputs["progress_audit"]["sha256"] != selected_progress_sha256:
        raise ValueError(
            "OMAC repeated-timeout progress audit does not match selection"
        )
    if inputs["availability_audit"]["sha256"] != selected_availability_sha256:
        raise ValueError(
            "OMAC repeated-timeout availability audit does not match selection"
        )

    return {
        key: value.get(key)
        for key in (
            "audit_version",
            "status",
            "generated_at",
            "inputs",
            "host",
            "controller_id",
            "controller_pid",
            "current_transfer_job_id",
            "current_transfer_pid",
            "configured_rsync_timeout_sec",
            "timeout_event_count",
            "timeout_attempts",
            "active_attempt_number",
            "active_attempt_started_at",
            "active_direct_rsync_pid",
            "attempts_completed",
            "max_attempts",
            "attempts_remaining",
            "retry_delay_sequence_sec",
            "estimated_active_runtime_sequence_sec",
            "system_sleep_event_observed_during_series",
            "guard_covers_full_timeout_series",
            "transport_localized_attempt_number",
            "transport_localization",
            "root_cause_status",
            "root_cause_not_distinguished_between",
            "diagnosis",
            "transfer_completion_verified",
            "operator_intervention_required_now",
            "safe_next_action",
            "remote_state_changed_by_audit",
            "candidate_audio_hours",
            "counted_hours",
            "final_accepted_hours",
        )
    }


def build_k2_sender_stall_summary(
    value: dict[str, Any],
    remote_liveness: dict[str, Any],
    repeated_timeouts: dict[str, Any],
) -> dict[str, Any]:
    if value.get("audit_version") != K2_SENDER_STALL_AUDIT_VERSION:
        raise ValueError("k2 sender-stall audit version mismatch")
    if (
        value.get("status")
        != "verified_k2_sender_idle_with_source_fd_at_eof_and_empty_tcp_queues"
    ):
        raise ValueError("k2 sender-stall audit status mismatch")
    require_zero_audit_hours(value, "k2 sender-stall audit")
    if value.get("transfer_completion_verified") is not False:
        raise ValueError("k2 sender-stall audit claims transfer completion")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError("k2 sender-stall audit requires operator intervention")
    if value.get("remote_state_changed_by_audit") is not False:
        raise ValueError("k2 sender-stall audit changed remote state")
    if (
        value.get("safe_next_action")
        != "continue_existing_transfer_without_parallel_launch"
    ):
        raise ValueError("k2 sender-stall safe action mismatch")
    if "omac" not in str(value.get("omac_host") or "").casefold():
        raise ValueError("k2 sender-stall OMAC host mismatch")
    if "khatra" not in str(value.get("k2_host") or "").casefold():
        raise ValueError("k2 sender-stall k2 host mismatch")

    for field in ("current_transfer_job_id", "current_transfer_pid"):
        if value.get(field) != remote_liveness.get(field):
            raise ValueError(f"k2 sender-stall liveness identity mismatch: {field}")
    attempts_completed = int(value.get("attempts_completed") or 0)
    active_attempt = int(value.get("active_attempt_number") or 0)
    max_attempts = int(value.get("max_attempts") or 0)
    attempts_remaining = int(value.get("attempts_remaining") or -1)
    liveness_attempts = int(remote_liveness.get("attempts_completed_after") or -1)
    if (
        attempts_completed != liveness_attempts + 1
        or active_attempt != attempts_completed + 1
        or max_attempts != int(remote_liveness.get("max_attempts") or 0)
        or attempts_remaining != max_attempts - attempts_completed
    ):
        raise ValueError("k2 sender-stall retry chronology differs from liveness")
    if (
        int(repeated_timeouts.get("attempts_completed") or -1) != liveness_attempts
        or int(repeated_timeouts.get("active_attempt_number") or -1)
        != liveness_attempts + 1
        or int(repeated_timeouts.get("timeout_event_count") or -1) != liveness_attempts
        or attempts_completed
        != int(repeated_timeouts.get("active_attempt_number") or -1)
    ):
        raise ValueError(
            "k2 sender-stall chronology differs from repeated-timeout audit"
        )

    for field in (
        "omac_receiver_rsync_pid",
        "omac_receiver_ssh_pid",
        "k2_sender_pid",
        "k2_sender_parent_sshd_pid",
    ):
        if int(value.get(field) or 0) <= 0:
            raise ValueError(f"k2 sender-stall process identity invalid: {field}")
    observation_interval = float(value.get("observation_interval_sec") or 0.0)
    source_size = int(value.get("source_file_size_bytes") or 0)
    source_offset = int(value.get("source_fd_offset_bytes") or -1)
    if (
        not 60 <= observation_interval <= 300
        or not str(value.get("source_file_path") or "").startswith(
            "/Volumes/T9/asr_work/"
        )
        or int(value.get("source_file_inode") or 0) <= 0
        or source_size <= 0
        or source_offset != source_size
        or value.get("source_fd_at_eof") is not True
        or value.get("source_fd_open_mode") != "read_only"
        or value.get("source_file_changed") is not False
        or float(value.get("sender_cpu_time_advance_sec") or 0.0) != 0.0
        or float(value.get("sender_parent_cpu_time_advance_sec") or 0.0) != 0.0
        or value.get("active_source_read_progress_observed") is not False
    ):
        raise ValueError("k2 sender-stall source-file evidence is inconsistent")
    if (
        value.get("sender_tcp_state") != "ESTABLISHED"
        or int(value.get("sender_tcp_receive_queue_bytes") or 0) != 0
        or int(value.get("sender_tcp_send_queue_bytes") or 0) != 0
        or not str(value.get("sender_tcp_local_endpoint") or "").startswith(
            "192.168.10.30."
        )
        or not str(value.get("sender_tcp_remote_endpoint") or "").startswith(
            "192.168.10.41."
        )
    ):
        raise ValueError("k2 sender-stall TCP evidence is inconsistent")
    if (
        value.get("localized_wait")
        != "k2_sender_idle_with_source_fd_positioned_at_eof_before_observed_tcp_queueing"
        or value.get("root_cause_status") != "not_identified"
        or value.get("root_cause_not_distinguished_between")
        != [
            "rsync_or_ssh_application_protocol_wait",
            "network_path_responsiveness",
            "omac_receiver_responsiveness",
        ]
    ):
        raise ValueError("k2 sender-stall diagnosis is not fail closed")

    inputs = value.get("inputs")
    expected_inputs = {"cross_host_binding", "before_probe", "after_probe"}
    if not isinstance(inputs, dict) or set(inputs) != expected_inputs:
        raise ValueError("k2 sender-stall inputs are incomplete")
    for label, record in inputs.items():
        if not isinstance(record, dict) or not str(record.get("path") or ""):
            raise ValueError(f"k2 sender-stall input path missing: {label}")
        sha256 = str(record.get("sha256") or "")
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ValueError(f"k2 sender-stall input hash invalid: {label}")

    summary = {
        key: value.get(key)
        for key in (
            "audit_version",
            "status",
            "generated_at",
            "inputs",
            "omac_host",
            "k2_host",
            "current_transfer_job_id",
            "current_transfer_pid",
            "active_attempt_number",
            "attempts_completed",
            "max_attempts",
            "attempts_remaining",
            "omac_receiver_rsync_pid",
            "omac_receiver_ssh_pid",
            "k2_sender_pid",
            "k2_sender_parent_sshd_pid",
            "observation_interval_sec",
            "sender_cpu_time_advance_sec",
            "sender_parent_cpu_time_advance_sec",
            "source_file_path",
            "source_file_inode",
            "source_file_size_bytes",
            "source_fd_offset_bytes",
            "source_fd_at_eof",
            "source_fd_open_mode",
            "source_file_changed",
            "sender_tcp_state",
            "sender_tcp_local_endpoint",
            "sender_tcp_remote_endpoint",
            "sender_tcp_receive_queue_bytes",
            "sender_tcp_send_queue_bytes",
            "active_source_read_progress_observed",
            "localized_wait",
            "root_cause_status",
            "root_cause_not_distinguished_between",
            "diagnosis",
            "transfer_completion_verified",
            "operator_intervention_required_now",
            "safe_next_action",
            "remote_state_changed_by_audit",
            "candidate_audio_hours",
            "counted_hours",
            "final_accepted_hours",
        )
    }
    summary["chronology_status"] = "one_retry_boundary_after_selected_remote_liveness"
    return summary


def build_omac_k2_cross_endpoint_stall_summary(
    value: dict[str, Any],
    k2_sender_stall: dict[str, Any],
    selected_sender_stall_sha256: str,
) -> dict[str, Any]:
    if value.get("audit_version") != OMAC_K2_CROSS_ENDPOINT_STALL_AUDIT_VERSION:
        raise ValueError("OMAC/k2 cross-endpoint audit version mismatch")
    if (
        value.get("status")
        != "verified_cross_endpoint_idle_with_stable_incomplete_partial"
    ):
        raise ValueError("OMAC/k2 cross-endpoint audit status mismatch")
    require_zero_audit_hours(value, "OMAC/k2 cross-endpoint audit")
    if value.get("transfer_completion_verified") is not False:
        raise ValueError("OMAC/k2 cross-endpoint audit claims transfer completion")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError("OMAC/k2 cross-endpoint audit requires operator intervention")
    if value.get("remote_state_changed_by_audit") is not False:
        raise ValueError("OMAC/k2 cross-endpoint audit changed remote state")
    if (
        value.get("safe_next_action")
        != "continue_existing_transfer_without_parallel_launch"
    ):
        raise ValueError("OMAC/k2 cross-endpoint safe action mismatch")
    if "omac" not in str(value.get("omac_host") or "").casefold():
        raise ValueError("OMAC/k2 cross-endpoint OMAC host mismatch")
    if "khatra" not in str(value.get("k2_host") or "").casefold():
        raise ValueError("OMAC/k2 cross-endpoint k2 host mismatch")

    identity_fields = (
        "omac_host",
        "k2_host",
        "current_transfer_job_id",
        "current_transfer_pid",
        "active_attempt_number",
        "attempts_completed",
        "max_attempts",
        "attempts_remaining",
        "omac_receiver_rsync_pid",
        "omac_receiver_ssh_pid",
        "k2_sender_pid",
        "k2_sender_parent_sshd_pid",
        "source_file_path",
        "source_file_inode",
        "source_file_size_bytes",
        "source_fd_offset_bytes",
    )
    for field in identity_fields:
        if value.get(field) != k2_sender_stall.get(field):
            raise ValueError(f"OMAC/k2 cross-endpoint sender binding mismatch: {field}")

    observation_interval = float(value.get("observation_interval_sec") or 0.0)
    source_size = int(value.get("source_file_size_bytes") or 0)
    source_offset = int(value.get("source_fd_offset_bytes") or -1)
    partial_size = int(value.get("destination_partial_size_bytes") or 0)
    partial_missing = int(value.get("destination_partial_missing_bytes") or -1)
    if (
        not 60 <= observation_interval <= 300
        or source_size <= 0
        or source_offset != source_size
        or value.get("source_fd_at_eof") is not True
        or value.get("source_file_changed") is not False
        or not 0 < partial_size < source_size
        or partial_missing != source_size - partial_size
        or value.get("destination_final_missing") is not True
        or value.get("destination_partial_changed") is not False
        or int(value.get("destination_partial_inode") or 0) <= 0
        or int(value.get("receiver_open_payload_regular_file_count", -1)) != 0
        or not str(value.get("destination_final_path") or "").startswith(
            "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/"
        )
        or not str(value.get("destination_partial_path") or "").startswith(
            "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/"
        )
    ):
        raise ValueError("OMAC/k2 cross-endpoint file evidence is inconsistent")
    for field in (
        "receiver_cpu_time_advance_sec",
        "receiver_ssh_cpu_time_advance_sec",
        "sender_cpu_time_advance_sec",
        "sender_parent_cpu_time_advance_sec",
    ):
        if float(value.get(field) or 0.0) != 0.0:
            raise ValueError("OMAC/k2 cross-endpoint process evidence is inconsistent")

    omac_local = str(value.get("omac_tcp_local_endpoint") or "")
    omac_remote = str(value.get("omac_tcp_remote_endpoint") or "")
    k2_local = str(value.get("k2_tcp_local_endpoint") or "")
    k2_remote = str(value.get("k2_tcp_remote_endpoint") or "")
    if (
        value.get("omac_tcp_state") != "ESTABLISHED"
        or value.get("k2_tcp_state") != "ESTABLISHED"
        or omac_local != k2_remote
        or omac_remote != k2_local
        or not omac_local.startswith("192.168.10.41:")
        or omac_remote != "192.168.10.30:22"
        or any(
            int(value.get(field) or 0) != 0
            for field in (
                "omac_tcp_receive_queue_bytes",
                "omac_tcp_send_queue_bytes",
                "k2_tcp_receive_queue_bytes",
                "k2_tcp_send_queue_bytes",
            )
        )
    ):
        raise ValueError("OMAC/k2 cross-endpoint TCP evidence is inconsistent")
    if (
        value.get("active_cross_endpoint_progress_observed") is not False
        or value.get("localized_wait")
        != "cross_endpoint_idle_after_source_fd_eof_with_stable_incomplete_partial"
        or value.get("root_cause_status") != "not_identified"
        or value.get("root_cause_not_distinguished_between")
        != [
            "rsync_or_ssh_application_protocol_wait",
            "network_path_responsiveness_below_observed_queueing",
            "filesystem_or_process_state_not_visible_to_bounded_samples",
        ]
    ):
        raise ValueError("OMAC/k2 cross-endpoint diagnosis is not fail closed")

    inputs = value.get("inputs")
    expected_inputs = {"k2_sender_stall_audit", "before_probe", "after_probe"}
    if not isinstance(inputs, dict) or set(inputs) != expected_inputs:
        raise ValueError("OMAC/k2 cross-endpoint inputs are incomplete")
    for label, record in inputs.items():
        if not isinstance(record, dict) or not str(record.get("path") or ""):
            raise ValueError(f"OMAC/k2 cross-endpoint input path missing: {label}")
        sha256 = str(record.get("sha256") or "")
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ValueError(f"OMAC/k2 cross-endpoint input hash invalid: {label}")
    if inputs["k2_sender_stall_audit"]["sha256"] != selected_sender_stall_sha256:
        raise ValueError("OMAC/k2 cross-endpoint sender audit does not match selection")

    summary_keys = (
        "audit_version",
        "status",
        "generated_at",
        "inputs",
        *identity_fields,
        "observation_interval_sec",
        "receiver_cpu_time_advance_sec",
        "receiver_ssh_cpu_time_advance_sec",
        "sender_cpu_time_advance_sec",
        "sender_parent_cpu_time_advance_sec",
        "source_fd_at_eof",
        "source_file_changed",
        "destination_final_path",
        "destination_final_missing",
        "destination_partial_path",
        "destination_partial_inode",
        "destination_partial_size_bytes",
        "destination_partial_missing_bytes",
        "destination_partial_changed",
        "receiver_open_payload_regular_file_count",
        "omac_tcp_state",
        "omac_tcp_local_endpoint",
        "omac_tcp_remote_endpoint",
        "omac_tcp_receive_queue_bytes",
        "omac_tcp_send_queue_bytes",
        "k2_tcp_state",
        "k2_tcp_local_endpoint",
        "k2_tcp_remote_endpoint",
        "k2_tcp_receive_queue_bytes",
        "k2_tcp_send_queue_bytes",
        "active_cross_endpoint_progress_observed",
        "localized_wait",
        "root_cause_status",
        "root_cause_not_distinguished_between",
        "diagnosis",
        "transfer_completion_verified",
        "operator_intervention_required_now",
        "safe_next_action",
        "remote_state_changed_by_audit",
        "candidate_audio_hours",
        "counted_hours",
        "final_accepted_hours",
    )
    summary = {key: value.get(key) for key in summary_keys}
    summary["chronology_status"] = "same_attempt_as_k2_sender_stall"
    return summary


def build_remote_rollover_summary(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("audit_version") != REMOTE_ROLLOVER_AUDIT_VERSION:
        raise ValueError("remote rollover audit version mismatch")
    if value.get("status") != "verified_serialized_transfer_rollover":
        raise ValueError("remote rollover audit status is not verified")
    require_zero_audit_hours(value, "remote rollover audit")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError("remote rollover audit requires operator intervention")
    if value.get("transfer_completion_verified") is not False:
        raise ValueError(
            "remote rollover audit unexpectedly claims transfer completion"
        )
    if value.get("safe_next_action") != "continue_observation_without_parallel_launch":
        raise ValueError("remote rollover audit safe action changed")
    if (
        value.get("rollover_serialization_status")
        != "one_terminal_predecessor_one_live_replacement"
    ):
        raise ValueError("remote rollover audit serialization status changed")
    if (
        value.get("dependent_chain_status")
        != "stable_live_waiting_with_recent_heartbeats"
    ):
        raise ValueError("remote rollover dependent chain is not stable")

    before_sha256 = str(value.get("before_snapshot_sha256") or "")
    after_sha256 = str(value.get("after_snapshot_sha256") or "")
    if (
        len(before_sha256) != 64
        or len(after_sha256) != 64
        or before_sha256 == after_sha256
    ):
        raise ValueError("remote rollover snapshot SHA-256 window is invalid")
    if float(value.get("observation_interval_sec") or 0.0) <= 0.0:
        raise ValueError("remote rollover observation interval is invalid")

    controller_id = str(value.get("controller_id") or "")
    controller_pid = int(value.get("controller_pid") or 0)
    previous_job_id = str(value.get("previous_transfer_job_id") or "")
    previous_pid = int(value.get("previous_transfer_pid") or 0)
    replacement_job_id = str(value.get("replacement_transfer_job_id") or "")
    replacement_pid = int(value.get("replacement_transfer_pid") or 0)
    if not controller_id or min(controller_pid, previous_pid, replacement_pid) <= 0:
        raise ValueError("remote rollover process identity is invalid")
    if (
        not previous_job_id
        or not replacement_job_id
        or previous_job_id == replacement_job_id
    ):
        raise ValueError("remote rollover transfer identity is invalid")

    previous_attempts = int(value.get("previous_transfer_attempts_completed") or 0)
    previous_max_attempts = int(value.get("previous_transfer_max_attempts") or 0)
    if value.get("previous_transfer_status") != "failed":
        raise ValueError("remote rollover predecessor is not failed")
    if previous_max_attempts <= 0 or previous_attempts != previous_max_attempts:
        raise ValueError("remote rollover predecessor retry budget is not exhausted")
    if int(value.get("previous_transfer_exit_code") or 0) == 0:
        raise ValueError("remote rollover predecessor exit code is not failed")

    replacement_attempts = int(
        value.get("replacement_transfer_attempts_completed") or 0
    )
    replacement_max_attempts = int(value.get("replacement_transfer_max_attempts") or 0)
    replacement_remaining = int(
        value.get("replacement_transfer_attempts_remaining") or 0
    )
    if value.get("replacement_transfer_status") != "running":
        raise ValueError("remote rollover replacement is not running")
    if (
        replacement_attempts < 0
        or replacement_max_attempts <= 0
        or replacement_attempts >= replacement_max_attempts
        or replacement_max_attempts - replacement_attempts != replacement_remaining
    ):
        raise ValueError("remote rollover replacement retry budget is invalid")

    manifest_sha256 = str(value.get("transfer_manifest_sha256") or "")
    if len(manifest_sha256) != 64:
        raise ValueError("remote rollover transfer manifest SHA-256 is invalid")
    direct_rsync_pids = [
        int(pid) for pid in value.get("active_direct_rsync_child_pids") or []
    ]
    direct_rsync_count = int(value.get("active_direct_rsync_child_count") or 0)
    if (
        direct_rsync_count <= 0
        or direct_rsync_count != len(direct_rsync_pids)
        or any(pid <= 0 for pid in direct_rsync_pids)
        or len(direct_rsync_pids) != len(set(direct_rsync_pids))
    ):
        raise ValueError("remote rollover direct rsync child set is invalid")
    stale = sorted(value.get("stale_superseded_running_records") or [])
    stale_count = value.get("stale_superseded_running_record_count")
    if not isinstance(stale_count, int) or stale_count != len(stale):
        raise ValueError("remote rollover stale-record count is inconsistent")
    dependent_count = int(value.get("dependent_job_count") or 0)
    if dependent_count <= 0:
        raise ValueError("remote rollover has no dependent jobs")

    return {
        "status": "verified_serialized_transfer_rollover_not_complete",
        "rollover_audit_version": value["audit_version"],
        "snapshot_host": value.get("snapshot_host"),
        "before_snapshot_sha256": before_sha256,
        "after_snapshot_sha256": after_sha256,
        "before_captured_at": value.get("before_captured_at"),
        "after_captured_at": value.get("after_captured_at"),
        "observation_interval_sec": value.get("observation_interval_sec"),
        "controller_id": controller_id,
        "controller_pid": controller_pid,
        "controller_phase": value.get("controller_phase"),
        "previous_transfer_job_id": previous_job_id,
        "previous_transfer_pid": previous_pid,
        "previous_transfer_status": "failed",
        "previous_transfer_attempts_completed": previous_attempts,
        "previous_transfer_max_attempts": previous_max_attempts,
        "previous_transfer_exit_code": value.get("previous_transfer_exit_code"),
        "current_transfer_job_id": replacement_job_id,
        "current_transfer_pid": replacement_pid,
        "current_transfer_status": "running",
        "attempts_completed_after": replacement_attempts,
        "max_attempts": replacement_max_attempts,
        "attempts_remaining_after": replacement_remaining,
        "transfer_manifest_sha256": manifest_sha256,
        "active_direct_rsync_child_count": direct_rsync_count,
        "active_direct_rsync_child_pids": direct_rsync_pids,
        "stale_superseded_running_record_count": len(stale),
        "stale_superseded_running_records": stale,
        "dependent_job_count": dependent_count,
        "dependent_chain_status": value.get("dependent_chain_status"),
        "rollover_serialization_status": value.get("rollover_serialization_status"),
        "full_transfer_completion_verified": False,
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_observation_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_remote_phase_rollover_summary(
    phase_transition: dict[str, Any],
    rollover: dict[str, Any],
) -> dict[str, Any]:
    if (
        phase_transition.get("status")
        != "verified_serialized_transfer_phase_transition_not_complete"
        or phase_transition.get("full_transfer_completion_verified") is not False
    ):
        raise ValueError("remote phase-rollover prior phase transition is invalid")
    if (
        rollover.get("status") != "verified_serialized_transfer_rollover_not_complete"
        or rollover.get("full_transfer_completion_verified") is not False
    ):
        raise ValueError("remote phase-rollover audit is invalid")
    for value, label in (
        (phase_transition, "remote phase transition"),
        (rollover, "remote rollover"),
    ):
        require_zero_audit_hours(value, label)

    if rollover.get("before_snapshot_sha256") != phase_transition.get(
        "after_snapshot_sha256"
    ):
        raise ValueError("remote rollover does not chain from phase transition")
    if (
        rollover.get("controller_id") != phase_transition.get("controller_id")
        or int(rollover.get("controller_pid") or 0)
        != int(phase_transition.get("controller_pid") or 0)
        or rollover.get("controller_phase") != phase_transition.get("current_phase")
    ):
        raise ValueError("remote phase-rollover controller identity is inconsistent")
    if (
        rollover.get("previous_transfer_job_id")
        != phase_transition.get("current_transfer_job_id")
        or int(rollover.get("previous_transfer_pid") or 0)
        != int(phase_transition.get("current_transfer_pid") or 0)
        or int(rollover.get("previous_transfer_max_attempts") or 0)
        != int(phase_transition.get("max_attempts") or 0)
        or int(rollover.get("previous_transfer_attempts_completed") or 0)
        <= int(phase_transition.get("attempts_completed_after") or 0)
        or rollover.get("transfer_manifest_sha256")
        != phase_transition.get("transfer_manifest_sha256")
    ):
        raise ValueError("remote phase-rollover predecessor evidence is inconsistent")
    if rollover.get("stale_superseded_running_records") != phase_transition.get(
        "stale_superseded_running_records"
    ) or int(rollover.get("dependent_job_count") or 0) != int(
        phase_transition.get("dependent_job_count") or 0
    ):
        raise ValueError("remote phase-rollover dependent evidence is inconsistent")

    return {
        "status": (
            "verified_serialized_transfer_phase_transition_with_rollover_not_complete"
        ),
        "phase_transition_audit_version": phase_transition[
            "phase_transition_audit_version"
        ],
        "rollover_audit_version": rollover["rollover_audit_version"],
        "snapshot_host": rollover.get("snapshot_host"),
        "before_snapshot": phase_transition.get("before_snapshot"),
        "before_snapshot_sha256": phase_transition.get("before_snapshot_sha256"),
        "phase_transition_after_snapshot": phase_transition.get("after_snapshot"),
        "phase_transition_after_snapshot_sha256": phase_transition.get(
            "after_snapshot_sha256"
        ),
        "after_snapshot_sha256": rollover.get("after_snapshot_sha256"),
        "before_captured_at": phase_transition.get("before_captured_at"),
        "phase_transition_captured_at": phase_transition.get("after_captured_at"),
        "after_captured_at": rollover.get("after_captured_at"),
        "phase_transition_observation_interval_sec": phase_transition.get(
            "observation_interval_sec"
        ),
        "rollover_observation_interval_sec": rollover.get("observation_interval_sec"),
        "controller_id": phase_transition.get("controller_id"),
        "controller_pid": phase_transition.get("controller_pid"),
        "before_phase": phase_transition.get("before_phase"),
        "current_phase": phase_transition.get("current_phase"),
        "previous_transfer_job_id": phase_transition.get("previous_transfer_job_id"),
        "previous_transfer_pid": phase_transition.get("previous_transfer_pid"),
        "previous_transfer_status": "complete",
        "previous_transfer_attempts_completed": phase_transition.get(
            "previous_transfer_attempts_completed"
        ),
        "previous_transfer_verification_differences": 0,
        "previous_transfer_manifest_sha256": phase_transition.get(
            "previous_transfer_manifest_sha256"
        ),
        "rolled_transfer_job_id": rollover.get("previous_transfer_job_id"),
        "rolled_transfer_pid": rollover.get("previous_transfer_pid"),
        "rolled_transfer_status": "failed",
        "rolled_transfer_attempts_completed": rollover.get(
            "previous_transfer_attempts_completed"
        ),
        "rolled_transfer_max_attempts": rollover.get("previous_transfer_max_attempts"),
        "rolled_transfer_exit_code": rollover.get("previous_transfer_exit_code"),
        "current_transfer_job_id": rollover.get("current_transfer_job_id"),
        "current_transfer_pid": rollover.get("current_transfer_pid"),
        "current_transfer_status": "running",
        "attempts_completed_after": rollover.get("attempts_completed_after"),
        "max_attempts": rollover.get("max_attempts"),
        "attempts_remaining_after": rollover.get("attempts_remaining_after"),
        "transfer_manifest_sha256": rollover.get("transfer_manifest_sha256"),
        "active_direct_rsync_child_count": rollover.get(
            "active_direct_rsync_child_count"
        ),
        "active_direct_rsync_child_pids": rollover.get(
            "active_direct_rsync_child_pids"
        ),
        "stale_superseded_running_record_count": rollover.get(
            "stale_superseded_running_record_count"
        ),
        "stale_superseded_running_records": rollover.get(
            "stale_superseded_running_records"
        ),
        "dependent_job_count": rollover.get("dependent_job_count"),
        "dependent_chain_status": rollover.get("dependent_chain_status"),
        "phase_transition_serialization_status": phase_transition.get(
            "phase_transition_serialization_status"
        ),
        "rollover_serialization_status": rollover.get("rollover_serialization_status"),
        "chronology_status": "v1_complete_then_v2_retry_rollover",
        "full_transfer_completion_verified": False,
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_observation_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_remote_phase_transition_summary(
    value: dict[str, Any],
    prior_liveness: dict[str, Any],
    prior_cross_endpoint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if value.get("audit_version") != REMOTE_PHASE_TRANSITION_AUDIT_VERSION:
        raise ValueError("remote phase-transition audit version mismatch")
    if value.get("status") != "verified_serialized_transfer_phase_transition":
        raise ValueError("remote phase-transition audit status is not verified")
    require_zero_audit_hours(value, "remote phase-transition audit")
    if value.get("full_transfer_completion_verified") is not False:
        raise ValueError("remote phase-transition audit claims full completion")
    if value.get("operator_intervention_required_now") is not False:
        raise ValueError("remote phase-transition audit requires operator intervention")
    if value.get("safe_next_action") != "continue_observation_without_parallel_launch":
        raise ValueError("remote phase-transition safe action changed")
    if (
        value.get("phase_transition_serialization_status")
        != "one_verified_predecessor_one_live_next_phase_worker"
    ):
        raise ValueError("remote phase-transition serialization status changed")
    if (
        value.get("dependent_chain_status")
        != "stable_live_waiting_with_recent_heartbeats"
    ):
        raise ValueError("remote phase-transition dependent chain is not stable")

    before_sha256 = str(value.get("before_snapshot_sha256") or "")
    after_sha256 = str(value.get("after_snapshot_sha256") or "")
    before_path = str(value.get("before_snapshot") or "")
    after_path = str(value.get("after_snapshot") or "")
    if (
        not before_path
        or not after_path
        or before_path == after_path
        or len(before_sha256) != 64
        or len(after_sha256) != 64
        or before_sha256 == after_sha256
        or float(value.get("observation_interval_sec") or 0.0) <= 0.0
    ):
        raise ValueError("remote phase-transition snapshot window is invalid")
    prior_continuity = prior_liveness.get("latest_same_attempt_continuity") or {}
    prior_snapshot_sha256 = str(
        prior_continuity.get("after_snapshot_sha256")
        or prior_liveness.get("after_snapshot_sha256")
        or ""
    )
    if before_sha256 != prior_snapshot_sha256:
        raise ValueError(
            "remote phase-transition does not chain from selected liveness"
        )

    controller_id = str(value.get("controller_id") or "")
    controller_pid = int(value.get("controller_pid") or 0)
    if (
        not controller_id
        or controller_pid <= 0
        or controller_id != prior_liveness.get("controller_id")
        or controller_pid != int(prior_liveness.get("controller_pid") or 0)
    ):
        raise ValueError("remote phase-transition controller identity mismatch")
    before_phase = str(value.get("before_phase") or "")
    after_phase = str(value.get("after_phase") or "")
    if not before_phase or not after_phase or before_phase == after_phase:
        raise ValueError("remote phase-transition phases are invalid")

    previous_job_id = str(value.get("previous_transfer_job_id") or "")
    previous_pid = int(value.get("previous_transfer_pid") or 0)
    previous_attempts = int(value.get("previous_transfer_attempts_completed") or 0)
    prior_attempts = int(prior_liveness.get("attempts_completed_after") or 0)
    previous_verification = value.get("previous_transfer_verification_differences")
    if (
        value.get("previous_transfer_status") != "complete"
        or previous_verification is None
        or int(previous_verification) != 0
        or previous_job_id != prior_liveness.get("current_transfer_job_id")
        or previous_pid != int(prior_liveness.get("current_transfer_pid") or 0)
        or previous_attempts <= prior_attempts
    ):
        raise ValueError("remote phase-transition predecessor evidence is inconsistent")
    if prior_cross_endpoint is not None and (
        previous_job_id != prior_cross_endpoint.get("current_transfer_job_id")
        or previous_pid != int(prior_cross_endpoint.get("current_transfer_pid") or 0)
        or previous_attempts
        < int(prior_cross_endpoint.get("active_attempt_number") or 0)
    ):
        raise ValueError(
            "remote phase-transition does not follow cross-endpoint evidence"
        )

    current_job_id = str(value.get("replacement_transfer_job_id") or "")
    current_pid = int(value.get("replacement_transfer_pid") or 0)
    attempts = int(value.get("replacement_transfer_attempts_completed") or 0)
    maximum = int(value.get("replacement_transfer_max_attempts") or 0)
    remaining = int(value.get("replacement_transfer_attempts_remaining") or -1)
    if (
        value.get("replacement_transfer_status") != "running"
        or not current_job_id
        or current_job_id == previous_job_id
        or current_pid <= 0
        or current_pid == previous_pid
        or attempts < 0
        or maximum <= 0
        or attempts >= maximum
        or remaining != maximum - attempts
    ):
        raise ValueError("remote phase-transition replacement evidence is inconsistent")

    previous_manifest = str(value.get("previous_manifest_sha256") or "")
    current_manifest = str(value.get("replacement_manifest_sha256") or "")
    if (
        len(previous_manifest) != 64
        or len(current_manifest) != 64
        or previous_manifest == current_manifest
    ):
        raise ValueError("remote phase-transition manifest identities are invalid")
    direct_rsync_pids = [
        int(pid) for pid in value.get("active_direct_rsync_child_pids") or []
    ]
    direct_rsync_count = int(value.get("active_direct_rsync_child_count") or 0)
    if (
        direct_rsync_count <= 0
        or direct_rsync_count != len(direct_rsync_pids)
        or any(pid <= 0 for pid in direct_rsync_pids)
        or len(direct_rsync_pids) != len(set(direct_rsync_pids))
    ):
        raise ValueError("remote phase-transition direct rsync child set is invalid")
    stale = sorted(value.get("stale_superseded_running_records") or [])
    stale_count = value.get("stale_superseded_running_record_count")
    if not isinstance(stale_count, int) or stale_count != len(stale):
        raise ValueError("remote phase-transition stale-record count is inconsistent")
    dependent_count = int(value.get("dependent_job_count") or 0)
    if dependent_count <= 0:
        raise ValueError("remote phase-transition has no dependent jobs")

    return {
        "status": "verified_serialized_transfer_phase_transition_not_complete",
        "phase_transition_audit_version": value["audit_version"],
        "snapshot_host": value.get("snapshot_host"),
        "before_snapshot": before_path,
        "before_snapshot_sha256": before_sha256,
        "after_snapshot": after_path,
        "after_snapshot_sha256": after_sha256,
        "before_captured_at": value.get("before_captured_at"),
        "after_captured_at": value.get("after_captured_at"),
        "observation_interval_sec": value.get("observation_interval_sec"),
        "controller_id": controller_id,
        "controller_pid": controller_pid,
        "before_phase": before_phase,
        "current_phase": after_phase,
        "previous_transfer_job_id": previous_job_id,
        "previous_transfer_pid": previous_pid,
        "previous_transfer_status": "complete",
        "previous_transfer_attempts_completed": previous_attempts,
        "previous_transfer_verification_differences": 0,
        "previous_transfer_manifest_sha256": previous_manifest,
        "current_transfer_job_id": current_job_id,
        "current_transfer_pid": current_pid,
        "current_transfer_status": "running",
        "attempts_completed_after": attempts,
        "max_attempts": maximum,
        "attempts_remaining_after": remaining,
        "transfer_manifest_sha256": current_manifest,
        "active_direct_rsync_child_count": direct_rsync_count,
        "active_direct_rsync_child_pids": direct_rsync_pids,
        "stale_superseded_running_record_count": len(stale),
        "stale_superseded_running_records": stale,
        "dependent_job_count": dependent_count,
        "dependent_chain_status": value.get("dependent_chain_status"),
        "phase_transition_serialization_status": value.get(
            "phase_transition_serialization_status"
        ),
        "chronology_status": "after_selected_v1_liveness_and_transport_diagnosis",
        "full_transfer_completion_verified": False,
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_observation_without_parallel_launch",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_remote_completion_summary(
    value: dict[str, Any],
    prior_phase_transition: dict[str, Any],
) -> dict[str, Any]:
    if (
        prior_phase_transition.get("status")
        not in {
            "verified_serialized_transfer_phase_transition_not_complete",
            "verified_serialized_transfer_phase_transition_with_rollover_not_complete",
        }
        or prior_phase_transition.get("full_transfer_completion_verified") is not False
    ):
        raise ValueError("remote completion prior phase transition is invalid")
    if value.get("audit_version") != REMOTE_COMPLETION_AUDIT_VERSION:
        raise ValueError("remote completion audit version mismatch")
    if value.get("status") != "verified_serialized_transfer_completion":
        raise ValueError("remote completion audit status is not verified")
    require_zero_audit_hours(value, "remote completion audit")
    if value.get("full_transfer_completion_verified") is not True:
        raise ValueError("remote completion audit does not verify full transfer")

    before_path = str(value.get("before_snapshot") or "")
    after_path = str(value.get("after_snapshot") or "")
    before_sha256 = str(value.get("before_snapshot_sha256") or "")
    after_sha256 = str(value.get("after_snapshot_sha256") or "")
    if (
        not before_path
        or not after_path
        or before_path == after_path
        or len(before_sha256) != 64
        or len(after_sha256) != 64
        or before_sha256 == after_sha256
        or float(value.get("observation_interval_sec") or 0.0) <= 0.0
    ):
        raise ValueError("remote completion snapshot window is invalid")
    if before_sha256 != prior_phase_transition.get("after_snapshot_sha256"):
        raise ValueError("remote completion does not chain from phase transition")

    controller_id = str(value.get("controller_id") or "")
    controller_pid = int(value.get("controller_pid") or 0)
    if (
        not controller_id
        or controller_pid <= 0
        or controller_id != prior_phase_transition.get("controller_id")
        or controller_pid != int(prior_phase_transition.get("controller_pid") or 0)
        or value.get("controller_status") != "complete"
        or value.get("controller_phase") != "complete"
    ):
        raise ValueError("remote completion controller evidence is inconsistent")

    first_job_id = str(value.get("first_transfer_job_id") or "")
    first_manifest = str(value.get("first_transfer_manifest_sha256") or "")
    final_job_id = str(value.get("final_transfer_job_id") or "")
    final_pid = int(value.get("final_transfer_pid") or 0)
    final_attempts = int(value.get("final_transfer_attempts_completed") or 0)
    final_max_attempts = int(value.get("final_transfer_max_attempts") or 0)
    final_manifest = str(value.get("final_transfer_manifest_sha256") or "")
    if (
        not first_job_id
        or first_job_id != prior_phase_transition.get("previous_transfer_job_id")
        or value.get("first_transfer_verification_differences") != 0
        or len(first_manifest) != 64
        or first_manifest
        != prior_phase_transition.get("previous_transfer_manifest_sha256")
    ):
        raise ValueError("remote completion first-tranche evidence is inconsistent")
    prior_attempts = int(prior_phase_transition.get("attempts_completed_after") or 0)
    prior_max_attempts = int(prior_phase_transition.get("max_attempts") or 0)
    if (
        not final_job_id
        or final_job_id != prior_phase_transition.get("current_transfer_job_id")
        or final_pid <= 0
        or final_pid != int(prior_phase_transition.get("current_transfer_pid") or 0)
        or final_attempts < prior_attempts
        or final_max_attempts <= 0
        or final_max_attempts != prior_max_attempts
        or final_attempts > final_max_attempts
        or value.get("final_transfer_verification_differences") != 0
        or len(final_manifest) != 64
        or final_manifest != prior_phase_transition.get("transfer_manifest_sha256")
        or final_manifest == first_manifest
    ):
        raise ValueError("remote completion final-tranche evidence is inconsistent")
    if (
        value.get("live_transfer_worker_count_after") != 0
        or value.get("live_final_rsync_child_count_after") != 0
    ):
        raise ValueError("remote completion still has a live transfer process")

    stale = sorted(value.get("stale_superseded_running_records") or [])
    stale_count = value.get("stale_superseded_running_record_count")
    prior_stale = sorted(
        prior_phase_transition.get("stale_superseded_running_records") or []
    )
    if (
        not isinstance(stale_count, int)
        or stale_count != len(stale)
        or stale != prior_stale
    ):
        raise ValueError("remote completion stale-record evidence is inconsistent")

    dependent_statuses = value.get("dependent_statuses")
    dependent_count = int(value.get("dependent_job_count") or 0)
    allowed_dependent_statuses = {
        "waiting",
        "running",
        "complete",
        "failed",
        "interrupted",
    }
    if (
        not isinstance(dependent_statuses, dict)
        or dependent_count <= 0
        or dependent_count != len(dependent_statuses)
        or any(
            status not in allowed_dependent_statuses
            for status in dependent_statuses.values()
        )
    ):
        raise ValueError("remote completion dependent status evidence is invalid")
    failed_dependents = sorted(
        job_id
        for job_id, status in dependent_statuses.items()
        if status in {"failed", "interrupted"}
    )
    if sorted(value.get("failed_or_interrupted_dependents") or []) != failed_dependents:
        raise ValueError("remote completion failed-dependent evidence is inconsistent")
    expected_intervention = bool(failed_dependents)
    expected_safe_action = (
        "inspect_existing_serialized_downstream_failure"
        if expected_intervention
        else "continue_existing_serialized_downstream_chain"
    )
    if (
        value.get("operator_intervention_required_now") is not expected_intervention
        or value.get("safe_next_action") != expected_safe_action
    ):
        raise ValueError("remote completion downstream action is inconsistent")
    dependent_chain_status = str(value.get("dependent_chain_status") or "")
    valid_chain_statuses = {
        "existing_serialized_downstream_chain_failed",
        "waiting_for_controller_poll",
        "existing_serialized_downstream_chain_released",
    }
    if dependent_chain_status not in valid_chain_statuses or (
        expected_intervention
        != (dependent_chain_status == "existing_serialized_downstream_chain_failed")
    ):
        raise ValueError("remote completion downstream chain status is inconsistent")

    return {
        "status": "verified_serialized_transfer_completion",
        "completion_audit_version": value["audit_version"],
        "snapshot_host": value.get("snapshot_host"),
        "before_snapshot": before_path,
        "before_snapshot_sha256": before_sha256,
        "after_snapshot": after_path,
        "after_snapshot_sha256": after_sha256,
        "before_captured_at": value.get("before_captured_at"),
        "after_captured_at": value.get("after_captured_at"),
        "observation_interval_sec": value.get("observation_interval_sec"),
        "controller_id": controller_id,
        "controller_pid": controller_pid,
        "controller_status": "complete",
        "controller_phase": "complete",
        "first_transfer_job_id": first_job_id,
        "first_transfer_manifest_sha256": first_manifest,
        "first_transfer_verification_differences": 0,
        "final_transfer_job_id": final_job_id,
        "final_transfer_pid": final_pid,
        "final_transfer_attempts_completed": final_attempts,
        "final_transfer_max_attempts": final_max_attempts,
        "final_transfer_manifest_sha256": final_manifest,
        "final_transfer_verification_differences": 0,
        "stale_superseded_running_record_count": stale_count,
        "stale_superseded_running_records": stale,
        "live_transfer_worker_count_after": 0,
        "live_final_rsync_child_count_after": 0,
        "dependent_job_count": dependent_count,
        "dependent_statuses": dependent_statuses,
        "failed_or_interrupted_dependents": failed_dependents,
        "dependent_chain_status": dependent_chain_status,
        "full_transfer_completion_verified": True,
        "transfer_completion_verified": True,
        "operator_intervention_required_now": expected_intervention,
        "safe_next_action": expected_safe_action,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_omac_transfer_resume_summary(
    value: dict[str, Any],
    transfers: list[dict[str, Any]],
    remote_jobs: list[dict[str, Any]],
) -> dict[str, Any]:
    if value.get("audit_version") != OMAC_TRANSFER_RESUME_AUDIT_VERSION:
        raise ValueError("OMAC transfer resume audit version mismatch")
    if value.get("status") != "verified_omac_v2_resume_live":
        raise ValueError("OMAC transfer resume audit is not verified live")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if float(value.get(field) or 0.0) != 0.0:
            raise ValueError("OMAC transfer resume audit must remain zero-hour")
    if (
        value.get("transfer_completion_status") != "in_progress_not_verified_complete"
        or value.get("operator_intervention_required_now") is not False
        or value.get("safe_next_action")
        != "continue_bounded_transfer_and_recapture_liveness"
    ):
        raise ValueError("OMAC transfer resume audit has an invalid operational state")
    if (
        value.get("live_transfer_worker_count") != 1
        or value.get("stale_running_transfer_record_count") != 0
    ):
        raise ValueError("OMAC transfer resume audit is not serialized and reconciled")
    record_activity_stale = value.get("current_transfer_record_activity_stale")
    activity_evidence = value.get("current_transfer_activity_evidence")
    if not isinstance(record_activity_stale, bool):
        raise ValueError("OMAC transfer resume record activity classification is missing")
    expected_activity_evidence = (
        "live_recorded_rsync_process"
        if record_activity_stale
        else "recent_job_or_log_and_live_recorded_rsync_process"
    )
    if activity_evidence != expected_activity_evidence:
        raise ValueError("OMAC transfer resume activity evidence is inconsistent")
    active_rsync_state = str(value.get("active_rsync_state") or "")
    if not active_rsync_state or active_rsync_state.upper().startswith("Z"):
        raise ValueError("OMAC transfer resume rsync process state is invalid")

    current_job_id = str(value.get("current_transfer_job_id") or "")
    current_matches = [job for job in transfers if job.get("job_id") == current_job_id]
    if len(current_matches) != 1:
        raise ValueError("OMAC transfer resume job is missing or duplicated")
    current = current_matches[0]
    expected_transfer_fields = {
        "status": "running",
        "pid": value.get("current_transfer_pid"),
        "active_rsync_pid": value.get("active_rsync_pid"),
        "bandwidth_limit_kib": value.get("bandwidth_limit_kib"),
        "transfer_manifest_sha256": value.get("v2_manifest_sha256"),
        "attempts_completed": value.get("current_transfer_attempts_completed"),
        "max_attempts": value.get("current_transfer_max_attempts"),
    }
    for field, expected in expected_transfer_fields.items():
        if current.get(field) != expected:
            raise ValueError(f"OMAC transfer resume {field} does not match transfer job")
    if int(value.get("current_transfer_attempts_remaining") or -1) != int(
        current.get("max_attempts") or 0
    ) - int(current.get("attempts_completed") or 0):
        raise ValueError("OMAC transfer resume retry budget is inconsistent")

    controller_id = str(value.get("controller_id") or "")
    controller_matches = [
        job for job in remote_jobs if job.get("controller_id") == controller_id
    ]
    if len(controller_matches) != 1:
        raise ValueError("OMAC transfer resume controller is missing or duplicated")
    controller = controller_matches[0]
    if not (
        controller.get("status") in {"launching", "running", "waiting"}
        and controller.get("phase") == "v2"
        and controller.get("pid") == value.get("controller_pid")
        and controller.get("active_transfer_pid") == value.get("current_transfer_pid")
        and Path(str(controller.get("current_job") or "")).stem == current_job_id
    ):
        raise ValueError("OMAC transfer resume controller does not match current job")
    for required_id in (
        "reconciled_predecessor_job_id",
        "verified_complete_v1_job_id",
    ):
        if not str(value.get(required_id) or ""):
            raise ValueError(f"OMAC transfer resume audit is missing {required_id}")

    return {
        "status": "verified_omac_v2_resume_live_not_complete",
        "audit_version": value["audit_version"],
        "snapshot": value.get("snapshot"),
        "snapshot_sha256": value.get("snapshot_sha256"),
        "snapshot_captured_at": value.get("snapshot_captured_at"),
        "snapshot_host": value.get("snapshot_host"),
        "controller_id": controller_id,
        "controller_pid": value.get("controller_pid"),
        "controller_updated_age_sec": value.get("controller_updated_age_sec"),
        "current_phase": "v2",
        "current_transfer_job_id": current_job_id,
        "current_transfer_pid": value.get("current_transfer_pid"),
        "current_transfer_status": "running",
        "current_transfer_activity_age_sec": value.get(
            "current_transfer_activity_age_sec"
        ),
        "current_transfer_record_activity_stale": record_activity_stale,
        "current_transfer_activity_evidence": activity_evidence,
        "current_transfer_attempts_completed": value.get(
            "current_transfer_attempts_completed"
        ),
        "current_transfer_max_attempts": value.get("current_transfer_max_attempts"),
        "current_transfer_attempts_remaining": value.get(
            "current_transfer_attempts_remaining"
        ),
        "active_rsync_pid": value.get("active_rsync_pid"),
        "active_rsync_state": active_rsync_state,
        "active_rsync_elapsed": value.get("active_rsync_elapsed"),
        "bandwidth_limit_kib": value.get("bandwidth_limit_kib"),
        "transfer_manifest_sha256": value.get("v2_manifest_sha256"),
        "verified_complete_v1_job_id": value.get("verified_complete_v1_job_id"),
        "verified_complete_v1_manifest_sha256": value.get("v1_manifest_sha256"),
        "reconciled_predecessor_job_id": value.get("reconciled_predecessor_job_id"),
        "live_transfer_worker_count": 1,
        "stale_running_transfer_record_count": 0,
        "full_transfer_completion_verified": False,
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": value.get("safe_next_action"),
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_omac_downstream_relaunch_summary(
    audit: dict[str, Any],
    deployment: dict[str, Any],
    local_readiness: dict[str, Any] | None,
    remote_jobs: list[dict[str, Any]],
) -> dict[str, Any]:
    if local_readiness is None:
        raise ValueError("OMAC downstream relaunch requires local guard readiness")
    if audit.get("audit_version") != OMAC_DOWNSTREAM_RELAUNCH_AUDIT_VERSION:
        raise ValueError("OMAC downstream relaunch audit version mismatch")
    if audit.get("status") != "verified_omac_downstream_relaunch_waiting":
        raise ValueError("OMAC downstream relaunch audit is not verified waiting")
    if deployment.get("observation_version") != OMAC_DOWNSTREAM_DEPLOYMENT_VERSION:
        raise ValueError("OMAC downstream deployment observation version mismatch")
    if deployment.get("status") != "captured_deployed_guarded_runner_hashes":
        raise ValueError("OMAC downstream deployment observation is not verified")
    for label, value in (("audit", audit), ("deployment", deployment)):
        for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
            if float(value.get(field) or 0.0) != 0.0:
                raise ValueError(f"OMAC downstream {label} must remain zero-hour")
    if not (
        deployment.get("deployed_to_omac") is True
        and deployment.get("active_remote_chain_modified") is True
        and deployment.get("terminal_old_chain_verified_before_relaunch") is True
    ):
        raise ValueError("OMAC downstream deployment boundary is not verified")
    if deployment.get("runner_sha256") != local_readiness.get("runner_sha256"):
        raise ValueError("OMAC deployed runner hashes do not match local readiness")
    if set(deployment.get("runner_sha256") or {}) != EXPECTED_OMAC_DOWNSTREAM_RUNNERS:
        raise ValueError("OMAC deployed runner set mismatch")
    if not (
        audit.get("chain_status")
        == "serialized_live_waiting_with_process_bound_sleep_guards"
        and audit.get("dependent_job_count") == 5
        and audit.get("live_waiting_runner_count") == 5
        and audit.get("live_process_bound_sleep_guard_count") == 5
        and audit.get("downstream_compute_started") is False
        and audit.get("transfer_completion_verified") is False
        and audit.get("operator_intervention_required_now") is False
        and audit.get("safe_next_action")
        == "continue_serialized_waiting_chain_without_parallel_launch"
    ):
        raise ValueError("OMAC downstream relaunch operational state is invalid")
    if deployment.get("controller_id") != audit.get("controller_id"):
        raise ValueError("OMAC downstream deployment controller mismatch")

    dependent_jobs = audit.get("dependent_jobs") or []
    dependent_ids = [str(job.get("job_id") or "") for job in dependent_jobs]
    if dependent_ids != deployment.get("dependent_job_ids"):
        raise ValueError("OMAC downstream deployment job order mismatch")
    expected_roles = [
        "post_transfer_audit",
        "queryable_reproduction_audit",
        "indicvoices_ast_pilot",
        "indicvoices_fingerprint_audit",
        "indicvoices_ast_full_quality",
    ]
    if [job.get("process_role") for job in dependent_jobs] != expected_roles:
        raise ValueError("OMAC downstream relaunch role order mismatch")
    if len(set(dependent_ids)) != 5 or any(not job_id for job_id in dependent_ids):
        raise ValueError("OMAC downstream relaunch job IDs are invalid")

    remote_by_id = {
        str(job.get("job_id") or ""): job
        for job in remote_jobs
        if str(job.get("job_id") or "") in set(dependent_ids)
    }
    if set(remote_by_id) != set(dependent_ids):
        raise ValueError("OMAC downstream remote job set mismatch")
    for audited in dependent_jobs:
        job_id = str(audited["job_id"])
        remote = remote_by_id[job_id]
        if not (
            remote.get("status") == "waiting"
            and remote.get("phase") == audited.get("phase")
            and remote.get("pid") == audited.get("pid")
            and (remote.get("sleep_guard") or {}).get("pid")
            == audited.get("sleep_guard_pid")
            and (remote.get("sleep_guard") or {}).get("bound_pid")
            == audited.get("pid")
            and remote.get("active_child_pid") is None
        ):
            raise ValueError(f"OMAC downstream remote job mismatch: {job_id}")

    controller_matches = [
        job for job in remote_jobs if job.get("controller_id") == audit.get("controller_id")
    ]
    if len(controller_matches) != 1 or controller_matches[0].get("pid") != audit.get(
        "controller_pid"
    ):
        raise ValueError("OMAC downstream relaunch controller job mismatch")

    return {
        "status": "verified_deployed_live_guarded_downstream_chain",
        "audit_version": audit["audit_version"],
        "deployment_observation_version": deployment["observation_version"],
        "snapshot": audit.get("snapshot"),
        "snapshot_sha256": audit.get("snapshot_sha256"),
        "snapshot_captured_at": audit.get("snapshot_captured_at"),
        "deployment_captured_at": deployment.get("captured_at"),
        "host": audit.get("snapshot_host"),
        "controller_id": audit.get("controller_id"),
        "controller_pid": audit.get("controller_pid"),
        "current_transfer_job_id": audit.get("current_transfer_job_id"),
        "current_transfer_pid": audit.get("current_transfer_pid"),
        "active_rsync_pid": audit.get("active_rsync_pid"),
        "runner_count": 5,
        "runner_sha256": deployment.get("runner_sha256"),
        "dependent_jobs": dependent_jobs,
        "live_waiting_runner_count": 5,
        "live_process_bound_sleep_guard_count": 5,
        "chain_status": audit.get("chain_status"),
        "deployed_to_omac": True,
        "active_remote_chain_modified": True,
        "current_remote_chain_guard_coverage_verified": True,
        "remote_runtime_state_observed": True,
        "downstream_compute_started": False,
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": audit.get("safe_next_action"),
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }


def build_checkpoint(
    config_path: Path,
    publisher_path: Path,
    prior_video_path: Path,
    indic_provenance_path: Path,
    indic_overlap_path: Path,
    transfer_paths: list[Path],
    canonical_source_queue_path: Path | None = None,
    additional_evidence_paths: list[Path] | None = None,
    acquisition_queue_path: Path | None = None,
    commissioned_collection_path: Path | None = None,
    remote_job_paths: list[Path] | None = None,
    prompt_source_queue_path: Path | None = None,
    prompt_assignment_plan_path: Path | None = None,
    external_action_queue_path: Path | None = None,
    remote_liveness_audit_path: Path | None = None,
    remote_progress_audit_path: Path | None = None,
    remote_continuity_audit_path: Path | list[Path] | None = None,
    remote_host_availability_audit_path: Path | None = None,
    hf_discovery_drift_audit_path: Path | list[Path] | None = None,
    remote_rollover_audit_path: Path | None = None,
    omac_repeated_timeout_audit_path: Path | None = None,
    k2_sender_stall_audit_path: Path | None = None,
    omac_k2_cross_endpoint_stall_audit_path: Path | None = None,
    remote_phase_transition_audit_path: Path | None = None,
    remote_completion_audit_path: Path | None = None,
    remote_access_visibility_observation_path: Path | None = None,
    hf_expanded_coverage_gap_path: Path | None = None,
    downstream_sleep_guard_readiness_path: Path | None = None,
    queryable_counting_receipt_path: Path | None = None,
    omac_transfer_resume_audit_path: Path | None = None,
    omac_downstream_relaunch_audit_path: Path | None = None,
    omac_downstream_deployment_observation_path: Path | None = None,
) -> dict[str, Any]:
    config = load_json(config_path)
    publisher = load_json(publisher_path)
    prior_video = load_json(prior_video_path)
    indic_provenance = load_json(indic_provenance_path)
    indic_overlap = load_json(indic_overlap_path)
    transfers = [load_json(path) for path in transfer_paths]
    canonical_queue = (
        load_json(canonical_source_queue_path) if canonical_source_queue_path else None
    )
    additional_evidence_paths = additional_evidence_paths or []
    acquisition_queue = (
        load_json(acquisition_queue_path) if acquisition_queue_path else None
    )
    commissioned_collection = (
        load_json(commissioned_collection_path)
        if commissioned_collection_path
        else None
    )
    prompt_source_queue = (
        load_json(prompt_source_queue_path) if prompt_source_queue_path else None
    )
    prompt_assignment_plan = (
        load_json(prompt_assignment_plan_path) if prompt_assignment_plan_path else None
    )
    external_action_queue = (
        load_json(external_action_queue_path) if external_action_queue_path else None
    )
    queryable_counting_receipt = (
        load_json(queryable_counting_receipt_path)
        if queryable_counting_receipt_path
        else None
    )
    if (
        omac_transfer_resume_audit_path is not None
        and remote_completion_audit_path is not None
    ):
        raise ValueError(
            "OMAC transfer resume and remote completion audits are mutually exclusive"
        )
    if (omac_downstream_relaunch_audit_path is None) != (
        omac_downstream_deployment_observation_path is None
    ):
        raise ValueError(
            "OMAC downstream relaunch audit and deployment observation must be supplied together"
        )
    if (remote_liveness_audit_path is None) != (remote_progress_audit_path is None):
        raise ValueError(
            "remote liveness and progress audits must be supplied together"
        )
    if (
        remote_rollover_audit_path is not None
        and remote_phase_transition_audit_path is None
        and (
            remote_liveness_audit_path is not None
            or remote_progress_audit_path is not None
            or remote_continuity_audit_path
        )
    ):
        raise ValueError(
            "remote rollover audit is mutually exclusive with liveness, progress, and continuity audits"
        )
    if remote_continuity_audit_path is None:
        remote_continuity_audit_paths: list[Path] = []
    elif isinstance(remote_continuity_audit_path, Path):
        remote_continuity_audit_paths = [remote_continuity_audit_path]
    else:
        remote_continuity_audit_paths = list(remote_continuity_audit_path)
    if remote_continuity_audit_paths and remote_liveness_audit_path is None:
        raise ValueError(
            "remote continuity audit requires liveness and progress audits"
        )
    remote_liveness = (
        load_json(remote_liveness_audit_path) if remote_liveness_audit_path else None
    )
    remote_progress = (
        load_json(remote_progress_audit_path) if remote_progress_audit_path else None
    )
    remote_continuity = [load_json(path) for path in remote_continuity_audit_paths]
    remote_liveness_summary = (
        build_remote_liveness_summary(
            remote_liveness,
            remote_progress,
            remote_continuity or None,
        )
        if remote_liveness is not None and remote_progress is not None
        else None
    )
    remote_rollover_summary = (
        build_remote_rollover_summary(load_json(remote_rollover_audit_path))
        if remote_rollover_audit_path
        else None
    )
    remote_host_availability_summary = (
        build_remote_host_availability_summary(
            load_json(remote_host_availability_audit_path)
        )
        if remote_host_availability_audit_path
        else None
    )
    if omac_repeated_timeout_audit_path is not None and (
        remote_liveness_summary is None
        or remote_host_availability_summary is None
        or remote_progress_audit_path is None
        or not remote_continuity_audit_paths
        or remote_host_availability_audit_path is None
    ):
        raise ValueError(
            "OMAC repeated-timeout audit requires liveness, progress, continuity, "
            "and host-availability audits"
        )
    omac_repeated_timeout_summary = (
        build_omac_repeated_timeout_summary(
            load_json(omac_repeated_timeout_audit_path),
            remote_liveness_summary,
            remote_host_availability_summary,
            sha256_file(remote_progress_audit_path),
            sha256_file(remote_host_availability_audit_path),
        )
        if omac_repeated_timeout_audit_path is not None
        and remote_liveness_summary is not None
        and remote_host_availability_summary is not None
        and remote_progress_audit_path is not None
        and remote_host_availability_audit_path is not None
        else None
    )
    if k2_sender_stall_audit_path is not None and (
        remote_liveness_summary is None or omac_repeated_timeout_summary is None
    ):
        raise ValueError(
            "k2 sender-stall audit requires remote liveness and repeated-timeout audits"
        )
    k2_sender_stall_summary = (
        build_k2_sender_stall_summary(
            load_json(k2_sender_stall_audit_path),
            remote_liveness_summary,
            omac_repeated_timeout_summary,
        )
        if k2_sender_stall_audit_path is not None
        and remote_liveness_summary is not None
        and omac_repeated_timeout_summary is not None
        else None
    )
    if omac_k2_cross_endpoint_stall_audit_path is not None and (
        k2_sender_stall_summary is None or k2_sender_stall_audit_path is None
    ):
        raise ValueError(
            "OMAC/k2 cross-endpoint audit requires the k2 sender-stall audit"
        )
    omac_k2_cross_endpoint_stall_summary = (
        build_omac_k2_cross_endpoint_stall_summary(
            load_json(omac_k2_cross_endpoint_stall_audit_path),
            k2_sender_stall_summary,
            sha256_file(k2_sender_stall_audit_path),
        )
        if omac_k2_cross_endpoint_stall_audit_path is not None
        and k2_sender_stall_summary is not None
        and k2_sender_stall_audit_path is not None
        else None
    )
    if (
        remote_phase_transition_audit_path is not None
        and remote_liveness_summary is None
    ):
        raise ValueError(
            "remote phase-transition audit requires selected historical liveness"
        )
    remote_phase_transition_summary = (
        build_remote_phase_transition_summary(
            load_json(remote_phase_transition_audit_path),
            remote_liveness_summary,
            omac_k2_cross_endpoint_stall_summary,
        )
        if remote_phase_transition_audit_path is not None
        and remote_liveness_summary is not None
        else None
    )
    if (
        remote_phase_transition_summary is not None
        and remote_rollover_summary is not None
    ):
        remote_phase_transition_summary = build_remote_phase_rollover_summary(
            remote_phase_transition_summary,
            remote_rollover_summary,
        )
    if (
        remote_completion_audit_path is not None
        and remote_phase_transition_summary is None
    ):
        raise ValueError(
            "remote completion audit requires selected phase-transition evidence"
        )
    remote_completion_summary = (
        build_remote_completion_summary(
            load_json(remote_completion_audit_path),
            remote_phase_transition_summary,
        )
        if remote_completion_audit_path is not None
        and remote_phase_transition_summary is not None
        else None
    )
    remote_access_visibility_summary = (
        build_remote_access_visibility_summary(
            load_json(remote_access_visibility_observation_path)
        )
        if remote_access_visibility_observation_path is not None
        else None
    )
    downstream_sleep_guard_readiness_summary = (
        build_downstream_sleep_guard_readiness_summary(
            load_json(downstream_sleep_guard_readiness_path)
        )
        if downstream_sleep_guard_readiness_path is not None
        else None
    )
    if hf_discovery_drift_audit_path is None:
        hf_discovery_drift_audit_paths: list[Path] = []
    elif isinstance(hf_discovery_drift_audit_path, Path):
        hf_discovery_drift_audit_paths = [hf_discovery_drift_audit_path]
    else:
        hf_discovery_drift_audit_paths = list(hf_discovery_drift_audit_path)
    hf_discovery_drift_summary = (
        build_hf_discovery_freshness_summary(
            [load_json(path) for path in hf_discovery_drift_audit_paths]
        )
        if hf_discovery_drift_audit_paths
        else None
    )
    hf_expanded_coverage_summary = (
        build_hf_expanded_coverage_summary(load_json(hf_expanded_coverage_gap_path))
        if hf_expanded_coverage_gap_path is not None
        else None
    )
    remote_job_paths = remote_job_paths or []
    remote_jobs = [load_json(path) for path in remote_job_paths]
    for job in remote_jobs:
        identifier = job.get("job_id") or job.get("controller_id")
        if not identifier:
            raise ValueError("remote job has no job_id or controller_id")
        if not isinstance(job.get("status"), str) or not job["status"]:
            raise ValueError(f"remote job {identifier} has no status")
    omac_transfer_resume_summary = (
        build_omac_transfer_resume_summary(
            load_json(omac_transfer_resume_audit_path), transfers, remote_jobs
        )
        if omac_transfer_resume_audit_path is not None
        else None
    )
    omac_downstream_relaunch_summary = (
        build_omac_downstream_relaunch_summary(
            load_json(omac_downstream_relaunch_audit_path),
            load_json(omac_downstream_deployment_observation_path),
            downstream_sleep_guard_readiness_summary,
            remote_jobs,
        )
        if omac_downstream_relaunch_audit_path is not None
        and omac_downstream_deployment_observation_path is not None
        else None
    )

    if publisher.get("status") != "complete":
        raise ValueError("publisher summary is not complete")
    if indic_provenance.get("status") != "verified":
        raise ValueError("IndicVoices provenance is not verified")
    if indic_overlap.get("status") != "complete":
        raise ValueError("IndicVoices overlap audit is not complete")
    if prior_video.get("status") != "complete":
        raise ValueError("prior-video ledger is not complete")

    targets = config.get("targets")
    if not isinstance(targets, dict):
        raise ValueError("program config has no targets object")
    final_hours = float(publisher.get("final_accepted_hours") or 0.0)
    current: dict[str, float | int] = {"final_accepted_hours": final_hours}
    for metric in DEPTH_METRICS:
        if metric not in publisher:
            if final_hours != 0.0:
                raise ValueError(
                    f"publisher summary is missing required metric {metric}"
                )
            current[metric] = 0
        else:
            current[metric] = int(publisher[metric])

    queryable_counting_summary = (
        build_queryable_counting_summary(
            queryable_counting_receipt, publisher_path, publisher
        )
        if queryable_counting_receipt is not None
        else None
    )
    if final_hours > 0.0 and queryable_counting_summary is None:
        raise ValueError(
            "nonzero final accepted hours require a passed queryable counting receipt"
        )

    scorecard = {
        metric: {
            "current": current[metric],
            "target": targets[metric],
            "complete": current[metric] >= targets[metric],
        }
        for metric in ("final_accepted_hours", *DEPTH_METRICS)
    }
    publisher_validations = publisher.get("validations") or {}
    invariant_status = {
        "unique_segment_ids": bool(publisher_validations.get("unique_segment_ids")),
        "unique_speaker_ids": bool(publisher_validations.get("unique_speaker_ids")),
        "final_audio_fingerprints_unique": bool(
            publisher_validations.get("final_contract_audio_fingerprints_unique")
        ),
        "final_rights_allowed": bool(
            publisher_validations.get("final_contract_rights_allowed")
        ),
        "final_quality_policy_enforced": bool(
            publisher_validations.get("final_contract_quality_policy_enforced")
        ),
    }
    complete = all(row["complete"] for row in scorecard.values()) and all(
        invariant_status.values()
    )

    blockers: list[str] = []
    if final_hours == 0.0:
        blockers.append(
            "No rows currently satisfy the strict final-acceptance contract."
        )
    if not invariant_status["final_quality_policy_enforced"]:
        blockers.append(
            "Published package predates enforcement of the strict final quality policy."
        )
    if indic_overlap.get("ready_for_contract_mapping") is not True:
        blockers.append(
            "IndicVoices overlap is provenance-mapped but not contract-ready."
        )
    for transfer in transfers:
        verified_complete = (
            transfer.get("status") == "complete"
            and transfer.get("verification_differences") == 0
        )
        if not verified_complete:
            blockers.append(
                f"Transfer job {transfer.get('job_id', 'unknown')} is not verified complete."
            )
    if canonical_queue is not None:
        sources = canonical_queue.get("sources")
        if not isinstance(sources, list):
            raise ValueError("canonical source queue has no sources list")
        if canonical_queue.get("counted_additive_hours") != 0.0:
            raise ValueError("canonical source queue must remain fail-closed")
        blockers.append(
            "Canonical public-source queue currently has zero prior-disjoint additive hours."
        )
    if acquisition_queue is not None:
        leads = acquisition_queue.get("leads")
        if not isinstance(leads, list):
            raise ValueError("acquisition queue has no leads list")
        if acquisition_queue.get("counted_hours") != 0.0:
            raise ValueError("acquisition queue must remain fail-closed")
    if commissioned_collection is not None:
        if commissioned_collection.get("counted_hours") != 0.0:
            raise ValueError("commissioned collection plan must remain fail-closed")
        if (
            commissioned_collection.get("collection_status")
            != "planning_only_not_contracted"
        ):
            raise ValueError("commissioned collection status changed without review")
        blockers.append("Commissioned 10,000-hour collection route is not contracted.")
    if prompt_source_queue is not None:
        sources = prompt_source_queue.get("sources")
        if not isinstance(sources, list):
            raise ValueError("prompt source queue has no sources list")
        if prompt_source_queue.get("counted_hours") != 0.0:
            raise ValueError("prompt source queue must remain fail-closed")
        eligible_prompt_hours = sum(
            float(row.get("eligible_prompt_hours") or 0.0) for row in sources
        )
        if eligible_prompt_hours != 0.0:
            raise ValueError("prompt source queue has unreviewed eligible hours")
        blockers.append(
            "Prompt source queue currently has zero rights-cleared eligible prompt hours."
        )
    if prompt_assignment_plan is not None:
        if prompt_assignment_plan.get("counted_hours") != 0.0:
            raise ValueError("prompt assignment plan must remain fail-closed")
        if commissioned_collection_path is None or commissioned_collection is None:
            raise ValueError(
                "prompt assignment plan requires the commissioned collection plan"
            )
        if prompt_assignment_plan.get("collection_plan_sha256") != sha256_file(
            commissioned_collection_path
        ):
            raise ValueError("prompt assignment plan does not pin the collection plan")
        if float(
            prompt_assignment_plan.get("assigned_gross_recording_hours") or 0.0
        ) != float(commissioned_collection.get("gross_recording_target_hours") or 0.0):
            raise ValueError("prompt assignment and collection gross hours differ")
    if external_action_queue is not None:
        actions = external_action_queue.get("actions")
        if not isinstance(actions, list) or not actions:
            raise ValueError("external action queue has no actions")
        if external_action_queue.get("counted_hours") != 0.0:
            raise ValueError("external action queue must remain fail-closed")
        if external_action_queue.get("open_action_count") != len(actions):
            raise ValueError("external action queue count does not match its actions")
        action_ids = [str(row.get("action_id") or "") for row in actions]
        if any(not action_id for action_id in action_ids) or len(action_ids) != len(
            set(action_ids)
        ):
            raise ValueError(
                "external action queue has missing or duplicate action IDs"
            )
        if any(float(row.get("counted_hours") or 0.0) != 0.0 for row in actions):
            raise ValueError("external actions must count zero hours")
        blockers.append(
            f"External action queue has {len(actions)} unresolved owner actions."
        )
    if remote_completion_summary is not None:
        if remote_completion_summary[
            "dependent_chain_status"
        ] != "existing_serialized_downstream_chain_released" or any(
            status != "complete"
            for status in remote_completion_summary["dependent_statuses"].values()
        ):
            blockers.append(
                "Remote mirror transfer is verified complete, but the existing serialized "
                "downstream chain is not verified complete."
            )
    elif omac_transfer_resume_summary is not None:
        blockers.append(
            "Remote transfer recovery is verified live and serialized on OMAC, but the "
            "v2 mirror tranche is not verified complete."
        )
    elif remote_phase_transition_summary is not None:
        if remote_rollover_summary is not None:
            blockers.append(
                "Remote transfer has one verified completed tranche and a serialized live "
                "next-phase replacement after retry rollover, but full mirror completion "
                "is not verified."
            )
        else:
            blockers.append(
                "Remote transfer has one verified completed tranche and one serialized live "
                "next-phase tranche, but full mirror completion is not verified."
            )
    elif remote_liveness_summary is not None:
        blockers.append(
            "Remote transfer has verified forward retry progress but is not verified complete."
        )
    if (
        remote_rollover_summary is not None
        and remote_phase_transition_audit_path is None
    ):
        blockers.append(
            "Remote transfer has a verified serialized retry rollover but is not verified complete."
        )
    if (
        remote_host_availability_summary is not None
        and remote_host_availability_summary["week_scale_job_ready"] is not True
    ):
        availability_state = (
            "pending guarded observation"
            if remote_host_availability_summary["status"]
            == "guard_active_sleep_free_observation_pending"
            else "blocked for week-scale work"
        )
        blockers.append(
            f"Remote host availability is {availability_state}: "
            + str(remote_host_availability_summary["blocker"])
        )
    if remote_access_visibility_summary is not None:
        blockers.append(
            "OMAC remote runtime is currently unobservable because SSH timed out before "
            "banner exchange; the last snapshot-bound transfer state remains authoritative."
        )
    if (
        downstream_sleep_guard_readiness_summary is not None
        and omac_downstream_relaunch_summary is None
    ):
        blockers.append(
            "OMAC downstream sleep-guard sources are verified locally but are not deployed; "
            "current remote-chain guard coverage remains unverified."
        )
    if (
        hf_expanded_coverage_summary is not None
        and hf_expanded_coverage_summary["unclassified_source_count"] > 0
    ):
        blockers.append(
            "Expanded Hugging Face discovery has "
            f"{hf_expanded_coverage_summary['unclassified_source_count']} "
            "revision-pinned repositories awaiting source-specific audit."
        )

    source_paths = [
        config_path,
        publisher_path,
        prior_video_path,
        indic_provenance_path,
        indic_overlap_path,
        *transfer_paths,
        *([canonical_source_queue_path] if canonical_source_queue_path else []),
        *([acquisition_queue_path] if acquisition_queue_path else []),
        *([commissioned_collection_path] if commissioned_collection_path else []),
        *([prompt_source_queue_path] if prompt_source_queue_path else []),
        *([prompt_assignment_plan_path] if prompt_assignment_plan_path else []),
        *([external_action_queue_path] if external_action_queue_path else []),
        *([remote_liveness_audit_path] if remote_liveness_audit_path else []),
        *([remote_progress_audit_path] if remote_progress_audit_path else []),
        *remote_continuity_audit_paths,
        *([remote_rollover_audit_path] if remote_rollover_audit_path else []),
        *(
            [remote_host_availability_audit_path]
            if remote_host_availability_audit_path
            else []
        ),
        *(
            [omac_repeated_timeout_audit_path]
            if omac_repeated_timeout_audit_path
            else []
        ),
        *([k2_sender_stall_audit_path] if k2_sender_stall_audit_path else []),
        *(
            [omac_k2_cross_endpoint_stall_audit_path]
            if omac_k2_cross_endpoint_stall_audit_path
            else []
        ),
        *(
            [remote_phase_transition_audit_path]
            if remote_phase_transition_audit_path
            else []
        ),
        *([remote_completion_audit_path] if remote_completion_audit_path else []),
        *(
            [omac_transfer_resume_audit_path]
            if omac_transfer_resume_audit_path is not None
            else []
        ),
        *(
            [omac_downstream_relaunch_audit_path]
            if omac_downstream_relaunch_audit_path is not None
            else []
        ),
        *(
            [omac_downstream_deployment_observation_path]
            if omac_downstream_deployment_observation_path is not None
            else []
        ),
        *(
            [remote_access_visibility_observation_path]
            if remote_access_visibility_observation_path
            else []
        ),
        *(
            [downstream_sleep_guard_readiness_path]
            if downstream_sleep_guard_readiness_path
            else []
        ),
        *hf_discovery_drift_audit_paths,
        *(
            [hf_expanded_coverage_gap_path]
            if hf_expanded_coverage_gap_path is not None
            else []
        ),
        *(
            [queryable_counting_receipt_path]
            if queryable_counting_receipt_path is not None
            else []
        ),
        *remote_job_paths,
        *additional_evidence_paths,
    ]
    unique_source_paths: list[Path] = []
    seen_source_paths: set[Path] = set()
    for path in source_paths:
        resolved_path = path.resolve()
        if resolved_path in seen_source_paths:
            continue
        seen_source_paths.add(resolved_path)
        unique_source_paths.append(path)
    result = {
        "status": "complete" if complete else "in_progress",
        "program_version": config.get("program_version"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "primary_worker": config.get("primary_worker"),
        "milestones_hours": config.get("milestones_hours"),
        "scorecard": scorecard,
        "remaining_final_accepted_hours": max(
            0.0, float(targets["final_accepted_hours"]) - final_hours
        ),
        "invariants": invariant_status,
        "published": {
            "rows": publisher.get("published_rows"),
            "hours": publisher.get("published_hours"),
            "contract_complete_rows": publisher.get("contract_complete_rows"),
            "by_acceptance_status": publisher.get("by_acceptance_status"),
            "by_rights_status": publisher.get("by_rights_status"),
            "by_source": publisher.get("by_source"),
        },
        "prior_youtube_video_ids": prior_video.get("unique_video_ids"),
        "indicvoices_train_bridge": {
            "rows": indic_overlap.get("mapped_rows"),
            "hours": indic_overlap.get("mapped_base_hours"),
            "main_revision": indic_provenance.get("main_revision"),
            "parquet_revision": indic_provenance.get("parquet_revision"),
            "matching_shards": (indic_provenance.get("comparison") or {}).get(
                "matching_shards"
            ),
            "package_manifest_sha256": indic_overlap.get("package_manifest_sha256"),
        },
        "transfer_jobs": transfers,
        "remote_jobs": remote_jobs,
        "blockers": blockers,
        "evidence": [source_record(path) for path in unique_source_paths],
        "counting_rule": "Only deduplicated final_accepted_hours count toward 10,000 hours.",
    }
    if queryable_counting_summary is not None:
        result["queryable_counting_receipt"] = queryable_counting_summary
    if remote_liveness_summary is not None:
        result["remote_job_liveness"] = remote_liveness_summary
    if remote_rollover_summary is not None:
        result["remote_job_liveness"] = remote_rollover_summary
    if remote_phase_transition_summary is not None:
        result["remote_job_liveness"] = remote_phase_transition_summary
    if remote_completion_summary is not None:
        result["remote_job_liveness"] = remote_completion_summary
    if omac_transfer_resume_summary is not None:
        result["remote_job_liveness"] = omac_transfer_resume_summary
    if remote_host_availability_summary is not None:
        result["remote_host_availability"] = remote_host_availability_summary
    if remote_access_visibility_summary is not None:
        result["remote_access_visibility"] = remote_access_visibility_summary
    if downstream_sleep_guard_readiness_summary is not None:
        result["downstream_sleep_guard_readiness"] = (
            downstream_sleep_guard_readiness_summary
        )
    if omac_downstream_relaunch_summary is not None:
        result["downstream_sleep_guard_readiness"] = (
            omac_downstream_relaunch_summary
        )
    if omac_repeated_timeout_summary is not None:
        result["omac_repeated_timeouts"] = omac_repeated_timeout_summary
    if k2_sender_stall_summary is not None:
        result["k2_sender_stall"] = k2_sender_stall_summary
    if omac_k2_cross_endpoint_stall_summary is not None:
        result["omac_k2_cross_endpoint_stall"] = omac_k2_cross_endpoint_stall_summary
    if hf_discovery_drift_summary is not None:
        result["hf_discovery_revision_freshness"] = hf_discovery_drift_summary
    if hf_expanded_coverage_summary is not None:
        result["hf_expanded_discovery_coverage"] = hf_expanded_coverage_summary
    if canonical_queue is not None:
        result["canonical_source_queue"] = {
            "version": canonical_queue.get("version"),
            "counted_additive_hours": canonical_queue["counted_additive_hours"],
            "sources": [
                {
                    "source_id": row.get("source_id"),
                    "candidate_hours": row.get("candidate_hours"),
                    "queue_status": row.get("queue_status"),
                    "prior_disjoint_additive_hours": row.get(
                        "prior_disjoint_additive_hours"
                    ),
                }
                for row in canonical_queue["sources"]
            ],
        }
    if acquisition_queue is not None:
        result["acquisition_queue"] = {
            "version": acquisition_queue.get("version"),
            "counted_hours": acquisition_queue["counted_hours"],
            "leads": [
                {
                    "lead_id": row.get("lead_id"),
                    "acquisition_status": row.get("acquisition_status"),
                    "candidate_hours": row.get("candidate_hours"),
                    "claimed_hours": row.get(
                        "claimed_hours", row.get("claimed_nepali_hours_per_listing")
                    ),
                    "claimed_nepali_hours_per_listing": row.get(
                        "claimed_nepali_hours_per_listing"
                    ),
                    "combined_unique_claimed_hours": row.get(
                        "combined_unique_claimed_hours"
                    ),
                    "full_dataset_rights_status": row.get("full_dataset_rights_status"),
                }
                for row in acquisition_queue["leads"]
            ],
        }
    if commissioned_collection is not None:
        result["commissioned_collection"] = {
            "version": commissioned_collection.get("version"),
            "collection_status": commissioned_collection["collection_status"],
            "speaker_target": commissioned_collection.get("speaker_target"),
            "gross_recording_target_hours": commissioned_collection.get(
                "gross_recording_target_hours"
            ),
            "acceptance_target_hours": commissioned_collection.get(
                "acceptance_target_hours"
            ),
            "planning_assumptions": commissioned_collection.get("planning_assumptions"),
            "scorecard_projection": commissioned_collection.get("scorecard_projection"),
            "counted_hours": commissioned_collection["counted_hours"],
        }
    if prompt_source_queue is not None:
        result["prompt_source_queue"] = {
            "version": prompt_source_queue.get("version"),
            "counted_hours": prompt_source_queue["counted_hours"],
            "eligible_prompt_hours": sum(
                float(row.get("eligible_prompt_hours") or 0.0)
                for row in prompt_source_queue["sources"]
            ),
            "sources": [
                {
                    "source_id": row.get("source_id"),
                    "source_type": row.get("source_type"),
                    "queue_status": row.get("queue_status"),
                    "rights_status": row.get("rights_status"),
                    "eligible_prompt_hours": row.get("eligible_prompt_hours"),
                }
                for row in prompt_source_queue["sources"]
            ],
        }
    if prompt_assignment_plan is not None:
        result["prompt_assignment_plan"] = {
            "version": prompt_assignment_plan.get("version"),
            "collection_plan_sha256": prompt_assignment_plan.get(
                "collection_plan_sha256"
            ),
            "unique_gross_prompt_hours": prompt_assignment_plan.get(
                "unique_gross_prompt_hours"
            ),
            "assigned_gross_recording_hours": prompt_assignment_plan.get(
                "assigned_gross_recording_hours"
            ),
            "prompt_tiers": prompt_assignment_plan.get("prompt_tiers"),
            "split_policy": prompt_assignment_plan.get("split_policy"),
            "counted_hours": prompt_assignment_plan["counted_hours"],
        }
    if external_action_queue is not None:
        result["external_action_queue"] = {
            "version": external_action_queue.get("version"),
            "open_action_count": external_action_queue["open_action_count"],
            "counted_hours": external_action_queue["counted_hours"],
            "actions": [
                {
                    "action_id": row.get("action_id"),
                    "priority": row.get("priority"),
                    "owner_role": row.get("owner_role"),
                    "action_class": row.get("action_class"),
                    "status": row.get("status"),
                    "blocking_scope": row.get("blocking_scope"),
                    "dependencies": row.get("dependencies"),
                    "unlocks": row.get("unlocks"),
                }
                for row in external_action_queue["actions"]
            ],
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--program-config", type=Path, required=True)
    parser.add_argument("--publisher-summary", type=Path, required=True)
    parser.add_argument("--publisher-summary-sha256")
    parser.add_argument("--prior-video-summary", type=Path, required=True)
    parser.add_argument("--indicvoices-provenance", type=Path, required=True)
    parser.add_argument("--indicvoices-overlap", type=Path, required=True)
    parser.add_argument("--transfer-job", type=Path, action="append", default=[])
    parser.add_argument("--canonical-source-queue", type=Path)
    parser.add_argument("--acquisition-queue", type=Path)
    parser.add_argument("--commissioned-collection", type=Path)
    parser.add_argument("--prompt-source-queue", type=Path)
    parser.add_argument("--prompt-assignment-plan", type=Path)
    parser.add_argument("--external-action-queue", type=Path)
    parser.add_argument("--remote-job", type=Path, action="append", default=[])
    parser.add_argument("--remote-liveness-audit", type=Path)
    parser.add_argument("--remote-progress-audit", type=Path)
    parser.add_argument(
        "--remote-continuity-audit", type=Path, action="append", default=[]
    )
    parser.add_argument("--remote-rollover-audit", type=Path)
    parser.add_argument("--remote-host-availability-audit", type=Path)
    parser.add_argument("--omac-repeated-timeout-audit", type=Path)
    parser.add_argument("--k2-sender-stall-audit", type=Path)
    parser.add_argument("--omac-k2-cross-endpoint-stall-audit", type=Path)
    parser.add_argument("--remote-phase-transition-audit", type=Path)
    parser.add_argument("--remote-completion-audit", type=Path)
    parser.add_argument("--omac-transfer-resume-audit", type=Path)
    parser.add_argument("--omac-downstream-relaunch-audit", type=Path)
    parser.add_argument("--omac-downstream-deployment-observation", type=Path)
    parser.add_argument("--remote-access-visibility-observation", type=Path)
    parser.add_argument("--downstream-sleep-guard-readiness", type=Path)
    parser.add_argument(
        "--hf-discovery-drift-audit", type=Path, action="append", default=[]
    )
    parser.add_argument("--hf-expanded-coverage-gap", type=Path)
    parser.add_argument("--queryable-counting-receipt", type=Path)
    parser.add_argument("--queryable-counting-receipt-sha256")
    parser.add_argument("--additional-evidence", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    publisher_hash, receipt_hash = validate_promotion_pins(
        args.publisher_summary,
        args.publisher_summary_sha256,
        args.queryable_counting_receipt,
        args.queryable_counting_receipt_sha256,
    )
    checkpoint = build_checkpoint(
        args.program_config,
        args.publisher_summary,
        args.prior_video_summary,
        args.indicvoices_provenance,
        args.indicvoices_overlap,
        args.transfer_job,
        args.canonical_source_queue,
        args.additional_evidence,
        args.acquisition_queue,
        args.commissioned_collection,
        args.remote_job,
        args.prompt_source_queue,
        args.prompt_assignment_plan,
        args.external_action_queue,
        args.remote_liveness_audit,
        args.remote_progress_audit,
        args.remote_continuity_audit,
        args.remote_host_availability_audit,
        args.hf_discovery_drift_audit,
        args.remote_rollover_audit,
        args.omac_repeated_timeout_audit,
        args.k2_sender_stall_audit,
        args.omac_k2_cross_endpoint_stall_audit,
        args.remote_phase_transition_audit,
        args.remote_completion_audit,
        args.remote_access_visibility_observation,
        args.hf_expanded_coverage_gap,
        args.downstream_sleep_guard_readiness,
        args.queryable_counting_receipt,
        args.omac_transfer_resume_audit,
        args.omac_downstream_relaunch_audit,
        args.omac_downstream_deployment_observation,
    )
    if receipt_hash is not None and sha256_file(args.queryable_counting_receipt) != receipt_hash:
        raise ValueError("queryable counting receipt changed during checkpoint build")
    if publisher_hash is not None and sha256_file(args.publisher_summary) != publisher_hash:
        raise ValueError("publisher summary changed during checkpoint build")
    write_json_atomic(args.output, checkpoint)
    print(json.dumps(checkpoint, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
