#!/usr/bin/env python3
"""Audit rights, text identity, and split isolation for commissioned prompts."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "commissioned_prompt_manifest_auditor_v1"
REQUIRED_KEYS = {
    "prompt_id",
    "prompt_revision",
    "prompt_set_revision",
    "language",
    "text",
    "text_sha256",
    "normalized_text_sha256",
    "prompt_family_id",
    "split_group_id",
    "intended_split",
    "source_type",
    "source_locator",
    "source_revision",
    "license",
    "rights_status",
    "rights_evidence_id",
    "rights_policy_version",
    "attribution",
    "text_language_review_status",
    "pii_review_status",
    "content_safety_review_status",
    "prompt_review_id",
    "prompt_reviewer_id",
    "prompt_reviewed_at",
    "prompt_review_protocol_version",
    "prompt_review_protocol_sha256",
    "estimated_duration_sec",
}
SPLITS = {"train", "dev", "test"}
SOURCE_TYPES = {"commissioned_original", "owned", "public_domain", "licensed"}
COUNTABLE_RIGHTS = {"redistributable", "research_only"}
REVIEW_PASS = "human_pass"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def is_sha256(value: Any) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def has_timezone(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def read_protocols(paths: list[Path]) -> dict[str, dict[str, str]]:
    protocols: dict[str, dict[str, str]] = {}
    versions: dict[str, str] = {}
    for path in paths:
        sha256 = sha256_file(path)
        try:
            protocol = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}: invalid review protocol JSON: {exc.msg}") from exc
        if not isinstance(protocol, dict):
            raise ValueError(f"{path}: review protocol must be a JSON object")
        version = str(protocol.get("version") or "").strip()
        if not version:
            raise ValueError(f"{path}: review protocol version is empty")
        prior_sha256 = versions.get(version)
        if prior_sha256 and prior_sha256 != sha256:
            raise ValueError(
                f"review protocol version {version!r} resolves to multiple SHA-256 values"
            )
        versions[version] = sha256
        protocols[sha256] = {
            "path": str(path.resolve()),
            "sha256": sha256,
            "version": version,
        }
    return protocols


def audit(
    manifest_path: Path,
    minimum_duration_sec: float = 1.0,
    maximum_duration_sec: float = 30.0,
    review_protocol_paths: list[Path] | None = None,
) -> dict[str, Any]:
    if minimum_duration_sec <= 0:
        raise ValueError("minimum_duration_sec must be positive")
    if maximum_duration_sec < minimum_duration_sec:
        raise ValueError("maximum_duration_sec must be at least minimum_duration_sec")
    protocol_artifacts = read_protocols(review_protocol_paths or [])

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, prompt_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": prompt_id, "detail": detail})

    prompt_ids: set[str] = set()
    prompt_review_ids: set[str] = set()
    exact_hashes: set[str] = set()
    normalized_hashes: set[str] = set()
    split_by_group: dict[str, str] = {}
    rows_by_split: Counter[str] = Counter()
    seconds_by_split: Counter[str] = Counter()
    rows_by_source_type: Counter[str] = Counter()
    rows_by_rights: Counter[str] = Counter()
    rows = 0
    total_seconds = 0.0

    with manifest_path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{manifest_path}:{line_number}: invalid JSON: {exc.msg}"
                ) from exc
            if not isinstance(row, dict):
                raise ValueError(f"{manifest_path}:{line_number}: expected a JSON object")
            rows += 1
            prompt_id = str(row.get("prompt_id") or "").strip() or f"line:{line_number}"
            missing = sorted(REQUIRED_KEYS - row.keys())
            if missing:
                issue("missing_required_keys", prompt_id, str(missing))
                continue

            if prompt_id in prompt_ids:
                issue("duplicate_prompt_id", prompt_id, "prompt ID appears more than once")
            prompt_ids.add(prompt_id)
            for key in (
                "prompt_revision",
                "prompt_set_revision",
                "prompt_family_id",
                "split_group_id",
                "source_locator",
                "source_revision",
                "license",
                "rights_evidence_id",
                "rights_policy_version",
                "attribution",
            ):
                if not str(row.get(key) or "").strip():
                    issue("empty_provenance_or_rights_reference", prompt_id, key)

            prompt_review_id = str(row.get("prompt_review_id") or "").strip()
            if not prompt_review_id:
                issue("empty_prompt_review_id", prompt_id, "prompt_review_id is empty")
            elif prompt_review_id in prompt_review_ids:
                issue("duplicate_prompt_review_id", prompt_id, prompt_review_id)
            prompt_review_ids.add(prompt_review_id)
            if not str(row.get("prompt_reviewer_id") or "").strip():
                issue("empty_prompt_reviewer_id", prompt_id, "prompt_reviewer_id is empty")
            if not has_timezone(row.get("prompt_reviewed_at")):
                issue("invalid_prompt_reviewed_at", prompt_id, str(row.get("prompt_reviewed_at")))
            protocol_version = str(row.get("prompt_review_protocol_version") or "").strip()
            protocol_sha256 = str(row.get("prompt_review_protocol_sha256") or "").strip().lower()
            if not protocol_version:
                issue("empty_prompt_review_protocol", prompt_id, "version is empty")
            if not is_sha256(protocol_sha256):
                issue("invalid_prompt_review_protocol_sha256", prompt_id, protocol_sha256)
            elif protocol_sha256 not in protocol_artifacts:
                issue("unknown_prompt_review_protocol_sha256", prompt_id, protocol_sha256)
            elif protocol_artifacts[protocol_sha256]["version"] != protocol_version:
                issue(
                    "prompt_review_protocol_version_mismatch",
                    prompt_id,
                    f"manifest={protocol_version!r}, artifact={protocol_artifacts[protocol_sha256]['version']!r}",
                )

            language = str(row.get("language") or "").strip()
            if language not in {"ne", "ne-NP"}:
                issue("non_nepali_language", prompt_id, language)

            text = row.get("text")
            if not isinstance(text, str) or not text.strip():
                issue("empty_prompt_text", prompt_id, repr(text))
                text = ""
            normalized = normalize_text(text)
            actual_exact_hash = text_sha256(text)
            actual_normalized_hash = text_sha256(normalized)
            declared_exact_hash = str(row.get("text_sha256") or "")
            declared_normalized_hash = str(row.get("normalized_text_sha256") or "")
            if not is_sha256(declared_exact_hash) or declared_exact_hash != actual_exact_hash:
                issue(
                    "text_sha256_mismatch",
                    prompt_id,
                    f"declared={declared_exact_hash}, actual={actual_exact_hash}",
                )
            if (
                not is_sha256(declared_normalized_hash)
                or declared_normalized_hash != actual_normalized_hash
            ):
                issue(
                    "normalized_text_sha256_mismatch",
                    prompt_id,
                    f"declared={declared_normalized_hash}, actual={actual_normalized_hash}",
                )
            if actual_exact_hash in exact_hashes:
                issue("duplicate_exact_prompt_text", prompt_id, actual_exact_hash)
            exact_hashes.add(actual_exact_hash)
            if actual_normalized_hash in normalized_hashes:
                issue("duplicate_normalized_prompt_text", prompt_id, actual_normalized_hash)
            normalized_hashes.add(actual_normalized_hash)

            intended_split = str(row.get("intended_split") or "").strip()
            if intended_split not in SPLITS:
                issue("invalid_intended_split", prompt_id, intended_split)
            else:
                rows_by_split[intended_split] += 1
            split_group = str(row.get("split_group_id") or "").strip()
            prior_split = split_by_group.get(split_group)
            if split_group and prior_split is not None and prior_split != intended_split:
                issue(
                    "split_group_leakage",
                    prompt_id,
                    f"group={split_group!r}, prior={prior_split!r}, current={intended_split!r}",
                )
            elif split_group:
                split_by_group[split_group] = intended_split

            source_type = str(row.get("source_type") or "").strip()
            if source_type not in SOURCE_TYPES:
                issue("invalid_source_type", prompt_id, source_type)
            rows_by_source_type[source_type] += 1
            rights_status = str(row.get("rights_status") or "").strip()
            if rights_status not in COUNTABLE_RIGHTS:
                issue("prompt_rights_not_countable", prompt_id, rights_status)
            rows_by_rights[rights_status] += 1

            for key in (
                "text_language_review_status",
                "pii_review_status",
                "content_safety_review_status",
            ):
                if row.get(key) != REVIEW_PASS:
                    issue("human_prompt_review_not_passed", prompt_id, f"{key}={row.get(key)!r}")

            try:
                duration_sec = float(row.get("estimated_duration_sec"))
            except (TypeError, ValueError):
                duration_sec = math.nan
            if (
                not math.isfinite(duration_sec)
                or duration_sec < minimum_duration_sec
                or duration_sec > maximum_duration_sec
            ):
                issue(
                    "estimated_duration_out_of_range",
                    prompt_id,
                    str(row.get("estimated_duration_sec")),
                )
                duration_sec = 0.0
            total_seconds += duration_sec
            if intended_split in SPLITS:
                seconds_by_split[intended_split] += duration_sec

    if rows == 0:
        issue("empty_manifest", "<manifest>", "manifest has no rows")
    total_issues = sum(issue_counts.values())
    ready = rows > 0 and total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": sha256_file(manifest_path),
        "rows": rows,
        "unique_prompt_ids": len(prompt_ids),
        "unique_prompt_review_ids": len(prompt_review_ids),
        "unique_exact_text_hashes": len(exact_hashes),
        "unique_normalized_text_hashes": len(normalized_hashes),
        "estimated_prompt_hours": round(total_seconds / 3600.0, 6),
        "rows_by_split": dict(sorted(rows_by_split.items())),
        "estimated_hours_by_split": {
            key: round(seconds / 3600.0, 6)
            for key, seconds in sorted(seconds_by_split.items())
        },
        "rows_by_source_type": dict(sorted(rows_by_source_type.items())),
        "rows_by_rights_status": dict(sorted(rows_by_rights.items())),
        "review_protocols": [
            protocol_artifacts[key] for key in sorted(protocol_artifacts)
        ],
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_for_recording_assignment": ready,
        "candidate_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A passed prompt manifest validates prompt identity, review, rights, and split "
            "metadata only. Estimated prompt duration is planning opportunity and never "
            "counts as recorded or final-accepted audio."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--minimum-duration-sec", type=float, default=1.0)
    parser.add_argument("--maximum-duration-sec", type=float, default=30.0)
    parser.add_argument(
        "--review-protocol", type=Path, action="append", required=True
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.manifest,
        args.minimum_duration_sec,
        args.maximum_duration_sec,
        args.review_protocol,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_for_recording_assignment"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
