#!/usr/bin/env python3
"""Audit a pinned HF card that declares a fully overlapping canonical derivative."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "hf_declared_derivative_card_auditor_v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    size = path.stat().st_size
    digest.update(f"blob {size}\0".encode("ascii"))
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected a JSON object")
        rows.append(value)
    return rows


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    canonical_summary_path: Path,
    overlap_summary_path: Path | None,
    repo_id: str,
    revision: str,
    canonical_source_id: str,
    expected_rows: int,
    expected_derivative_sample_rate: int,
    required_card_text: list[str],
    expected_derivative_rows: int | None = None,
    expected_source_expansion_factor: int = 1,
    canonical_source_queue_path: Path | None = None,
    canonical_queue_source_id: str | None = None,
    canonical_hours_field: str = "duration_hours",
) -> dict[str, Any]:
    if expected_rows <= 0 or expected_derivative_sample_rate <= 0:
        raise ValueError("expected rows and sample rate must be positive")
    if not required_card_text or any(not value for value in required_card_text):
        raise ValueError("at least one nonempty required card text value is required")
    if (overlap_summary_path is None) == (canonical_source_queue_path is None):
        raise ValueError(
            "supply exactly one canonical overlap summary or canonical source queue"
        )
    derivative_rows = expected_derivative_rows or expected_rows
    if expected_source_expansion_factor <= 0:
        raise ValueError("expected source expansion factor must be positive")
    if derivative_rows != expected_rows * expected_source_expansion_factor:
        raise ValueError("derivative rows do not match canonical rows times expansion factor")
    if canonical_source_queue_path is not None and not canonical_queue_source_id:
        raise ValueError("canonical queue source ID is required with a source queue")
    if canonical_source_queue_path is None and canonical_queue_source_id is not None:
        raise ValueError("canonical queue source ID requires a source queue")
    if canonical_hours_field not in {"duration_hours", "duration_hours_proxy"}:
        raise ValueError("unsupported canonical hours field")

    inventory = load_json(inventory_path)
    retrieval_summary = load_json(retrieval_summary_path)
    retrieval_rows = load_jsonl(retrieval_manifest_path)
    canonical_summary = load_json(canonical_summary_path)
    overlap = load_json(overlap_summary_path) if overlap_summary_path else None
    canonical_queue = (
        load_json(canonical_source_queue_path) if canonical_source_queue_path else None
    )
    card_text = source_card_path.read_text(encoding="utf-8")

    if inventory.get("status") != "verified":
        raise ValueError("repository inventory is not verified")
    if inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory repo ID mismatch")
    if inventory.get("requested_revision") != revision or inventory.get(
        "resolved_revision"
    ) != revision:
        raise ValueError("repository inventory revision mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository inventory unexpectedly reports payload retrieval")

    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError("inventory must contain exactly one support file")
    support = support_files[0]
    if support.get("path") != "README.md":
        raise ValueError("inventory support file is not README.md")

    if retrieval_summary.get("status") != "verified":
        raise ValueError("support retrieval summary is not verified")
    if retrieval_summary.get("repo_id") != repo_id or retrieval_summary.get(
        "revision"
    ) != revision:
        raise ValueError("support retrieval identity mismatch")
    if retrieval_summary.get("credential_mode") != "public_unauthenticated" or retrieval_summary.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("support retrieval credential contract mismatch")
    if retrieval_summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("support retrieval does not pin the supplied inventory")
    if retrieval_summary.get("manifest_sha256") != sha256_file(retrieval_manifest_path):
        raise ValueError("support retrieval summary manifest hash mismatch")
    if retrieval_summary.get("files") != 1:
        raise ValueError("support retrieval must contain exactly one file")

    if len(retrieval_rows) != 1:
        raise ValueError("support retrieval manifest must contain exactly one row")
    retrieval = retrieval_rows[0]
    if retrieval.get("source_path") != "README.md" or retrieval.get("status") != "verified":
        raise ValueError("support retrieval row is not a verified README.md")
    card_sha256 = sha256_file(source_card_path)
    card_blob = git_blob_sha1(source_card_path)
    if source_card_path.stat().st_size != int(support.get("size") or -1):
        raise ValueError("source card byte size does not match inventory")
    if card_blob != support.get("blob_id") or card_blob != retrieval.get(
        "expected_git_blob_sha1"
    ):
        raise ValueError("source card Git blob does not match inventory and retrieval")
    if card_sha256 != retrieval.get("sha256"):
        raise ValueError("source card SHA-256 does not match retrieval")
    missing_text = [value for value in required_card_text if value not in card_text]
    if missing_text:
        raise ValueError(f"source card is missing required declarations: {missing_text}")

    canonical_rows = canonical_summary.get("rows")
    if not isinstance(canonical_rows, list) or len(canonical_rows) != 1:
        raise ValueError("canonical summary must contain exactly one source row")
    canonical = canonical_rows[0]
    if int(canonical.get("manifest_rows") or 0) != expected_rows:
        raise ValueError("canonical source row count mismatch")
    canonical_hours = float(canonical.get(canonical_hours_field) or 0.0)
    if canonical_hours <= 0.0:
        raise ValueError("canonical source has no measured duration")

    if overlap is not None:
        if overlap.get("status") != "complete":
            raise ValueError("canonical overlap summary is not complete")
        if int(overlap.get("source_rows") or 0) != expected_rows:
            raise ValueError("canonical overlap source row count mismatch")
        if int(overlap.get("source_overlap_rows") or 0) != expected_rows:
            raise ValueError("canonical source is not fully overlapped")
        if overlap.get("source_nonoverlap_rows") is None or int(
            overlap["source_nonoverlap_rows"]
        ) != 0:
            raise ValueError("canonical overlap summary has nonoverlap rows")
        canonical_prior_evidence_status = "canonical_rows_exact_text_overlap_prior_material"
    else:
        assert canonical_queue is not None
        if canonical_queue.get("counted_additive_hours") != 0.0:
            raise ValueError("canonical source queue is not fail-closed")
        queue_sources = canonical_queue.get("sources")
        if not isinstance(queue_sources, list):
            raise ValueError("canonical source queue has no sources")
        queue_matches = [
            row
            for row in queue_sources
            if row.get("source_id") == canonical_queue_source_id
        ]
        if len(queue_matches) != 1:
            raise ValueError("canonical queue source does not resolve uniquely")
        queue_source = queue_matches[0]
        if "existing_v6" not in str(queue_source.get("queue_status") or ""):
            raise ValueError("canonical queue source is not marked as existing v6")
        if float(queue_source.get("prior_disjoint_additive_hours") or 0.0) != 0.0:
            raise ValueError("canonical queue source has additive hours")
        if float(queue_source.get("candidate_hours") or 0.0) != canonical_hours:
            raise ValueError("canonical queue and measured source hours differ")
        canonical_prior_evidence_status = "canonical_source_present_in_frozen_v6"

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "verified_derivative_nonadditive",
        "auditor_version": AUDITOR_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "payload_retrieval_status": "not_retrieved",
        "support_retrieval_summary": str(retrieval_summary_path.resolve()),
        "support_retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "support_retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "support_retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob,
        "source_card_declared_derivative": True,
        "source_card_required_declarations": required_card_text,
        "source_card_declared_rows": derivative_rows,
        "source_card_declared_sample_rate": expected_derivative_sample_rate,
        "source_card_declared_source_expansion_factor": expected_source_expansion_factor,
        "canonical_source_id": canonical_source_id,
        "canonical_summary": str(canonical_summary_path.resolve()),
        "canonical_summary_sha256": sha256_file(canonical_summary_path),
        "canonical_measured_rows": expected_rows,
        "canonical_measured_hours": canonical_hours,
        "canonical_measured_hours_field": canonical_hours_field,
        "canonical_overlap_summary": (
            str(overlap_summary_path.resolve()) if overlap_summary_path else None
        ),
        "canonical_overlap_summary_sha256": (
            sha256_file(overlap_summary_path) if overlap_summary_path else None
        ),
        "canonical_source_queue": (
            str(canonical_source_queue_path.resolve())
            if canonical_source_queue_path
            else None
        ),
        "canonical_source_queue_sha256": (
            sha256_file(canonical_source_queue_path)
            if canonical_source_queue_path
            else None
        ),
        "canonical_queue_source_id": canonical_queue_source_id,
        "canonical_prior_evidence_status": canonical_prior_evidence_status,
        "canonical_prior_overlap_rows": expected_rows,
        "canonical_prior_disjoint_rows": 0,
        "declared_derivative_rows_beyond_one_canonical_copy": (
            derivative_rows - expected_rows
        ),
        "prior_disjoint_additive_hours": 0.0,
        "payload_download_decision": "skip_declared_derivative_of_fully_overlapped_canonical_source",
        "payload_identity_status": "not_compared_and_not_required_for_fail_closed_exclusion",
        "payload_duplicate_structure_status": "not_compared",
        "candidate_audio_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counted_hours": 0.0,
        "counting_rule": (
            "The pinned source card declares a derivative of a canonical source whose "
            "entire row set already overlaps prior material. This supports zero additive "
            "hours and skipping redundant payload retrieval; it does not prove payload "
            "byte identity, quality, or final acceptance."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--canonical-summary", type=Path, required=True)
    canonical_group = parser.add_mutually_exclusive_group(required=True)
    canonical_group.add_argument("--overlap-summary", type=Path)
    canonical_group.add_argument("--canonical-source-queue", type=Path)
    parser.add_argument("--canonical-queue-source-id")
    parser.add_argument(
        "--canonical-hours-field",
        choices=("duration_hours", "duration_hours_proxy"),
        default="duration_hours",
    )
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--canonical-source-id", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--expected-derivative-sample-rate", type=int, required=True)
    parser.add_argument("--expected-derivative-rows", type=int)
    parser.add_argument("--expected-source-expansion-factor", type=int, default=1)
    parser.add_argument("--required-card-text", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.inventory,
        args.retrieval_manifest,
        args.retrieval_summary,
        args.source_card,
        args.canonical_summary,
        args.overlap_summary,
        args.repo_id,
        args.revision,
        args.canonical_source_id,
        args.expected_rows,
        args.expected_derivative_sample_rate,
        args.required_card_text,
        args.expected_derivative_rows,
        args.expected_source_expansion_factor,
        args.canonical_source_queue,
        args.canonical_queue_source_id,
        args.canonical_hours_field,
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
