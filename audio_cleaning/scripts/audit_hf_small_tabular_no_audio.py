#!/usr/bin/env python3
"""Audit a small HF tabular artifact that contains no queryable audio payload."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow.parquet as pq


AUDIT_VERSION = "hf_small_tabular_no_audio_auditor_v1"
ARTIFACT_CLASSES = {"mos_ratings", "reference_audio_manifest"}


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


def validate_retrieval(
    inventory_path: Path,
    inventory: dict[str, Any],
    manifest_path: Path,
    summary_path: Path,
    repo_id: str,
    revision: str,
    source_path: str,
    expected_problems: list[str],
) -> tuple[Path, dict[str, Any]]:
    summary = load_json(summary_path)
    manifest_rows = load_jsonl(manifest_path)
    if summary.get("status") != "verified":
        raise ValueError("payload retrieval summary is not verified")
    if summary.get("repo_id") != repo_id or summary.get("revision") != revision:
        raise ValueError("payload retrieval identity mismatch")
    if summary.get("collection") != "files":
        raise ValueError("payload retrieval collection mismatch")
    if summary.get("credential_mode") != "public_unauthenticated" or summary.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("payload retrieval credential contract mismatch")
    if summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("payload retrieval does not bind inventory")
    if summary.get("manifest_sha256") != sha256_file(manifest_path):
        raise ValueError("payload retrieval does not bind manifest")
    if sorted(summary.get("inventory_problems") or []) != sorted(expected_problems):
        raise ValueError("payload retrieval inventory problems mismatch")
    if sorted(summary.get("allowed_inventory_problems") or []) != sorted(expected_problems):
        raise ValueError("payload retrieval allowed problems mismatch")
    if summary.get("files") != 1 or summary.get("selected_source_paths") != [source_path]:
        raise ValueError("payload retrieval scope mismatch")
    if len(manifest_rows) != 1:
        raise ValueError("payload retrieval manifest must contain one row")
    row = manifest_rows[0]
    if row.get("status") != "verified" or row.get("source_path") != source_path:
        raise ValueError("payload retrieval row path or status mismatch")
    if row.get("repo_id") != repo_id or row.get("revision") != revision:
        raise ValueError("payload retrieval row identity mismatch")
    if row.get("credential_mode") != "public_unauthenticated" or row.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("payload retrieval row credential contract mismatch")

    inventory_files = {
        str(value.get("path") or ""): value for value in inventory.get("files") or []
    }
    expected = inventory_files.get(source_path)
    if not isinstance(expected, dict):
        raise ValueError("payload is absent from inventory")
    if row.get("expected_git_blob_sha1") != expected.get("blob_id"):
        raise ValueError("payload inventory Git blob mismatch")
    if row.get("expected_lfs_sha256") != expected.get("lfs_sha256"):
        raise ValueError("payload inventory LFS digest mismatch")
    local_path = Path(str(row.get("local_path") or ""))
    if not local_path.is_file() or local_path.stat().st_size != int(expected.get("size") or -1):
        raise ValueError("payload local file size mismatch")
    actual_sha256 = sha256_file(local_path)
    if row.get("sha256") != actual_sha256:
        raise ValueError("payload local SHA-256 mismatch")
    if expected.get("lfs_sha256"):
        if actual_sha256 != expected["lfs_sha256"]:
            raise ValueError("payload LFS SHA-256 mismatch")
        if row.get("inventory_git_blob_verification_mode") != (
            "canonical_lfs_pointer_and_content_sha256"
        ):
            raise ValueError("payload LFS verification mode mismatch")
    else:
        if git_blob_sha1(local_path) != expected.get("blob_id"):
            raise ValueError("payload direct Git blob mismatch")
        if row.get("inventory_git_blob_verification_mode") != "direct_git_blob":
            raise ValueError("payload direct verification mode mismatch")
    return local_path, summary


def validate_card(
    inventory_path: Path,
    inventory: dict[str, Any],
    manifest_path: Path,
    summary_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    required_text: list[str],
) -> dict[str, Any]:
    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError("inventory must contain exactly one source card")
    support = support_files[0]
    if support.get("path") != "README.md":
        raise ValueError("inventory support file is not README.md")
    summary = load_json(summary_path)
    rows = load_jsonl(manifest_path)
    if summary.get("status") != "verified" or summary.get("repo_id") != repo_id or summary.get(
        "revision"
    ) != revision:
        raise ValueError("source-card retrieval identity or status mismatch")
    if summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("source-card retrieval does not bind inventory")
    if summary.get("manifest_sha256") != sha256_file(manifest_path):
        raise ValueError("source-card retrieval does not bind manifest")
    if summary.get("files") != 1 or len(rows) != 1:
        raise ValueError("source-card retrieval must contain one row")
    row = rows[0]
    card_sha256 = sha256_file(source_card_path)
    card_blob = git_blob_sha1(source_card_path)
    if row.get("source_path") != "README.md" or row.get("status") != "verified":
        raise ValueError("source-card retrieval row mismatch")
    if source_card_path.stat().st_size != int(support.get("size") or -1):
        raise ValueError("source-card size mismatch")
    if card_blob != support.get("blob_id") or card_blob != row.get("expected_git_blob_sha1"):
        raise ValueError("source-card Git blob mismatch")
    if card_sha256 != row.get("sha256"):
        raise ValueError("source-card SHA-256 mismatch")
    card_text = source_card_path.read_text(encoding="utf-8")
    missing = [value for value in required_text if value.casefold() not in card_text.casefold()]
    if missing:
        raise ValueError(f"source card is missing required text: {missing}")
    return {
        "path": str(source_card_path.resolve()),
        "sha256": card_sha256,
        "manifest_sha256": sha256_file(manifest_path),
        "summary_sha256": sha256_file(summary_path),
        "required_text": required_text,
    }


def read_table(path: Path, file_format: str) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    if file_format == "csv":
        with path.open("r", encoding="utf-8", newline="") as source:
            reader = csv.DictReader(source)
            columns = list(reader.fieldnames or [])
            rows = [dict(row) for row in reader]
        types = ["string"] * len(columns)
    else:
        table = pq.read_table(path)
        columns = table.column_names
        rows = table.to_pylist()
        types = [str(field.type) for field in table.schema]
    return columns, rows, types


def audit(
    inventory_path: Path,
    payload_manifest_path: Path,
    payload_summary_path: Path,
    repo_id: str,
    revision: str,
    source_path: str,
    file_format: str,
    expected_columns: list[str],
    expected_rows: int,
    artifact_class: str,
    expected_inventory_problems: list[str],
    reference_path_column: str | None = None,
    card_manifest_path: Path | None = None,
    card_summary_path: Path | None = None,
    source_card_path: Path | None = None,
    required_card_text: list[str] | None = None,
) -> dict[str, Any]:
    if file_format not in {"csv", "parquet"}:
        raise ValueError("unsupported table format")
    if artifact_class not in ARTIFACT_CLASSES:
        raise ValueError("unsupported artifact class")
    if expected_rows <= 0 or not expected_columns:
        raise ValueError("expected rows and columns are required")
    if len(expected_columns) != len(set(expected_columns)):
        raise ValueError("expected columns are duplicated")
    if len(expected_inventory_problems) != len(set(expected_inventory_problems)):
        raise ValueError("expected inventory problems are duplicated")

    inventory = load_json(inventory_path)
    problems = sorted(inventory.get("problems") or [])
    if inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory repo ID mismatch")
    if inventory.get("requested_revision") != revision or inventory.get(
        "resolved_revision"
    ) != revision:
        raise ValueError("repository inventory revision mismatch")
    expected_status = "blocked" if expected_inventory_problems else "verified"
    if inventory.get("status") != expected_status or problems != sorted(
        expected_inventory_problems
    ):
        raise ValueError("repository inventory status or problems mismatch")
    if inventory.get("license_tags") != []:
        raise ValueError("repository inventory unexpectedly has license tags")
    if inventory.get("audio_file_count") != 0 or inventory.get("audio_files") != []:
        raise ValueError("repository inventory contains standalone audio files")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository inventory payload state changed")

    local_path, payload_summary = validate_retrieval(
        inventory_path,
        inventory,
        payload_manifest_path,
        payload_summary_path,
        repo_id,
        revision,
        source_path,
        expected_inventory_problems,
    )
    columns, rows, column_types = read_table(local_path, file_format)
    if columns != expected_columns:
        raise ValueError("tabular payload columns mismatch")
    if len(rows) != expected_rows:
        raise ValueError("tabular payload row count mismatch")

    reference_paths: list[str] = []
    if reference_path_column is not None:
        if reference_path_column not in expected_columns:
            raise ValueError("reference path column is absent")
        for row_number, row in enumerate(rows, 1):
            value = row.get(reference_path_column)
            if not isinstance(value, str) or not re.fullmatch(r"[^/].*\.wav", value):
                raise ValueError(f"row {row_number} has an invalid audio reference path")
            path = PurePosixPath(value)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"row {row_number} has an unsafe audio reference path")
            reference_paths.append(value)
        if len(reference_paths) != len(set(reference_paths)):
            raise ValueError("audio reference paths are duplicated")
    for column_type in column_types:
        if any(token in column_type for token in ("binary", "struct", "list")):
            raise ValueError("tabular payload contains a possible embedded-media column")

    score_distribution: dict[str, int] | None = None
    systems: list[str] | None = None
    listeners: list[str] | None = None
    if artifact_class == "mos_ratings":
        required = {"listener", "system", "sid", "score"}
        if not required.issubset(expected_columns):
            raise ValueError("MOS ratings schema is missing required columns")
        scores: Counter[str] = Counter()
        for row_number, row in enumerate(rows, 1):
            match = re.search(r"([1-5])\s*$", str(row.get("score") or ""))
            if not match:
                raise ValueError(f"row {row_number} has an invalid MOS score")
            if any(not str(row.get(field) or "").strip() for field in required - {"score"}):
                raise ValueError(f"row {row_number} has incomplete MOS identity fields")
            scores[match.group(1)] += 1
        score_distribution = dict(sorted(scores.items()))
        systems = sorted({str(row["system"]) for row in rows})
        listeners = sorted({str(row["listener"]) for row in rows})

    card_values = (card_manifest_path, card_summary_path, source_card_path)
    if any(value is not None for value in card_values) != all(
        value is not None for value in card_values
    ):
        raise ValueError("source-card inputs must be supplied together")
    card_evidence = None
    if source_card_path is not None:
        assert card_manifest_path is not None and card_summary_path is not None
        card_evidence = validate_card(
            inventory_path,
            inventory,
            card_manifest_path,
            card_summary_path,
            source_card_path,
            repo_id,
            revision,
            required_card_text or [],
        )
    elif required_card_text:
        raise ValueError("required card text needs source-card inputs")

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "verified_small_tabular_artifact_no_audio_excluded",
        "auditor_version": AUDIT_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "artifact_class": artifact_class,
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "repository_inventory_problems": problems,
        "repository_audio_file_count": 0,
        "repository_license_tag_status": "absent",
        "payload_source_path": source_path,
        "payload_local_path": str(local_path.resolve()),
        "payload_sha256": sha256_file(local_path),
        "payload_bytes": local_path.stat().st_size,
        "payload_manifest_sha256": sha256_file(payload_manifest_path),
        "payload_summary_sha256": sha256_file(payload_summary_path),
        "payload_format": file_format,
        "payload_columns": columns,
        "payload_column_types": column_types,
        "payload_rows": len(rows),
        "payload_reference_path_column": reference_path_column,
        "payload_reference_audio_paths": len(reference_paths),
        "payload_embedded_audio_columns": 0,
        "source_card_evidence": card_evidence,
        "mos_score_distribution": score_distribution,
        "mos_systems": systems,
        "mos_listeners": listeners,
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The complete bounded tabular payload contains ratings or reference paths, not "
            "embedded audio, and the repository inventory has no standalone audio files. "
            "It is not an additive queryable TTS audio source, so all corpus-hour totals remain zero."
        ),
        "retrieval_counted_hours": payload_summary.get("counted_hours"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--payload-manifest", type=Path, required=True)
    parser.add_argument("--payload-summary", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--source-path", required=True)
    parser.add_argument("--format", choices=("csv", "parquet"), required=True)
    parser.add_argument("--expected-column", action="append", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument("--artifact-class", choices=tuple(sorted(ARTIFACT_CLASSES)), required=True)
    parser.add_argument("--expected-inventory-problem", action="append", default=[])
    parser.add_argument("--reference-path-column")
    parser.add_argument("--card-manifest", type=Path)
    parser.add_argument("--card-summary", type=Path)
    parser.add_argument("--source-card", type=Path)
    parser.add_argument("--required-card-text", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.inventory,
        args.payload_manifest,
        args.payload_summary,
        args.repo_id,
        args.revision,
        args.source_path,
        args.format,
        args.expected_column,
        args.expected_rows,
        args.artifact_class,
        args.expected_inventory_problem,
        args.reference_path_column,
        args.card_manifest,
        args.card_summary,
        args.source_card,
        args.required_card_text,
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
