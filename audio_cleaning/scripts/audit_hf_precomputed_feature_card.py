#!/usr/bin/env python3
"""Audit a pinned HF card that exposes precomputed model features, not audio."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


AUDIT_VERSION = "hf_precomputed_feature_card_auditor_v3"
CREDENTIAL_MODES = {"cached_token", "public_unauthenticated"}
ARTIFACT_CLASSES = {
    "model_features_and_token_labels": {
        "audio_status": "precomputed_model_features_not_queryable_audio",
        "description": "precomputed model input features and token labels",
    },
    "codec_tokens": {
        "audio_status": "encoded_codec_tokens_not_queryable_audio",
        "description": "text and encoded codec-token tensors",
    },
    "acoustic_quality_metadata": {
        "audio_status": "acoustic_quality_metadata_not_queryable_audio",
        "description": "text, acoustic measurements, and categorical quality labels",
    },
}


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


def split_front_matter(text: str) -> tuple[str, str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("source card has no YAML front matter")
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return "".join(lines[1:index]), "".join(lines[index + 1 :])
    raise ValueError("source card front matter is not closed")


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    expected_features: list[str],
    expected_rows: int,
    artifact_class: str = "model_features_and_token_labels",
    credential_mode: str = "public_unauthenticated",
) -> dict[str, Any]:
    if expected_rows <= 0:
        raise ValueError("expected rows must be positive")
    if not expected_features or len(expected_features) != len(set(expected_features)):
        raise ValueError("expected features must be nonempty and unique")
    if "audio" in expected_features:
        raise ValueError("precomputed feature contract cannot expect audio")
    if artifact_class not in ARTIFACT_CLASSES:
        raise ValueError("unsupported artifact class")
    if credential_mode not in CREDENTIAL_MODES:
        raise ValueError("unsupported credential mode")
    artifact = ARTIFACT_CLASSES[artifact_class]

    inventory = load_json(inventory_path)
    retrieval_summary = load_json(retrieval_summary_path)
    retrieval_rows = load_jsonl(retrieval_manifest_path)
    if inventory.get("status") != "verified":
        raise ValueError("repository inventory is not verified")
    if inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory repo ID mismatch")
    if inventory.get("requested_revision") != revision or inventory.get(
        "resolved_revision"
    ) != revision:
        raise ValueError("repository inventory revision mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository payload retrieval state changed")
    if inventory.get("license_tags") != []:
        raise ValueError("repository inventory unexpectedly has license tags")
    if inventory.get("audio_file_count") != 0 or inventory.get("audio_files") != []:
        raise ValueError("repository inventory contains standalone audio files")
    if inventory.get("credential_mode") != credential_mode or inventory.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("repository inventory credential contract mismatch")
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
    if retrieval_summary.get("credential_mode") != credential_mode or retrieval_summary.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("support retrieval credential contract mismatch")
    if retrieval_summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("support retrieval does not pin the supplied inventory")
    if retrieval_summary.get("manifest_sha256") != sha256_file(retrieval_manifest_path):
        raise ValueError("support retrieval summary manifest hash mismatch")
    if retrieval_summary.get("files") != 1 or len(retrieval_rows) != 1:
        raise ValueError("support retrieval must contain exactly one file")

    retrieval = retrieval_rows[0]
    if retrieval.get("source_path") != "README.md" or retrieval.get("status") != "verified":
        raise ValueError("support retrieval row is not a verified README.md")
    if retrieval.get("credential_mode") != credential_mode or retrieval.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("support retrieval row credential contract mismatch")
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

    front_matter, body = split_front_matter(source_card_path.read_text(encoding="utf-8"))
    metadata = yaml.safe_load(front_matter)
    if not isinstance(metadata, dict):
        raise ValueError("source card front matter is not a mapping")
    if metadata.get("license") is not None:
        raise ValueError("source card unexpectedly declares a license")
    if body.strip():
        raise ValueError("source card has a nonempty provenance body")
    dataset_info = metadata.get("dataset_info")
    if not isinstance(dataset_info, dict):
        raise ValueError("source card dataset_info is not a mapping")
    features = dataset_info.get("features")
    if not isinstance(features, list) or not all(isinstance(row, dict) for row in features):
        raise ValueError("source card features are invalid")
    feature_names = [str(row.get("name") or "") for row in features]
    if feature_names != expected_features:
        raise ValueError("source card feature names do not match expected precomputed schema")
    if any("audio" in row for row in features):
        raise ValueError("source card contains an audio feature declaration")
    splits = dataset_info.get("splits")
    if not isinstance(splits, list) or not all(isinstance(row, dict) for row in splits):
        raise ValueError("source card splits are invalid")
    split_counts = [int(row.get("num_examples") or 0) for row in splits]
    if not split_counts or any(count <= 0 for count in split_counts):
        raise ValueError("source card split counts are invalid")
    if sum(split_counts) != expected_rows:
        raise ValueError("source card declared row count mismatch")

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "verified_pinned_schema_precomputed_features_no_audio_nonadditive",
        "auditor_version": AUDIT_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "standalone_audio_file_count": 0,
        "payload_retrieval_status": "not_retrieved",
        "payload_schema_verification_status": "pinned_generated_source_card_only",
        "support_retrieval_manifest": str(retrieval_manifest_path.resolve()),
        "support_retrieval_manifest_sha256": sha256_file(retrieval_manifest_path),
        "support_retrieval_summary": str(retrieval_summary_path.resolve()),
        "support_retrieval_summary_sha256": sha256_file(retrieval_summary_path),
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_git_blob_sha1": card_blob,
        "source_card_body_nonwhitespace_bytes": 0,
        "source_card_feature_names": feature_names,
        "source_card_split_example_counts": split_counts,
        "source_card_declared_rows": expected_rows,
        "repository_license_tag_status": "absent",
        "source_card_license_status": "absent",
        "artifact_class": artifact_class,
        "audio_representation_status": artifact["audio_status"],
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            f"The exact-revision generated card declares only {artifact['description']}, "
            "while the repository inventory contains no standalone audio files. "
            "The Parquet payload remains unrequested and contributes no queryable TTS audio hours."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--expected-feature", action="append", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    parser.add_argument(
        "--artifact-class",
        choices=tuple(ARTIFACT_CLASSES),
        default="model_features_and_token_labels",
    )
    parser.add_argument(
        "--credential-mode",
        choices=tuple(sorted(CREDENTIAL_MODES)),
        default="public_unauthenticated",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.inventory,
        args.retrieval_manifest,
        args.retrieval_summary,
        args.source_card,
        args.repo_id,
        args.revision,
        args.expected_feature,
        args.expected_rows,
        args.artifact_class,
        args.credential_mode,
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
