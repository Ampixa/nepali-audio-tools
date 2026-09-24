#!/usr/bin/env python3
"""Audit a pinned HF ASR benchmark whose payload contains no audio."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


AUDIT_VERSION = "hf_asr_benchmark_no_audio_audit_v1"
MODELS = (
    "conformer_hi",
    "indicwav2vec",
    "mms_1b",
    "whisper_medium",
    "whisper_turbo",
    "xlsr_53",
)
TEST_SETS = ("common_voice", "fleurs", "openslr")
EXPECTED_COLUMNS = (
    "utterance_id",
    "reference",
    "hypothesis",
    "wer",
    "cer",
    "model",
    "test_set",
)
EXPECTED_TYPES = (
    "large_string",
    "large_string",
    "large_string",
    "double",
    "double",
    "large_string",
    "large_string",
)
REQUIRED_CARD_TEXT = (
    "Per-utterance reference, hypothesis, WER, and CER",
    "The dataset has 18 parquet files",
    "Audio is **not** redistributed here.",
    "openslr/openslr",
    "google/fleurs",
    "mozilla-foundation/common_voice_17_0",
)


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


def load_discovery_row(path: Path, repo_id: str) -> dict[str, Any]:
    matches = [
        row
        for row in load_jsonl(path)
        if str(row.get("repo_id") or "").casefold() == repo_id.casefold()
    ]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one discovery row for {repo_id}")
    return matches[0]


def expected_payload_paths() -> set[str]:
    return {f"data/{model}-{test_set}.parquet" for model in MODELS for test_set in TEST_SETS}


def validate_card_text(value: str) -> None:
    missing = [text for text in REQUIRED_CARD_TEXT if text not in value]
    if missing:
        raise ValueError(f"source card is missing required declarations: {missing}")


def inspect_parquet(path: Path, expected_model: str, expected_test_set: str) -> int:
    parquet = pq.ParquetFile(path)
    schema = parquet.schema_arrow
    if tuple(schema.names) != EXPECTED_COLUMNS:
        raise ValueError(f"unexpected benchmark schema: {path.name}")
    if tuple(str(field.type) for field in schema) != EXPECTED_TYPES:
        raise ValueError(f"unexpected benchmark column types: {path.name}")
    table = pq.read_table(path, columns=["model", "test_set"])
    if set(table.column("model").to_pylist()) != {expected_model}:
        raise ValueError(f"benchmark model value mismatch: {path.name}")
    if set(table.column("test_set").to_pylist()) != {expected_test_set}:
        raise ValueError(f"benchmark test-set value mismatch: {path.name}")
    return parquet.metadata.num_rows


def validate_manifest_row(
    row: dict[str, Any], expected: dict[str, Any], repo_id: str, revision: str
) -> Path:
    if row.get("status") != "verified":
        raise ValueError("payload retrieval row is not verified")
    if row.get("repo_id") != repo_id or row.get("revision") != revision:
        raise ValueError("payload retrieval row identity mismatch")
    if row.get("source_path") != expected["path"]:
        raise ValueError("payload retrieval row path mismatch")
    if row.get("credential_mode") != "public_unauthenticated":
        raise ValueError("payload retrieval is not public unauthenticated")
    if row.get("credential_value_recorded") is not False:
        raise ValueError("payload retrieval records a credential value")
    if row.get("expected_git_blob_sha1") != expected.get("blob_id"):
        raise ValueError("payload inventory Git blob mismatch")
    if row.get("expected_lfs_sha256") != expected.get("lfs_sha256"):
        raise ValueError("payload inventory LFS digest mismatch")
    if row.get("lfs_pointer_git_blob_sha1") != expected.get("blob_id"):
        raise ValueError("payload LFS pointer verification mismatch")
    if row.get("inventory_git_blob_verification_mode") != (
        "canonical_lfs_pointer_and_content_sha256"
    ):
        raise ValueError("payload LFS verification mode mismatch")
    path = Path(str(row.get("local_path") or ""))
    if not path.is_file() or path.stat().st_size != int(expected.get("size") or -1):
        raise ValueError("payload local file size mismatch")
    if sha256_file(path) != expected.get("lfs_sha256") or row.get(
        "sha256"
    ) != expected.get("lfs_sha256"):
        raise ValueError("payload local SHA-256 mismatch")
    return path


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def audit(
    discovery_path: Path,
    inventory_path: Path,
    card_retrieval_summary_path: Path,
    source_card_path: Path,
    payload_manifest_path: Path,
    payload_summary_path: Path,
    repo_id: str,
    revision: str,
    expected_license: str,
    output: Path,
) -> dict[str, Any]:
    discovery = load_discovery_row(discovery_path, repo_id)
    if discovery.get("revision") != revision:
        raise ValueError("discovery revision mismatch")
    if discovery.get("declared_license") != expected_license:
        raise ValueError("discovery license mismatch")

    inventory = load_json(inventory_path)
    if inventory.get("status") != "verified" or inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory identity or status mismatch")
    if (
        inventory.get("requested_revision") != revision
        or inventory.get("resolved_revision") != revision
    ):
        raise ValueError("repository inventory revision mismatch")
    if expected_license not in (inventory.get("license_tags") or []):
        raise ValueError("repository inventory license mismatch")
    if int(inventory.get("audio_file_count") or 0) != 0 or inventory.get(
        "audio_files"
    ):
        raise ValueError("repository inventory unexpectedly contains direct audio")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository inventory status changed")
    if (
        int(inventory.get("repository_files") or 0)
        != int(discovery.get("repository_files") or -1)
        or int(inventory.get("repository_bytes") or 0)
        != int(discovery.get("repository_bytes") or -1)
    ):
        raise ValueError("repository inventory does not match discovery")

    inventory_rows = {row["path"]: row for row in inventory.get("files") or []}
    payload_paths = expected_payload_paths()
    if set(inventory_rows) != {".gitattributes", "README.md", *payload_paths}:
        raise ValueError("repository inventory does not match benchmark layout")
    if any(not inventory_rows[path].get("lfs_sha256") for path in payload_paths):
        raise ValueError("benchmark payload is not fully LFS digest-bound")

    card_retrieval = load_json(card_retrieval_summary_path)
    if card_retrieval.get("status") != "verified_revision_bound_retrieval":
        raise ValueError("source-card retrieval is not verified")
    if (
        card_retrieval.get("repo_id") != repo_id
        or card_retrieval.get("revision") != revision
        or card_retrieval.get("source_path") != "README.md"
    ):
        raise ValueError("source-card retrieval identity mismatch")
    if (card_retrieval.get("response_headers") or {}).get("x_repo_commit") != revision:
        raise ValueError("source-card response does not confirm the requested commit")
    if card_retrieval.get("credential_mode") != "public_unauthenticated" or (
        card_retrieval.get("credential_value_recorded") is not False
    ):
        raise ValueError("source-card retrieval credential contract mismatch")
    if (
        int(card_retrieval.get("bytes") or 0) != source_card_path.stat().st_size
        or card_retrieval.get("sha256") != sha256_file(source_card_path)
        or git_blob_sha1(source_card_path) != inventory_rows["README.md"].get("blob_id")
    ):
        raise ValueError("source-card content binding mismatch")
    validate_card_text(source_card_path.read_text(encoding="utf-8"))

    payload_summary = load_json(payload_summary_path)
    manifest_rows = load_jsonl(payload_manifest_path)
    if payload_summary.get("status") != "verified":
        raise ValueError("payload retrieval summary is not verified")
    if (
        payload_summary.get("repo_id") != repo_id
        or payload_summary.get("revision") != revision
        or payload_summary.get("collection") != "files"
    ):
        raise ValueError("payload retrieval summary identity mismatch")
    if payload_summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("payload retrieval does not bind the inventory")
    if payload_summary.get("manifest_sha256") != sha256_file(payload_manifest_path):
        raise ValueError("payload retrieval does not bind the manifest")
    if int(payload_summary.get("files") or 0) != len(payload_paths):
        raise ValueError("payload retrieval file count mismatch")
    if set(payload_summary.get("selected_source_paths") or []) != payload_paths:
        raise ValueError("payload retrieval scope mismatch")
    expected_payload_bytes = sum(int(inventory_rows[path]["size"]) for path in payload_paths)
    if int(payload_summary.get("bytes") or 0) != expected_payload_bytes:
        raise ValueError("payload retrieval byte count mismatch")
    if len(manifest_rows) != len(payload_paths):
        raise ValueError("payload manifest row count mismatch")

    manifest_by_path = {row.get("source_path"): row for row in manifest_rows}
    if set(manifest_by_path) != payload_paths:
        raise ValueError("payload manifest paths mismatch")
    rows_by_test_set: Counter[str] = Counter()
    rows_by_model: Counter[str] = Counter()
    for model in MODELS:
        for test_set in TEST_SETS:
            source_path = f"data/{model}-{test_set}.parquet"
            local_path = validate_manifest_row(
                manifest_by_path[source_path], inventory_rows[source_path], repo_id, revision
            )
            row_count = inspect_parquet(local_path, model, test_set)
            rows_by_test_set[test_set] += row_count
            rows_by_model[model] += row_count

    payload_rows = sum(rows_by_model.values())
    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_non_audio_asr_benchmark_excluded",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_id": repo_id,
        "revision": revision,
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": sha256_file(source_card_path),
        "source_card_declared_license": expected_license,
        "source_card_required_declarations": list(REQUIRED_CARD_TEXT),
        "payload_manifest": str(payload_manifest_path.resolve()),
        "payload_manifest_sha256": sha256_file(payload_manifest_path),
        "payload_summary": str(payload_summary_path.resolve()),
        "payload_summary_sha256": sha256_file(payload_summary_path),
        "payload_file_count": len(payload_paths),
        "payload_bytes": expected_payload_bytes,
        "payload_row_count": payload_rows,
        "payload_rows_by_test_set": dict(sorted(rows_by_test_set.items())),
        "payload_rows_by_model": dict(sorted(rows_by_model.items())),
        "payload_schema_columns": list(EXPECTED_COLUMNS),
        "payload_schema_types": list(EXPECTED_TYPES),
        "audio_column_count": 0,
        "audio_payload_status": "absent_inventory_card_and_full_schema_verified",
        "artifact_class": "per_utterance_asr_predictions_and_error_metrics",
        "source_dataset_relationship_status": (
            "references_openslr54_fleurs_and_common_voice_without_redistributing_audio"
        ),
        "payload_download_decision": "complete_small_non_audio_payload_verification",
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "The exact-revision inventory, source card, and all 18 digest-bound Parquet "
            "schemas verify that this repository contains ASR references, hypotheses, and "
            "error metrics but no audio. It is not an additive TTS audio source, so all "
            "corpus-hour totals remain zero."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--card-retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--payload-manifest", type=Path, required=True)
    parser.add_argument("--payload-summary", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-license", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.discovery,
        args.inventory,
        args.card_retrieval_summary,
        args.source_card,
        args.payload_manifest,
        args.payload_summary,
        args.repo_id,
        args.revision,
        args.expected_license,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
