#!/usr/bin/env python3
"""Audit a vendor's no-audio Nepali segment manifest before sample retrieval."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDITOR_VERSION = "vendor_no_audio_manifest_auditor_v1"
REQUIRED_KEYS = {
    "segment_id",
    "recording_id",
    "start_sec",
    "end_sec",
    "duration_sec",
    "language",
    "speaker_id",
    "speaker_identity_scope",
    "gender_self_reported",
    "transcript_status",
    "transcript_source_id",
    "transcript_text_sha256",
    "sample_rate",
    "channels",
    "bit_depth",
    "channel_index",
    "segment_audio_fingerprint",
    "parent_object_sha256",
    "single_speaker",
    "overlap_status",
    "rights_package_id",
    "consent_or_lawful_basis_id",
    "pii_status",
    "withdrawal_policy_id",
    "source_manifest_revision",
}
TRANSCRIPT_STATUSES = {"included_human", "included_machine", "unavailable"}
GENDER_VALUES = {"F", "M", "X", "undisclosed", "unknown"}
PII_STATUSES = {"none", "redacted", "contains_pii", "unknown"}
OVERLAP_STATUSES = {"none", "overlap", "unknown"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_sha256(value: Any) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def audit(manifest_path: Path, duration_tolerance_sec: float = 0.01) -> dict[str, Any]:
    if duration_tolerance_sec < 0:
        raise ValueError("duration_tolerance_sec must be non-negative")
    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, segment_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": segment_id, "detail": detail})

    segment_ids: set[str] = set()
    fingerprints: set[str] = set()
    interval_keys: set[tuple[str, float, float, int]] = set()
    seconds_by_speaker: Counter[str] = Counter()
    gender_by_speaker: dict[str, str] = {}
    transcript_counts: Counter[str] = Counter()
    pii_counts: Counter[str] = Counter()
    language_counts: Counter[str] = Counter()
    rows = 0
    total_seconds = 0.0

    with manifest_path.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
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

            recording_id = str(row.get("recording_id") or "").strip()
            speaker_id = str(row.get("speaker_id") or "").strip()
            if not recording_id:
                issue("empty_recording_id", segment_id, "recording_id is empty")
            if not speaker_id:
                issue("empty_speaker_id", segment_id, "speaker_id is empty")
            if row.get("speaker_identity_scope") != "dataset_global_pseudonymous":
                issue(
                    "insufficient_speaker_identity_scope",
                    segment_id,
                    str(row.get("speaker_identity_scope")),
                )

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
            try:
                channel_index = int(row.get("channel_index"))
                channels = int(row.get("channels"))
                sample_rate = int(row.get("sample_rate"))
                bit_depth = int(row.get("bit_depth"))
            except (TypeError, ValueError):
                channel_index = channels = sample_rate = bit_depth = 0
            if channels <= 0 or channel_index < 0 or channel_index >= channels:
                issue("invalid_channel", segment_id, f"index={channel_index}, channels={channels}")
            if sample_rate <= 0 or bit_depth <= 0:
                issue(
                    "invalid_audio_format",
                    segment_id,
                    f"sample_rate={sample_rate}, bit_depth={bit_depth}",
                )
            interval_key = (recording_id, start_sec, end_sec, channel_index)
            if interval_key in interval_keys:
                issue("duplicate_recording_interval", segment_id, str(interval_key))
            interval_keys.add(interval_key)

            fingerprint = str(row.get("segment_audio_fingerprint") or "").strip()
            if not fingerprint:
                issue("empty_segment_fingerprint", segment_id, "fingerprint is empty")
            elif fingerprint in fingerprints:
                issue("duplicate_segment_fingerprint", segment_id, fingerprint)
            fingerprints.add(fingerprint)
            if not is_sha256(row.get("parent_object_sha256")):
                issue(
                    "invalid_parent_object_sha256",
                    segment_id,
                    str(row.get("parent_object_sha256")),
                )

            language = str(row.get("language") or "").strip()
            language_counts[language] += 1
            if language not in {"ne", "ne-NP"}:
                issue("non_nepali_language", segment_id, language)
            transcript_status = str(row.get("transcript_status") or "")
            transcript_counts[transcript_status] += 1
            if transcript_status not in TRANSCRIPT_STATUSES:
                issue("invalid_transcript_status", segment_id, transcript_status)
            elif transcript_status == "unavailable":
                issue("transcript_unavailable", segment_id, transcript_status)
            else:
                if not str(row.get("transcript_source_id") or "").strip():
                    issue("empty_transcript_source", segment_id, transcript_status)
                if not is_sha256(row.get("transcript_text_sha256")):
                    issue(
                        "invalid_transcript_text_sha256",
                        segment_id,
                        str(row.get("transcript_text_sha256")),
                    )

            gender = str(row.get("gender_self_reported") or "")
            if gender not in GENDER_VALUES:
                issue("invalid_gender_value", segment_id, gender)
            previous_gender = gender_by_speaker.get(speaker_id)
            if previous_gender is not None and previous_gender != gender:
                issue(
                    "inconsistent_speaker_gender",
                    segment_id,
                    f"{previous_gender!r} vs {gender!r}",
                )
            if speaker_id:
                gender_by_speaker[speaker_id] = gender

            if row.get("single_speaker") is not True:
                issue("not_single_speaker", segment_id, str(row.get("single_speaker")))
            overlap = str(row.get("overlap_status") or "")
            if overlap not in OVERLAP_STATUSES:
                issue("invalid_overlap_status", segment_id, overlap)
            elif overlap != "none":
                issue("speech_overlap_unresolved", segment_id, overlap)
            pii = str(row.get("pii_status") or "")
            pii_counts[pii] += 1
            if pii not in PII_STATUSES:
                issue("invalid_pii_status", segment_id, pii)
            elif pii not in {"none", "redacted"}:
                issue("pii_unresolved", segment_id, pii)
            for key in (
                "rights_package_id",
                "consent_or_lawful_basis_id",
                "withdrawal_policy_id",
                "source_manifest_revision",
            ):
                if not str(row.get(key) or "").strip():
                    issue("empty_governance_reference", segment_id, key)

            total_seconds += duration_sec
            if speaker_id:
                seconds_by_speaker[speaker_id] += duration_sec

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
        "rows": rows,
        "unique_segment_ids": len(segment_ids),
        "unique_segment_fingerprints": len(fingerprints),
        "gross_manifest_hours": round(total_seconds / 3600.0, 6),
        "speakers": len(seconds_by_speaker),
        "scorecard_opportunity": {
            "speakers_ge_10h": depth(10),
            "speakers_ge_20h": depth(20),
            "speakers_ge_50h": depth(50),
            "female_speakers_ge_10h": depth(10, True),
            "female_speakers_ge_20h": depth(20, True),
            "female_speakers_ge_50h": depth(50, True),
        },
        "language_counts": dict(sorted(language_counts.items())),
        "transcript_status_counts": dict(sorted(transcript_counts.items())),
        "pii_status_counts": dict(sorted(pii_counts.items())),
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_for_bounded_sample_diligence": ready,
        "retrieved_audio_hours": 0.0,
        "candidate_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A passed no-audio manifest supports diligence only. Claimed and manifest hours "
            "count zero until delivery, rights approval, audio verification, dedupe, quality, "
            "listening review, and publication gates pass."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--duration-tolerance-sec", type=float, default=0.01)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.manifest, args.duration_tolerance_sec)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_for_bounded_sample_diligence"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
