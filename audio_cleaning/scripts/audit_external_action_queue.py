#!/usr/bin/env python3
"""Audit the fail-closed external action queue for the Nepali TTS program."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


AUDITOR_VERSION = "external_action_queue_auditor_v1"
ACTION_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,79}$")
ACTION_CLASSES = {
    "budget_approval",
    "contracting",
    "credential_authorization",
    "legal_review",
    "procurement",
    "staffing",
}
OPEN_STATUSES = {
    "awaiting_explicit_authorization",
    "budget_not_approved",
    "draft_not_sent",
    "legal_review_not_started",
    "not_contracted",
    "not_staffed",
}
REQUIRED_ACTION_KEYS = {
    "action_id",
    "priority",
    "owner_role",
    "action_class",
    "status",
    "blocking_scope",
    "required_action",
    "completion_evidence_fields",
    "unlocks",
    "dependencies",
    "evidence_ids",
    "counted_hours",
}
FORBIDDEN_KEY_PARTS = {
    "access_token",
    "api_key",
    "credential_value",
    "password",
    "private_key",
    "secret",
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


def safe_repo_path(root: Path, value: Any) -> Path | None:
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


def find_forbidden_keys(value: Any, prefix: str = "") -> list[str]:
    matches: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key).lower()
            path = f"{prefix}.{key}" if prefix else str(key)
            if any(part in key_text for part in FORBIDDEN_KEY_PARTS):
                matches.append(path)
            matches.extend(find_forbidden_keys(child, path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            matches.extend(find_forbidden_keys(child, f"{prefix}[{index}]"))
    return matches


def dependency_cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    cycles: list[list[str]] = []
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> None:
        current = state.get(node, 0)
        if current == 2:
            return
        if current == 1:
            start = stack.index(node)
            cycles.append(stack[start:] + [node])
            return
        state[node] = 1
        stack.append(node)
        for dependency in graph.get(node, []):
            if dependency in graph:
                visit(dependency)
        stack.pop()
        state[node] = 2

    for action_id in graph:
        visit(action_id)
    return cycles


def audit(queue_path: Path, repo_root: Path) -> dict[str, Any]:
    queue = json.loads(queue_path.read_text(encoding="utf-8"))
    if not isinstance(queue, dict):
        raise ValueError("queue must be a JSON object")
    evidence_rows = queue.get("evidence")
    action_rows = queue.get("actions")
    if not isinstance(evidence_rows, list) or not isinstance(action_rows, list):
        raise ValueError("queue evidence and actions must be arrays")

    issue_counts: Counter[str] = Counter()
    issue_samples: dict[str, list[dict[str, str]]] = defaultdict(list)

    def issue(code: str, item_id: str, detail: str) -> None:
        issue_counts[code] += 1
        if len(issue_samples[code]) < 10:
            issue_samples[code].append({"id": item_id, "detail": detail})

    forbidden_keys = find_forbidden_keys(queue)
    for key in forbidden_keys:
        issue("forbidden_sensitive_key", "<queue>", key)

    evidence_ids: set[str] = set()
    verified_evidence_ids: set[str] = set()
    for index, row in enumerate(evidence_rows, 1):
        item_id = f"evidence:{index}"
        if not isinstance(row, dict):
            issue("invalid_evidence_row", item_id, repr(row))
            continue
        item_id = str(row.get("evidence_id") or "").strip() or item_id
        if set(row) != {"evidence_id", "path", "sha256"}:
            issue("invalid_evidence_keys", item_id, str(sorted(row)))
            continue
        if item_id in evidence_ids:
            issue("duplicate_evidence_id", item_id, "evidence ID appears more than once")
        evidence_ids.add(item_id)
        path = safe_repo_path(repo_root, row.get("path"))
        if path is None:
            issue("unsafe_evidence_path", item_id, str(row.get("path")))
            continue
        if not path.is_file():
            issue("missing_evidence_file", item_id, str(path))
            continue
        expected_hash = str(row.get("sha256") or "")
        actual_hash = sha256_file(path)
        if not is_sha256(expected_hash) or expected_hash != actual_hash:
            issue(
                "evidence_sha256_mismatch",
                item_id,
                f"expected={expected_hash}, actual={actual_hash}",
            )
            continue
        verified_evidence_ids.add(item_id)

    action_ids: set[str] = set()
    graph: dict[str, list[str]] = {}
    owner_counts: Counter[str] = Counter()
    class_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    for index, row in enumerate(action_rows, 1):
        item_id = f"action:{index}"
        if not isinstance(row, dict):
            issue("invalid_action_row", item_id, repr(row))
            continue
        item_id = str(row.get("action_id") or "").strip() or item_id
        missing = sorted(REQUIRED_ACTION_KEYS - row.keys())
        unknown = sorted(row.keys() - REQUIRED_ACTION_KEYS)
        if missing:
            issue("missing_action_keys", item_id, str(missing))
        if unknown:
            issue("unknown_action_keys", item_id, str(unknown))
        if not ACTION_ID_RE.fullmatch(item_id):
            issue("invalid_action_id", item_id, "expected lowercase snake_case")
        if item_id in action_ids:
            issue("duplicate_action_id", item_id, "action ID appears more than once")
        action_ids.add(item_id)

        owner = str(row.get("owner_role") or "").strip()
        action_class = str(row.get("action_class") or "").strip()
        status = str(row.get("status") or "").strip()
        owner_counts[owner] += 1
        class_counts[action_class] += 1
        status_counts[status] += 1
        if not owner or not ACTION_ID_RE.fullmatch(owner):
            issue("invalid_owner_role", item_id, owner)
        if action_class not in ACTION_CLASSES:
            issue("invalid_action_class", item_id, action_class)
        if status not in OPEN_STATUSES:
            issue("invalid_open_status", item_id, status)
        try:
            priority = int(row.get("priority"))
        except (TypeError, ValueError):
            priority = 0
        if priority not in {1, 2, 3}:
            issue("invalid_priority", item_id, str(row.get("priority")))
        if not str(row.get("blocking_scope") or "").strip() or not str(
            row.get("required_action") or ""
        ).strip():
            issue("empty_action_description", item_id, "blocking scope or action is empty")
        for key in ("completion_evidence_fields", "unlocks", "dependencies", "evidence_ids"):
            value = row.get(key)
            if not isinstance(value, list) or any(
                not isinstance(item, str) or not item.strip() for item in value
            ):
                issue("invalid_action_list", item_id, key)
        for key in ("completion_evidence_fields", "unlocks", "evidence_ids"):
            value = row.get(key)
            if isinstance(value, list) and not value:
                issue("empty_required_action_list", item_id, key)
            if isinstance(value, list) and len(value) != len(set(value)):
                issue("duplicate_action_list_value", item_id, key)
        dependencies = row.get("dependencies")
        graph[item_id] = list(dependencies) if isinstance(dependencies, list) else []
        refs = row.get("evidence_ids")
        if isinstance(refs, list):
            unresolved = sorted(set(refs) - verified_evidence_ids)
            if unresolved:
                issue("unresolved_action_evidence", item_id, str(unresolved))
        try:
            counted_hours = float(row.get("counted_hours"))
        except (TypeError, ValueError):
            counted_hours = -1.0
        if counted_hours != 0.0:
            issue("nonzero_action_counted_hours", item_id, str(row.get("counted_hours")))

    for action_id, dependencies in graph.items():
        unknown = sorted(set(dependencies) - action_ids)
        if unknown:
            issue("unknown_dependency", action_id, str(unknown))
        if action_id in dependencies:
            issue("self_dependency", action_id, action_id)
    for cycle in dependency_cycles(graph):
        issue("dependency_cycle", cycle[0], " -> ".join(cycle))

    try:
        counted_hours = float(queue.get("counted_hours"))
    except (TypeError, ValueError):
        counted_hours = -1.0
    if counted_hours != 0.0:
        issue("nonzero_queue_counted_hours", "<queue>", str(queue.get("counted_hours")))
    if queue.get("open_action_count") != len(action_rows):
        issue(
            "open_action_count_mismatch",
            "<queue>",
            f"declared={queue.get('open_action_count')}, actual={len(action_rows)}",
        )
    if not str(queue.get("version") or "").strip() or not str(
        queue.get("counting_rule") or ""
    ).strip():
        issue("missing_queue_metadata", "<queue>", "version or counting rule is empty")
    program_config = repo_root / "audio_cleaning/sources/nepali_tts_10000h_program_v1.json"
    expected_program_hash = str(queue.get("program_config_sha256") or "")
    if not program_config.is_file() or expected_program_hash != sha256_file(program_config):
        issue("program_config_sha256_mismatch", "<queue>", expected_program_hash)

    total_issues = sum(issue_counts.values())
    ready = bool(action_rows) and total_issues == 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "passed" if ready else "failed",
        "auditor_version": AUDITOR_VERSION,
        "queue": str(queue_path.resolve()),
        "queue_sha256": sha256_file(queue_path),
        "repo_root": str(repo_root.resolve()),
        "open_action_count": len(action_rows),
        "verified_evidence_count": len(verified_evidence_ids),
        "owner_counts": dict(sorted(owner_counts.items())),
        "action_class_counts": dict(sorted(class_counts.items())),
        "status_counts": dict(sorted(status_counts.items())),
        "all_external_actions_complete": False,
        "candidate_audio_hours": 0.0,
        "final_accepted_hours": 0.0,
        "issue_count": total_issues,
        "issue_counts": dict(sorted(issue_counts.items())),
        "issue_samples": dict(sorted(issue_samples.items())),
        "ready_as_fail_closed_action_queue": ready,
        "counting_rule": (
            "A passing report validates the open-action registry and evidence hashes only. "
            "It does not complete an external action or count audio."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.queue, args.repo_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ready_as_fail_closed_action_queue"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
