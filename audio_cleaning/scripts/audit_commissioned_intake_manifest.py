#!/usr/bin/env python3
"""Audit commissioned Nepali recording metadata before quality processing."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDITOR_VERSION = "commissioned_intake_manifest_auditor_v3"
REQUIRED_KEYS = {
    "segment_id",
    "collection_lot_id",
    "session_id",
    "speaker_id",
    "speaker_identity_scope",
    "gender_self_reported",
    "language",
    "recorded_at",
    "start_sec",
    "end_sec",
    "duration_sec",
    "audio_object_path",
    "audio_object_sha256",
    "pcm_sha256",
    "sample_rate",
    "channels",
    "bit_depth",
    "container",
    "single_speaker",
    "transcript_status",
    "transcript_text_sha256",
    "prompt_id",
    "prompt_revision",
    "prompt_source",
    "prompt_license",
    "prompt_rights_evidence_id",
    "prompt_text_sha256",
    "speaker_release_id",
    "speaker_release_revision",
    "adult_age_verified",
    "compensation_record_id",
    "withdrawal_policy_id",
    "rights_package_id",
    "recording_authorization_id",
    "session_environment_log_id",
    "vendor_chain_id",
    "pii_status",
    "source_manifest_revision",
}
GENDER_VALUES = {"F", "M", "X", "undisclosed", "unknown"}
TRANSCRIPT_STATUSES = {"prompt_exact", "human_corrected"}
PII_STATUSES = {"none", "redacted"}
CONTAINERS = {"flac", "wav"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_sha256(value: Any) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def is_safe_relative_path(value: Any) -> bool:
    text = str(value or "").strip()
    if not text or "://" in text or "\\" in text:
        return False
    path = PurePosixPath(text)
    return not path.is_absolute() and all(part not in {"", ".", ".."} for part in path.parts)


def has_timezone(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def read_prompt_index(
    path: Path, expected_sha256: str
) -> tuple[dict[str, dict[str, Any]], str]:
    actual_sha256 = sha256_file(path)
    if not is_sha256(expected_sha256) or expected_sha256 != actual_sha256:
        raise ValueError(
            f"prompt manifest SHA-256 mismatch: expected {expected_sha256}, "
            f"got {actual_sha256}"
        )
    prompts: dict[str, dict[str, Any]] = {}
    required = {
        "prompt_id",
        "prompt_revision",
        "text_sha256",
        "source_locator",
        "license",
        "rights_evidence_id",
    }
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            missing = sorted(required - row.keys())
            if missing:
                raise ValueError(f"{path}:{line_number}: missing prompt keys {missing}")
            prompt_id = str(row.get("prompt_id") or "").strip()
            if not prompt_id:
                raise ValueError(f"{path}:{line_number}: prompt_id is empty")
            if prompt_id in prompts:
                raise ValueError(f"{path}:{line_number}: duplicate prompt_id {prompt_id!r}")
            prompts[prompt_id] = row
    if not prompts:
        raise ValueError(f"{path}: prompt manifest is empty")
    return prompts, actual_sha256


def read_rights_index(
    path: Path, expected_sha256: str
) -> tuple[dict[str, dict[str, Any]], str]:
    actual_sha256 = sha256_file(path)
    if not is_sha256(expected_sha256) or expected_sha256 != actual_sha256:
        raise ValueError(
            f"rights ledger SHA-256 mismatch: expected {expected_sha256}, "
            f"got {actual_sha256}"
        )
    rights_by_speaker: dict[str, dict[str, Any]] = {}
    required = {
        "speaker_id",
        "speaker_release_id",
        "speaker_release_revision",
        "release_executed_at",
        "adult_age_verified",
        "compensation_record_id",
        "withdrawal_policy_id",
        "rights_package_id",
        "vendor_chain_id",
    }
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            missing = sorted(required - row.keys())
            if missing:
                raise ValueError(f"{path}:{line_number}: missing rights keys {missing}")
            speaker_id = str(row.get("speaker_id") or "").strip()
            if not speaker_id:
                raise ValueError(f"{path}:{line_number}: speaker_id is empty")
            if speaker_id in rights_by_speaker:
                raise ValueError(f"{path}:{line_number}: duplicate speaker_id {speaker_id!r}")
            if not has_timezone(row.get("release_executed_at")):
                raise ValueError(f"{path}:{line_number}: invalid release_executed_at")
            rights_by_speaker[speaker_id] = row
    if not rights_by_speaker:
        raise ValueError(f"{path}: rights ledger is empty")
    return rights_by_speaker, actual_sha256


def audit(
    manifest_path: Path,
    prompt_manifest_path: Path,
    prompt_manifest_sha256: str,
    rights_ledger_path: Path,
    rights_ledger_sha256: str,
    duration_tolerance_sec: float = 0.01,
) -> dict[str, Any]:
    if duration_tolerance_sec < 0:
        raise ValueError("duration_tolerance_sec must be non-negative")
    prompts, actual_prompt_manifest_sha256 = read_prompt_index(
        prompt_manifest_path, prompt_manifest_sha256
    )
    rights_by_speaker, actual_rights_ledger_sha256 = read_rights_index(
        rights_ledger_path, rights_ledger_sha256
    )
    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, segment_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": segment_id, "detail": detail})

    segment_ids: set[str] = set()
    pcm_fingerprints: set[str] = set()
    object_paths: set[str] = set()
    seconds_by_speaker: Counter[str] = Counter()
    gender_by_speaker: dict[str, str] = {}
    rows = 0
    resolved_prompt_rows = 0
    resolved_rights_rows = 0
    total_seconds = 0.0

    with manifest_path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{manifest_path}:{line_number}: expected a JSON object")
            rows += 1
            segment_id = str(row.get("segment_id") or "").strip() or f"line:{line_number}"
            missing = sorted(REQUIRED_KEYS - row.keys())
            if missing:
                issue("missing_required_keys", segment_id, str(missing))
                continue

            if segment_id in segment_ids:
                issue("duplicate_segment_id", segment_id, "segment ID appears more than once")
            segment_ids.add(segment_id)

            speaker_id = str(row.get("speaker_id") or "").strip()
            if not speaker_id:
                issue("empty_speaker_id", segment_id, "speaker_id is empty")
            if row.get("speaker_identity_scope") != "collection_global_pseudonymous":
                issue(
                    "insufficient_speaker_identity_scope",
                    segment_id,
                    str(row.get("speaker_identity_scope")),
                )

            for key in ("collection_lot_id", "session_id", "source_manifest_revision"):
                if not str(row.get(key) or "").strip():
                    issue("empty_collection_reference", segment_id, key)
            if not has_timezone(row.get("recorded_at")):
                issue("invalid_recorded_at", segment_id, str(row.get("recorded_at")))

            try:
                start_sec = float(row.get("start_sec"))
                end_sec = float(row.get("end_sec"))
                duration_sec = float(row.get("duration_sec"))
            except (TypeError, ValueError):
                start_sec = end_sec = duration_sec = math.nan
            if (
                not all(math.isfinite(value) for value in (start_sec, end_sec, duration_sec))
                or start_sec < 0
                or end_sec <= start_sec
                or duration_sec <= 0
            ):
                issue("invalid_timing", segment_id, "start/end/duration are invalid")
                duration_sec = 0.0
            elif abs((end_sec - start_sec) - duration_sec) > duration_tolerance_sec:
                issue(
                    "duration_mismatch",
                    segment_id,
                    f"end-start={end_sec - start_sec}, duration={duration_sec}",
                )
            total_seconds += duration_sec
            if speaker_id:
                seconds_by_speaker[speaker_id] += duration_sec

            object_path = str(row.get("audio_object_path") or "").strip()
            if not is_safe_relative_path(object_path):
                issue("unsafe_audio_object_path", segment_id, object_path)
            elif object_path in object_paths:
                issue("duplicate_audio_object_path", segment_id, object_path)
            object_paths.add(object_path)
            if not is_sha256(row.get("audio_object_sha256")):
                issue("invalid_audio_object_sha256", segment_id, str(row.get("audio_object_sha256")))
            pcm_sha256 = str(row.get("pcm_sha256") or "").strip()
            if not is_sha256(pcm_sha256):
                issue("invalid_pcm_sha256", segment_id, pcm_sha256)
            elif pcm_sha256 in pcm_fingerprints:
                issue("duplicate_pcm_sha256", segment_id, pcm_sha256)
            pcm_fingerprints.add(pcm_sha256)

            try:
                sample_rate = int(row.get("sample_rate"))
                channels = int(row.get("channels"))
                bit_depth = int(row.get("bit_depth"))
            except (TypeError, ValueError):
                sample_rate = channels = bit_depth = 0
            if sample_rate < 48000 or channels != 1 or bit_depth < 24:
                issue(
                    "recording_format_below_contract",
                    segment_id,
                    f"sample_rate={sample_rate}, channels={channels}, bit_depth={bit_depth}",
                )
            container = str(row.get("container") or "").lower()
            if container not in CONTAINERS:
                issue("invalid_lossless_container", segment_id, container)
            if row.get("single_speaker") is not True:
                issue("not_single_speaker", segment_id, str(row.get("single_speaker")))

            language = str(row.get("language") or "").strip()
            if language not in {"ne", "ne-NP"}:
                issue("non_nepali_language", segment_id, language)
            transcript_status = str(row.get("transcript_status") or "")
            if transcript_status not in TRANSCRIPT_STATUSES:
                issue("invalid_transcript_status", segment_id, transcript_status)
            transcript_hash = row.get("transcript_text_sha256")
            prompt_hash = row.get("prompt_text_sha256")
            if not is_sha256(transcript_hash):
                issue("invalid_transcript_text_sha256", segment_id, str(transcript_hash))
            if not is_sha256(prompt_hash):
                issue("invalid_prompt_text_sha256", segment_id, str(prompt_hash))
            if transcript_status == "prompt_exact" and transcript_hash != prompt_hash:
                issue("prompt_transcript_hash_mismatch", segment_id, "prompt_exact hashes differ")

            for key in (
                "prompt_id",
                "prompt_revision",
                "prompt_source",
                "prompt_license",
                "prompt_rights_evidence_id",
                "speaker_release_id",
                "speaker_release_revision",
                "compensation_record_id",
                "withdrawal_policy_id",
                "rights_package_id",
                "recording_authorization_id",
                "session_environment_log_id",
                "vendor_chain_id",
            ):
                if not str(row.get(key) or "").strip():
                    issue("empty_rights_or_provenance_reference", segment_id, key)
            prompt_id = str(row.get("prompt_id") or "").strip()
            prompt = prompts.get(prompt_id)
            if prompt is None:
                issue("unknown_prompt_id", segment_id, prompt_id)
            else:
                expected_prompt_values = {
                    "prompt_revision": prompt.get("prompt_revision"),
                    "prompt_text_sha256": prompt.get("text_sha256"),
                    "prompt_source": prompt.get("source_locator"),
                    "prompt_license": prompt.get("license"),
                    "prompt_rights_evidence_id": prompt.get("rights_evidence_id"),
                }
                mismatches = [
                    f"{key}: intake={row.get(key)!r}, prompt={expected!r}"
                    for key, expected in expected_prompt_values.items()
                    if row.get(key) != expected
                ]
                if mismatches:
                    issue("prompt_manifest_mismatch", segment_id, "; ".join(mismatches))
                else:
                    resolved_prompt_rows += 1
            if row.get("adult_age_verified") is not True:
                issue("adult_age_not_verified", segment_id, str(row.get("adult_age_verified")))
            rights = rights_by_speaker.get(speaker_id)
            if rights is None:
                issue("unknown_rights_speaker_id", segment_id, speaker_id)
            else:
                expected_rights_values = {
                    "speaker_release_id": rights.get("speaker_release_id"),
                    "speaker_release_revision": rights.get("speaker_release_revision"),
                    "adult_age_verified": rights.get("adult_age_verified"),
                    "compensation_record_id": rights.get("compensation_record_id"),
                    "withdrawal_policy_id": rights.get("withdrawal_policy_id"),
                    "rights_package_id": rights.get("rights_package_id"),
                    "vendor_chain_id": rights.get("vendor_chain_id"),
                }
                mismatches = [
                    f"{key}: intake={row.get(key)!r}, rights={expected!r}"
                    for key, expected in expected_rights_values.items()
                    if row.get(key) != expected
                ]
                release_executed_at = datetime.fromisoformat(
                    str(rights["release_executed_at"]).replace("Z", "+00:00")
                )
                recorded_at = datetime.fromisoformat(
                    str(row["recorded_at"]).replace("Z", "+00:00")
                ) if has_timezone(row.get("recorded_at")) else None
                if recorded_at is not None and recorded_at < release_executed_at:
                    mismatches.append(
                        "recorded_at precedes release_executed_at: "
                        f"recorded={recorded_at.isoformat()}, "
                        f"release={release_executed_at.isoformat()}"
                    )
                if mismatches:
                    issue("rights_ledger_mismatch", segment_id, "; ".join(mismatches))
                else:
                    resolved_rights_rows += 1
            pii_status = str(row.get("pii_status") or "")
            if pii_status not in PII_STATUSES:
                issue("pii_unresolved", segment_id, pii_status)

            gender = str(row.get("gender_self_reported") or "")
            if gender not in GENDER_VALUES:
                issue("invalid_gender_value", segment_id, gender)
            previous_gender = gender_by_speaker.get(speaker_id)
            if previous_gender is not None and previous_gender != gender:
                issue("inconsistent_speaker_gender", segment_id, f"{previous_gender!r} vs {gender!r}")
            if speaker_id:
                gender_by_speaker[speaker_id] = gender

    def depth(threshold: int, female_only: bool = False) -> int:
        return sum(
            seconds / 3600.0 >= threshold
            and (not female_only or gender_by_speaker.get(speaker_id) == "F")
            for speaker_id, seconds in seconds_by_speaker.items()
        )

    total_issues = sum(issue_counts.values())
    ready = rows > 0 and total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": sha256_file(manifest_path),
        "prompt_manifest": str(prompt_manifest_path.resolve()),
        "prompt_manifest_sha256": actual_prompt_manifest_sha256,
        "prompt_manifest_rows": len(prompts),
        "resolved_prompt_rows": resolved_prompt_rows,
        "rights_ledger": str(rights_ledger_path.resolve()),
        "rights_ledger_sha256": actual_rights_ledger_sha256,
        "rights_ledger_speakers": len(rights_by_speaker),
        "resolved_rights_rows": resolved_rights_rows,
        "rows": rows,
        "unique_segment_ids": len(segment_ids),
        "unique_pcm_fingerprints": len(pcm_fingerprints),
        "gross_recorded_manifest_hours": round(total_seconds / 3600.0, 6),
        "speakers": len(seconds_by_speaker),
        "scorecard_opportunity": {
            "speakers_ge_10h": depth(10),
            "speakers_ge_20h": depth(20),
            "speakers_ge_50h": depth(50),
            "female_speakers_ge_10h": depth(10, True),
            "female_speakers_ge_20h": depth(20, True),
            "female_speakers_ge_50h": depth(50, True),
        },
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_for_audio_object_and_quality_audit": ready,
        "verified_audio_object_hours": 0.0,
        "candidate_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A passed commissioned intake manifest validates metadata only. Hours remain zero "
            "until object hashes, quality, transcript, listening, dedupe, source policy, and "
            "queryable publication audits pass."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--prompt-manifest", type=Path, required=True)
    parser.add_argument("--prompt-manifest-sha256", required=True)
    parser.add_argument("--rights-ledger", type=Path, required=True)
    parser.add_argument("--rights-ledger-sha256", required=True)
    parser.add_argument("--duration-tolerance-sec", type=float, default=0.01)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.manifest,
        args.prompt_manifest,
        args.prompt_manifest_sha256,
        args.rights_ledger,
        args.rights_ledger_sha256,
        args.duration_tolerance_sec,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_for_audio_object_and_quality_audit"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
