#!/usr/bin/env python3
"""Audit the fail-closed Nepali prompt-source queue and its local evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDITOR_VERSION = "nepali_prompt_source_queue_auditor_v1"
RIGHTS_STATUSES = {
    "redistributable",
    "research_only",
    "permission_required",
    "unknown_do_not_train",
}
EVIDENCE_REQUIRED_KEYS = {"evidence_id", "path", "sha256", "source_url", "kind"}
SOURCE_REQUIRED_KEYS = {
    "source_id",
    "source_type",
    "queue_status",
    "rights_status",
    "eligible_prompt_hours",
    "evidence_ids",
    "decision_basis",
    "next_action",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_sha256(value: Any) -> bool:
    text = str(value or "")
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def safe_evidence_path(root: Path, value: Any) -> Path | None:
    text = str(value or "").strip()
    path = PurePosixPath(text)
    if (
        not text
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or "\\" in text
    ):
        return None
    resolved = (root / Path(*path.parts)).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        return None
    return resolved


def audit(queue_path: Path, evidence_root: Path) -> dict[str, Any]:
    queue = json.loads(queue_path.read_text(encoding="utf-8"))
    if not isinstance(queue, dict):
        raise ValueError("queue must be a JSON object")
    evidence_rows = queue.get("evidence")
    source_rows = queue.get("sources")
    if not isinstance(evidence_rows, list) or not isinstance(source_rows, list):
        raise ValueError("queue evidence and sources must be arrays")

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, item_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": item_id, "detail": detail})

    evidence_ids: set[str] = set()
    verified_evidence_ids: set[str] = set()
    for index, row in enumerate(evidence_rows, 1):
        if not isinstance(row, dict):
            issue("invalid_evidence_row", f"evidence:{index}", repr(row))
            continue
        item_id = str(row.get("evidence_id") or "").strip() or f"evidence:{index}"
        missing = sorted(EVIDENCE_REQUIRED_KEYS - row.keys())
        if missing:
            issue("missing_evidence_keys", item_id, str(missing))
            continue
        if item_id in evidence_ids:
            issue("duplicate_evidence_id", item_id, "evidence ID appears more than once")
        evidence_ids.add(item_id)
        path = safe_evidence_path(evidence_root, row.get("path"))
        if path is None:
            issue("unsafe_evidence_path", item_id, str(row.get("path")))
            continue
        if not path.is_file():
            issue("missing_evidence_file", item_id, str(path))
            continue
        expected_sha256 = str(row.get("sha256") or "")
        actual_sha256 = sha256_file(path)
        if not is_sha256(expected_sha256) or expected_sha256 != actual_sha256:
            issue(
                "evidence_sha256_mismatch",
                item_id,
                f"expected={expected_sha256}, actual={actual_sha256}",
            )
            continue
        if not str(row.get("source_url") or "").strip() or not str(
            row.get("kind") or ""
        ).strip():
            issue("empty_evidence_provenance", item_id, "source_url or kind is empty")
            continue
        verified_evidence_ids.add(item_id)

    source_ids: set[str] = set()
    rights_counts: Counter[str] = Counter()
    queue_status_counts: Counter[str] = Counter()
    eligible_prompt_hours = 0.0
    for index, row in enumerate(source_rows, 1):
        if not isinstance(row, dict):
            issue("invalid_source_row", f"source:{index}", repr(row))
            continue
        item_id = str(row.get("source_id") or "").strip() or f"source:{index}"
        missing = sorted(SOURCE_REQUIRED_KEYS - row.keys())
        if missing:
            issue("missing_source_keys", item_id, str(missing))
            continue
        if item_id in source_ids:
            issue("duplicate_source_id", item_id, "source ID appears more than once")
        source_ids.add(item_id)
        for key in ("source_type", "queue_status", "decision_basis", "next_action"):
            if not str(row.get(key) or "").strip():
                issue("empty_source_decision", item_id, key)
        rights_status = str(row.get("rights_status") or "").strip()
        if rights_status not in RIGHTS_STATUSES:
            issue("invalid_rights_status", item_id, rights_status)
        rights_counts[rights_status] += 1
        queue_status_counts[str(row.get("queue_status") or "")] += 1
        try:
            hours = float(row.get("eligible_prompt_hours"))
        except (TypeError, ValueError):
            hours = -1.0
        if hours < 0:
            issue("invalid_eligible_prompt_hours", item_id, str(row.get("eligible_prompt_hours")))
            hours = 0.0
        eligible_prompt_hours += hours
        refs = row.get("evidence_ids")
        if not isinstance(refs, list):
            issue("invalid_source_evidence_ids", item_id, repr(refs))
            continue
        unknown = sorted(set(map(str, refs)) - verified_evidence_ids)
        if unknown:
            issue("unresolved_source_evidence", item_id, str(unknown))

    try:
        counted_hours = float(queue.get("counted_hours"))
    except (TypeError, ValueError):
        counted_hours = -1.0
    if counted_hours != 0.0:
        issue("nonzero_counted_hours", "<queue>", str(queue.get("counted_hours")))
    if eligible_prompt_hours != 0.0:
        issue(
            "nonzero_eligible_prompt_hours",
            "<queue>",
            str(eligible_prompt_hours),
        )
    if not str(queue.get("version") or "").strip() or not str(
        queue.get("counting_rule") or ""
    ).strip():
        issue("missing_queue_metadata", "<queue>", "version or counting_rule is empty")

    total_issues = sum(issue_counts.values())
    ready = bool(source_rows) and total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "queue": str(queue_path.resolve()),
        "queue_sha256": sha256_file(queue_path),
        "evidence_root": str(evidence_root.resolve()),
        "sources": len(source_rows),
        "evidence_rows": len(evidence_rows),
        "verified_evidence_rows": len(verified_evidence_ids),
        "rights_status_counts": dict(sorted(rights_counts.items())),
        "queue_status_counts": dict(sorted(queue_status_counts.items())),
        "eligible_prompt_hours": eligible_prompt_hours,
        "candidate_audio_hours": 0.0,
        "final_accepted_hours": 0.0,
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_as_fail_closed_lead_queue": ready,
        "counting_rule": (
            "This audit verifies source decisions and evidence integrity only. Prompt and "
            "audio hours remain zero until independent rights, prompt, recording, and all "
            "queryable publication gates pass."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.queue, args.evidence_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_as_fail_closed_lead_queue"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
