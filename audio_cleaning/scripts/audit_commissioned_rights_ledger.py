#!/usr/bin/env python3
"""Audit no-PII speaker releases and rights metadata for commissioned speech."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "commissioned_rights_ledger_auditor_v1"
REQUIRED_KEYS = {
    "speaker_id",
    "speaker_identity_scope",
    "speaker_release_id",
    "speaker_release_revision",
    "release_document_sha256",
    "release_executed_at",
    "release_status",
    "adult_age_verified",
    "age_verification_record_id",
    "compensation_record_id",
    "withdrawal_policy_id",
    "deletion_request_channel_id",
    "rights_package_id",
    "rights_status",
    "recording_authorized",
    "model_training_authorized",
    "tts_and_synthetic_voice_authorized",
    "derivative_audio_authorized",
    "evaluation_authorized",
    "retention_authorized",
    "commercial_use_authorized",
    "redistribution_authorized",
    "privacy_notice_id",
    "private_identity_mapping_policy_id",
    "vendor_chain_id",
    "recording_jurisdiction",
    "storage_and_transfer_terms_id",
    "withdrawal_effect_summary",
    "rights_decision_id",
    "legal_review_id",
    "legal_reviewer_id",
    "legal_reviewed_at",
}
ALLOWED_RIGHTS = {"redistributable", "research_only"}
UNCONDITIONAL_AUTHORIZATIONS = (
    "recording_authorized",
    "model_training_authorized",
    "tts_and_synthetic_voice_authorized",
    "derivative_audio_authorized",
    "evaluation_authorized",
    "retention_authorized",
    "commercial_use_authorized",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_sha256(value: Any) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def parse_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def audit(ledger_path: Path) -> dict[str, Any]:
    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, speaker_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": speaker_id, "detail": detail})

    speaker_ids: set[str] = set()
    release_ids: set[str] = set()
    document_hashes: set[str] = set()
    rights_counts: Counter[str] = Counter()
    legal_reviewers: set[str] = set()
    rows = 0
    with ledger_path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{ledger_path}:{line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{ledger_path}:{line_number}: expected a JSON object")
            rows += 1
            speaker_id = str(row.get("speaker_id") or "").strip() or f"line:{line_number}"
            missing = sorted(REQUIRED_KEYS - row.keys())
            if missing:
                issue("missing_required_keys", speaker_id, str(missing))
                continue
            if speaker_id in speaker_ids:
                issue("duplicate_speaker_id", speaker_id, "speaker appears more than once")
            speaker_ids.add(speaker_id)
            if row.get("speaker_identity_scope") != "collection_global_pseudonymous":
                issue(
                    "invalid_speaker_identity_scope",
                    speaker_id,
                    str(row.get("speaker_identity_scope")),
                )

            release_id = str(row.get("speaker_release_id") or "").strip()
            if not release_id:
                issue("empty_release_id", speaker_id, "speaker_release_id is empty")
            elif release_id in release_ids:
                issue("duplicate_release_id", speaker_id, release_id)
            release_ids.add(release_id)
            if not str(row.get("speaker_release_revision") or "").strip():
                issue("empty_release_revision", speaker_id, "revision is empty")
            document_hash = str(row.get("release_document_sha256") or "")
            if not is_sha256(document_hash):
                issue("invalid_release_document_sha256", speaker_id, document_hash)
            elif document_hash in document_hashes:
                issue("duplicate_release_document_sha256", speaker_id, document_hash)
            document_hashes.add(document_hash)
            if parse_timestamp(row.get("release_executed_at")) is None:
                issue("invalid_release_executed_at", speaker_id, str(row.get("release_executed_at")))
            if row.get("release_status") != "executed":
                issue("release_not_executed", speaker_id, str(row.get("release_status")))

            if row.get("adult_age_verified") is not True:
                issue("adult_age_not_verified", speaker_id, str(row.get("adult_age_verified")))
            for key in (
                "age_verification_record_id",
                "compensation_record_id",
                "withdrawal_policy_id",
                "deletion_request_channel_id",
                "rights_package_id",
                "privacy_notice_id",
                "private_identity_mapping_policy_id",
                "vendor_chain_id",
                "recording_jurisdiction",
                "storage_and_transfer_terms_id",
                "withdrawal_effect_summary",
                "rights_decision_id",
                "legal_review_id",
                "legal_reviewer_id",
            ):
                if not str(row.get(key) or "").strip():
                    issue("empty_rights_reference", speaker_id, key)

            rights_status = str(row.get("rights_status") or "").strip()
            if rights_status not in ALLOWED_RIGHTS:
                issue("invalid_rights_status", speaker_id, rights_status)
            rights_counts[rights_status] += 1
            for key in UNCONDITIONAL_AUTHORIZATIONS:
                if row.get(key) is not True:
                    issue("required_authorization_missing", speaker_id, key)
            redistribution = row.get("redistribution_authorized")
            if not isinstance(redistribution, bool):
                issue("invalid_redistribution_authorization", speaker_id, repr(redistribution))
            elif rights_status == "redistributable" and redistribution is not True:
                issue(
                    "redistributable_without_authorization",
                    speaker_id,
                    "redistribution_authorized is false",
                )

            reviewer_id = str(row.get("legal_reviewer_id") or "").strip()
            if reviewer_id:
                legal_reviewers.add(reviewer_id)
            legal_reviewed_at = parse_timestamp(row.get("legal_reviewed_at"))
            release_executed_at = parse_timestamp(row.get("release_executed_at"))
            if legal_reviewed_at is None:
                issue("invalid_legal_reviewed_at", speaker_id, str(row.get("legal_reviewed_at")))
            elif release_executed_at is not None and legal_reviewed_at < release_executed_at:
                issue(
                    "legal_review_precedes_release",
                    speaker_id,
                    f"release={release_executed_at.isoformat()}, review={legal_reviewed_at.isoformat()}",
                )

    if rows == 0:
        issue("empty_ledger", "<ledger>", "ledger has no rows")
    total_issues = sum(issue_counts.values())
    ready = rows > 0 and total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "ledger": str(ledger_path.resolve()),
        "ledger_sha256": sha256_file(ledger_path),
        "rows": rows,
        "unique_speakers": len(speaker_ids),
        "unique_releases": len(release_ids),
        "unique_release_documents": len(document_hashes),
        "legal_reviewer_count": len(legal_reviewers),
        "rights_status_counts": dict(sorted(rights_counts.items())),
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_for_commissioned_intake": ready,
        "candidate_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A passed no-PII rights ledger verifies release metadata and explicit "
            "authorizations only. It does not prove audio acceptance or count hours."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.ledger)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_for_commissioned_intake"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
