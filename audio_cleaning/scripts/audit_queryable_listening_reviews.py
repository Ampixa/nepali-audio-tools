#!/usr/bin/env python3
"""Audit final queryable rows against a provenance-bearing listening ledger."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


AUDITOR_VERSION = "queryable_listening_review_auditor_v5"
SEGMENT_COLUMNS = {"id", "acceptance_status", "review_status", "final_accepted"}
REVIEW_REQUIRED_KEYS = {
    "review_id",
    "segment_id",
    "reviewer_id",
    "reviewed_at",
    "review_protocol_version",
    "review_protocol_sha256",
    "full_playback_confirmed",
    "review_status",
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
}
REVIEW_STATUSES = {"human_pass", "human_reject"}
LABEL_KEYS = ("label_audio_clean", "label_text_match", "label_single_speaker")
OPTIONAL_LABEL_KEYS = ("label_speaker_suitable_tts",)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_timestamp(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def parse_sha256(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 64 and all(c in "0123456789abcdef" for c in text)


def read_reviews(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            missing = sorted(REVIEW_REQUIRED_KEYS - row.keys())
            if missing:
                raise ValueError(f"{path}:{line_number}: missing keys {missing}")
            row["_line_number"] = line_number
            rows.append(row)
    return rows


def read_protocols(paths: list[Path]) -> dict[str, dict[str, str]]:
    protocols: dict[str, dict[str, str]] = {}
    versions: dict[str, str] = {}
    for path in paths:
        sha256 = sha256_file(path)
        try:
            protocol = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}: invalid protocol JSON: {exc.msg}") from exc
        if not isinstance(protocol, dict):
            raise ValueError(f"{path}: protocol must be a JSON object")
        version = str(protocol.get("version") or "").strip()
        if not version:
            raise ValueError(f"{path}: protocol version is empty")
        prior_sha256 = versions.get(version)
        if prior_sha256 and prior_sha256 != sha256:
            raise ValueError(
                f"protocol version {version!r} resolves to multiple SHA-256 values"
            )
        versions[version] = sha256
        protocols[sha256] = {
            "path": str(path.resolve()),
            "sha256": sha256,
            "version": version,
        }
    return protocols


def audit(
    segments_path: Path,
    review_ledger_path: Path,
    expected_segments_sha256: str | None = None,
    expected_review_ledger_sha256: str | None = None,
    minimum_passes: int = 1,
    batch_size: int = 65_536,
    review_protocol_paths: list[Path] | None = None,
) -> dict[str, Any]:
    if minimum_passes <= 0:
        raise ValueError("minimum_passes must be positive")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    segments_sha256 = sha256_file(segments_path)
    review_ledger_sha256 = sha256_file(review_ledger_path)
    protocol_artifacts = read_protocols(review_protocol_paths or [])
    if expected_segments_sha256 and segments_sha256 != expected_segments_sha256:
        raise ValueError(
            f"sha256 mismatch for {segments_path}: expected {expected_segments_sha256}, "
            f"got {segments_sha256}"
        )
    if (
        expected_review_ledger_sha256
        and review_ledger_sha256 != expected_review_ledger_sha256
    ):
        raise ValueError(
            f"sha256 mismatch for {review_ledger_path}: expected "
            f"{expected_review_ledger_sha256}, got {review_ledger_sha256}"
        )

    parquet = pq.ParquetFile(segments_path)
    missing_columns = sorted(SEGMENT_COLUMNS - set(parquet.schema_arrow.names))
    if missing_columns:
        raise ValueError(f"segment index is missing required columns: {missing_columns}")

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, item_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": item_id, "detail": detail})

    segments: dict[str, dict[str, Any]] = {}
    for batch in parquet.iter_batches(batch_size=batch_size, columns=sorted(SEGMENT_COLUMNS)):
        for row in batch.to_pylist():
            segment_id = str(row.get("id") or "").strip()
            if not segment_id:
                issue("empty_segment_id", "<unknown>", "segment ID is empty")
                continue
            if segment_id in segments:
                issue("duplicate_segment_id", segment_id, "segment appears more than once")
            segments[segment_id] = row

    review_rows = read_reviews(review_ledger_path)
    seen_review_ids: set[str] = set()
    seen_reviewer_segments: set[tuple[str, str]] = set()
    review_counts: dict[str, Counter[str]] = defaultdict(Counter)
    reviewers: Counter[str] = Counter()
    protocols: Counter[str] = Counter()
    full_playback_confirmed_rows = 0
    for row in review_rows:
        line_number = int(row["_line_number"])
        review_id = str(row.get("review_id") or "").strip()
        segment_id = str(row.get("segment_id") or "").strip()
        reviewer_id = str(row.get("reviewer_id") or "").strip()
        protocol = str(row.get("review_protocol_version") or "").strip()
        item_id = review_id or f"review_line:{line_number}"
        if not review_id:
            issue("empty_review_id", item_id, "review_id is empty")
        elif review_id in seen_review_ids:
            issue("duplicate_review_id", item_id, review_id)
        seen_review_ids.add(review_id)
        if not segment_id:
            issue("empty_review_segment_id", item_id, "segment_id is empty")
        elif segment_id not in segments:
            issue("unknown_review_segment_id", item_id, segment_id)
        if not reviewer_id:
            issue("empty_reviewer_id", item_id, "reviewer_id is empty")
        reviewer_segment = (reviewer_id, segment_id)
        if reviewer_id and segment_id and reviewer_segment in seen_reviewer_segments:
            issue(
                "duplicate_reviewer_segment",
                item_id,
                f"reviewer {reviewer_id} reviewed segment {segment_id} more than once",
            )
        seen_reviewer_segments.add(reviewer_segment)
        if not protocol:
            issue("empty_review_protocol", item_id, "review_protocol_version is empty")
        protocol_sha256 = str(row.get("review_protocol_sha256") or "").strip().lower()
        if not parse_sha256(protocol_sha256):
            issue(
                "invalid_review_protocol_sha256",
                item_id,
                str(row.get("review_protocol_sha256")),
            )
        elif protocol_sha256 not in protocol_artifacts:
            issue("unknown_review_protocol_sha256", item_id, protocol_sha256)
        elif protocol_artifacts[protocol_sha256]["version"] != protocol:
            issue(
                "review_protocol_version_mismatch",
                item_id,
                f"ledger={protocol!r}, artifact={protocol_artifacts[protocol_sha256]['version']!r}",
            )
        if not parse_timestamp(row.get("reviewed_at")):
            issue("invalid_review_timestamp", item_id, str(row.get("reviewed_at")))
        if row.get("full_playback_confirmed") is not True:
            issue(
                "full_playback_not_confirmed",
                item_id,
                repr(row.get("full_playback_confirmed")),
            )
        else:
            full_playback_confirmed_rows += 1

        status = str(row.get("review_status") or "").strip()
        if status not in REVIEW_STATUSES:
            issue("invalid_review_status", item_id, status)
            continue
        labels_valid = True
        label_values = []
        active_label_keys = LABEL_KEYS + tuple(
            key for key in OPTIONAL_LABEL_KEYS if key in row
        )
        for key in active_label_keys:
            value = row.get(key)
            if not isinstance(value, bool):
                issue("non_boolean_review_label", item_id, f"{key}={value!r}")
                labels_valid = False
            label_values.append(value is True)
        if labels_valid:
            if status == "human_pass" and not all(label_values):
                issue("inconsistent_pass_labels", item_id, "human_pass requires all labels true")
            if status == "human_reject" and all(label_values):
                issue(
                    "inconsistent_reject_labels",
                    item_id,
                    "human_reject requires at least one false label",
                )
        review_counts[segment_id][status] += 1
        reviewers[reviewer_id] += 1
        protocols[protocol] += 1

    final_rows = 0
    final_rows_with_required_passes = 0
    reviewed_segments = 0
    for segment_id, row in segments.items():
        counts = review_counts.get(segment_id, Counter())
        passes = counts["human_pass"]
        rejects = counts["human_reject"]
        if passes or rejects:
            reviewed_segments += 1
        segment_status = str(row.get("review_status") or "")
        acceptance = str(row.get("acceptance_status") or "")
        is_final = row.get("final_accepted") is True
        if is_final:
            final_rows += 1
            if segment_status != "human_pass":
                issue("final_segment_not_human_pass", segment_id, segment_status)
            if passes < minimum_passes:
                issue(
                    "insufficient_final_passes",
                    segment_id,
                    f"required {minimum_passes}, got {passes}",
                )
            elif rejects == 0:
                final_rows_with_required_passes += 1
            if rejects:
                issue("final_segment_has_reject", segment_id, str(rejects))
        if acceptance == "human_reviewed" and segment_status == "not_reviewed":
            issue(
                "human_reviewed_acceptance_without_status",
                segment_id,
                segment_status,
            )
        if segment_status == "human_pass":
            if passes < minimum_passes:
                issue(
                    "human_pass_status_without_ledger_passes",
                    segment_id,
                    f"required {minimum_passes}, got {passes}",
                )
            if rejects:
                issue("human_pass_status_has_reject", segment_id, str(rejects))
        elif segment_status == "human_reject" and rejects == 0:
            issue("human_reject_status_without_ledger_reject", segment_id, "zero rejects")
        elif segment_status == "not_reviewed" and (passes or rejects):
            issue(
                "not_reviewed_status_has_ledger_rows",
                segment_id,
                f"passes={passes}, rejects={rejects}",
            )

    total_issues = sum(issue_counts.values())
    ready = total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "segments": str(segments_path.resolve()),
        "segments_sha256": segments_sha256,
        "review_ledger": str(review_ledger_path.resolve()),
        "review_ledger_sha256": review_ledger_sha256,
        "review_protocols": [
            protocol_artifacts[key] for key in sorted(protocol_artifacts)
        ],
        "minimum_passes": minimum_passes,
        "segment_rows": len(segments),
        "final_rows": final_rows,
        "final_rows_with_required_passes": final_rows_with_required_passes,
        "review_rows": len(review_rows),
        "full_playback_confirmed_rows": full_playback_confirmed_rows,
        "unique_review_ids": len(seen_review_ids),
        "reviewed_segments": reviewed_segments,
        "reviewer_count": len([key for key in reviewers if key]),
        "reviews_by_protocol": dict(sorted(protocols.items())),
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_for_counting": ready,
        "counting_rule": (
            "Every final row requires the configured number of provenance-bearing human passes "
            "with explicit full-playback confirmation, all required and supplied optional "
            "listening labels true, and zero human rejects."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--segments-sha256")
    parser.add_argument("--review-ledger", type=Path, required=True)
    parser.add_argument("--review-ledger-sha256")
    parser.add_argument(
        "--review-protocol", type=Path, action="append", required=True
    )
    parser.add_argument("--minimum-passes", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=65_536)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(
        args.segments,
        args.review_ledger,
        args.segments_sha256,
        args.review_ledger_sha256,
        args.minimum_passes,
        args.batch_size,
        args.review_protocol,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_for_counting"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
