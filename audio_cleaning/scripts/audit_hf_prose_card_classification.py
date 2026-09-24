#!/usr/bin/env python3
"""Classify a revision-pinned HF repository from a substantive prose source card."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "hf_prose_card_classification_auditor_v1"
ARTIFACT_CLASSES = {
    "mixed_internal_staging": {
        "status": "blocked_mixed_staging_rights_provenance_and_overlap_missing",
        "basis": "mixed staging repository with repeated package generations",
    },
    "mixed_openslr_broadcast_corpus": {
        "status": "blocked_internal_recording_rights_and_overlap_missing",
        "basis": "mixed OpenSLR derivative and internal broadcast or podcast corpus",
    },
    "mixed_openslr_common_voice_derivative": {
        "status": "blocked_declared_derivatives_nonadditive_and_parent_rights_missing",
        "basis": "mixed OpenSLR43 and Mozilla Common Voice derivative",
    },
    "slr54_derivative": {
        "status": "blocked_declared_derivative_nonadditive_and_parent_rights_missing",
        "basis": "declared OpenSLR54 derivative",
    },
    "third_party_video_derived": {
        "status": "blocked_third_party_recording_rights_and_voice_consent_missing",
        "basis": "third-party video-derived speech corpus",
    },
    "third_party_media_compilation": {
        "status": "blocked_original_recording_rights_and_source_identity_missing",
        "basis": "third-party podcast, news, parliament, and storytelling compilation",
    },
    "volunteer_recordings": {
        "status": "blocked_voice_consent_and_release_evidence_missing",
        "basis": "volunteer recording corpus without bound release evidence",
    },
    "text_only_sidecar": {
        "status": "verified_declared_text_only_sidecar_no_audio_nonadditive",
        "basis": "text-only transformation sidecar",
    },
}
CREDENTIAL_MODES = {"cached_token", "public_unauthenticated"}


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


def validate_count_specs(specs: list[tuple[str, int]], label: str) -> None:
    names = [name for name, _ in specs]
    if len(names) != len(set(names)) or any(not name or count < 0 for name, count in specs):
        raise ValueError(f"{label} counts must have unique nonempty names and nonnegative values")


def audit(
    inventory_path: Path,
    retrieval_manifest_path: Path,
    retrieval_summary_path: Path,
    source_card_path: Path,
    repo_id: str,
    revision: str,
    artifact_class: str,
    credential_mode: str,
    expected_license_tags: list[str],
    expected_inventory_problems: list[str],
    expected_audio_file_count: int,
    required_card_text: list[str],
    expected_path_prefix_counts: list[tuple[str, int]] | None = None,
    expected_audio_prefix_counts: list[tuple[str, int]] | None = None,
    expected_paths: list[str] | None = None,
    claimed_hours: float | None = None,
) -> dict[str, Any]:
    if artifact_class not in ARTIFACT_CLASSES:
        raise ValueError("unsupported artifact class")
    if credential_mode not in CREDENTIAL_MODES:
        raise ValueError("unsupported credential mode")
    if expected_audio_file_count < 0:
        raise ValueError("expected audio file count must be nonnegative")
    if len(expected_license_tags) != len(set(expected_license_tags)):
        raise ValueError("expected license tags are duplicated")
    if len(expected_inventory_problems) != len(set(expected_inventory_problems)):
        raise ValueError("expected inventory problems are duplicated")
    if not required_card_text or len(required_card_text) != len(set(required_card_text)):
        raise ValueError("required card text must be nonempty and unique")
    path_prefix_counts = expected_path_prefix_counts or []
    audio_prefix_counts = expected_audio_prefix_counts or []
    validate_count_specs(path_prefix_counts, "path-prefix")
    validate_count_specs(audio_prefix_counts, "audio-prefix")
    exact_paths = expected_paths or []
    if len(exact_paths) != len(set(exact_paths)):
        raise ValueError("expected paths are duplicated")
    if claimed_hours is not None and claimed_hours < 0:
        raise ValueError("claimed hours must be nonnegative")

    inventory = load_json(inventory_path)
    problems = sorted(inventory.get("problems") or [])
    expected_status = "blocked" if expected_inventory_problems else "verified"
    if inventory.get("status") != expected_status or problems != sorted(
        expected_inventory_problems
    ):
        raise ValueError("repository inventory status or problems mismatch")
    if inventory.get("repo_id") != repo_id:
        raise ValueError("repository inventory repo ID mismatch")
    if inventory.get("requested_revision") != revision or inventory.get(
        "resolved_revision"
    ) != revision:
        raise ValueError("repository inventory revision mismatch")
    if inventory.get("credential_mode") != credential_mode or inventory.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("repository inventory credential contract mismatch")
    if sorted(inventory.get("license_tags") or []) != sorted(expected_license_tags):
        raise ValueError("repository inventory license tags mismatch")
    if inventory.get("payload_retrieval_status") != "not_retrieved":
        raise ValueError("repository inventory payload state changed")
    files = inventory.get("files")
    audio_files = inventory.get("audio_files")
    if not isinstance(files, list) or not isinstance(audio_files, list):
        raise ValueError("repository inventory files are invalid")
    if inventory.get("audio_file_count") != expected_audio_file_count or len(
        audio_files
    ) != expected_audio_file_count:
        raise ValueError("repository inventory audio file count mismatch")
    support_files = inventory.get("support_files")
    if not isinstance(support_files, list) or len(support_files) != 1:
        raise ValueError("repository inventory must contain one source card")
    support = support_files[0]
    if support.get("path") != "README.md":
        raise ValueError("repository source card is not README.md")

    inventory_paths = [str(row.get("path") or "") for row in files]
    if exact_paths and sorted(inventory_paths) != sorted(exact_paths):
        raise ValueError("repository exact path set mismatch")
    observed_prefix_counts = {
        prefix: sum(path.startswith(prefix) for path in inventory_paths)
        for prefix, _ in path_prefix_counts
    }
    for prefix, count in path_prefix_counts:
        if observed_prefix_counts[prefix] != count:
            raise ValueError(f"repository path-prefix count mismatch: {prefix}")
    audio_paths = [str(row.get("path") or "") for row in audio_files]
    observed_audio_prefix_counts = {
        prefix: sum(path.startswith(prefix) for path in audio_paths)
        for prefix, _ in audio_prefix_counts
    }
    for prefix, count in audio_prefix_counts:
        if observed_audio_prefix_counts[prefix] != count:
            raise ValueError(f"repository audio-prefix count mismatch: {prefix}")

    summary = load_json(retrieval_summary_path)
    retrieval_rows = load_jsonl(retrieval_manifest_path)
    if summary.get("status") != "verified":
        raise ValueError("source-card retrieval is not verified")
    if summary.get("repo_id") != repo_id or summary.get("revision") != revision:
        raise ValueError("source-card retrieval identity mismatch")
    if summary.get("credential_mode") != credential_mode or summary.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("source-card retrieval credential contract mismatch")
    if summary.get("inventory_sha256") != sha256_file(inventory_path):
        raise ValueError("source-card retrieval does not bind inventory")
    if summary.get("manifest_sha256") != sha256_file(retrieval_manifest_path):
        raise ValueError("source-card retrieval does not bind manifest")
    if sorted(summary.get("inventory_problems") or []) != sorted(expected_inventory_problems):
        raise ValueError("source-card retrieval inventory problems mismatch")
    if sorted(summary.get("allowed_inventory_problems") or []) != sorted(
        expected_inventory_problems
    ):
        raise ValueError("source-card retrieval allowed problems mismatch")
    if summary.get("files") != 1 or len(retrieval_rows) != 1:
        raise ValueError("source-card retrieval must contain one row")
    row = retrieval_rows[0]
    if row.get("source_path") != "README.md" or row.get("status") != "verified":
        raise ValueError("source-card retrieval row mismatch")
    if row.get("credential_mode") != credential_mode or row.get(
        "credential_value_recorded"
    ) is not False:
        raise ValueError("source-card retrieval row credential contract mismatch")
    if not source_card_path.is_file() or source_card_path.stat().st_size != int(
        support.get("size") or -1
    ):
        raise ValueError("source-card local file size mismatch")
    card_sha256 = sha256_file(source_card_path)
    card_blob = git_blob_sha1(source_card_path)
    if row.get("sha256") != card_sha256:
        raise ValueError("source-card retrieval SHA-256 mismatch")
    if row.get("expected_git_blob_sha1") != support.get("blob_id") or card_blob != support.get(
        "blob_id"
    ):
        raise ValueError("source-card Git blob mismatch")
    card_text = source_card_path.read_text(encoding="utf-8")
    missing = [text for text in required_card_text if text.casefold() not in card_text.casefold()]
    if missing:
        raise ValueError(f"source card is missing required text: {missing}")

    if artifact_class == "text_only_sidecar":
        if expected_audio_file_count != 0:
            raise ValueError("text-only sidecar cannot contain standalone audio")
        forbidden = {".arrow", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".parquet", ".tar", ".wav"}
        if any(Path(path).suffix.casefold() in forbidden for path in inventory_paths):
            raise ValueError("text-only sidecar contains an audio-bearing payload type")

    artifact = ARTIFACT_CLASSES[artifact_class]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": artifact["status"],
        "auditor_version": AUDIT_VERSION,
        "repo_id": repo_id,
        "revision": revision,
        "artifact_class": artifact_class,
        "classification_basis": artifact["basis"],
        "repository_inventory": str(inventory_path.resolve()),
        "repository_inventory_sha256": sha256_file(inventory_path),
        "repository_files": inventory.get("repository_files"),
        "repository_bytes": inventory.get("repository_bytes"),
        "repository_inventory_problems": problems,
        "repository_license_tags": sorted(expected_license_tags),
        "repository_audio_file_count": expected_audio_file_count,
        "repository_audio_bytes": inventory.get("audio_bytes"),
        "credential_mode": credential_mode,
        "credential_value_recorded": False,
        "source_card": str(source_card_path.resolve()),
        "source_card_sha256": card_sha256,
        "source_card_manifest_sha256": sha256_file(retrieval_manifest_path),
        "source_card_summary_sha256": sha256_file(retrieval_summary_path),
        "required_card_text": required_card_text,
        "expected_path_prefix_counts": dict(path_prefix_counts),
        "expected_audio_prefix_counts": dict(audio_prefix_counts),
        "exact_repository_paths": sorted(exact_paths) if exact_paths else None,
        "claimed_hours": claimed_hours,
        "payload_retrieval_status": "not_retrieved",
        "candidate_audio_hours": 0.0,
        "prior_disjoint_additive_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A pinned inventory and source card do not cure missing original-recording rights, "
            "voice consent, source identity, overlap, quality, or acceptance evidence. Text-only "
            "sidecars contain no queryable audio. All corpus-hour totals remain zero."
        ),
        "file_suffix_counts": dict(sorted(Counter(Path(path).suffix.casefold() for path in inventory_paths).items())),
    }


def parse_count_spec(value: str) -> tuple[str, int]:
    name, separator, count = value.rpartition("=")
    if not separator:
        raise argparse.ArgumentTypeError("expected PREFIX=COUNT")
    try:
        parsed = int(count)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("COUNT must be an integer") from exc
    if not name or parsed < 0:
        raise argparse.ArgumentTypeError("PREFIX must be nonempty and COUNT nonnegative")
    return name, parsed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--retrieval-manifest", type=Path, required=True)
    parser.add_argument("--retrieval-summary", type=Path, required=True)
    parser.add_argument("--source-card", type=Path, required=True)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--artifact-class", choices=tuple(sorted(ARTIFACT_CLASSES)), required=True)
    parser.add_argument("--credential-mode", choices=tuple(sorted(CREDENTIAL_MODES)), required=True)
    parser.add_argument("--expected-license-tag", action="append", default=[])
    parser.add_argument("--expected-inventory-problem", action="append", default=[])
    parser.add_argument("--expected-audio-file-count", type=int, required=True)
    parser.add_argument("--required-card-text", action="append", default=[])
    parser.add_argument("--expected-path-prefix-count", action="append", type=parse_count_spec, default=[])
    parser.add_argument("--expected-audio-prefix-count", action="append", type=parse_count_spec, default=[])
    parser.add_argument("--expected-path", action="append", default=[])
    parser.add_argument("--claimed-hours", type=float)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.inventory,
        args.retrieval_manifest,
        args.retrieval_summary,
        args.source_card,
        args.repo_id,
        args.revision,
        args.artifact_class,
        args.credential_mode,
        args.expected_license_tag,
        args.expected_inventory_problem,
        args.expected_audio_file_count,
        args.required_card_text,
        args.expected_path_prefix_count,
        args.expected_audio_prefix_count,
        args.expected_path,
        args.claimed_hours,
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
