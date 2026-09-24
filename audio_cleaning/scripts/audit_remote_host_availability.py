#!/usr/bin/env python3
"""Audit whether a remote macOS worker can sustain long-running jobs."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "remote_host_availability_audit_v2"
SECTION_RE = re.compile(r"^--- (?P<name>.+) ---$")
SLEEP_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) "
    r"(?P<offset>[+-]\d{4}).*Entering Sleep state.*Using AC.* "
    r"(?P<duration>\d+) secs\s*$"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def parse_timestamp(value: str, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{label} is not a valid timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} is not timezone-aware")
    return parsed


def split_named_evidence(text: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    metadata: dict[str, str] = {}
    sections: dict[str, list[str]] = {}
    current_section: str | None = None
    for line in text.splitlines():
        match = SECTION_RE.fullmatch(line)
        if match:
            current_section = match.group("name")
            if current_section in sections:
                raise ValueError(f"duplicate evidence section: {current_section}")
            sections[current_section] = []
            continue
        if current_section is not None:
            sections[current_section].append(line)
            continue
        if "=" not in line:
            raise ValueError(f"invalid evidence metadata line: {line}")
        key, value = line.split("=", 1)
        if not key or key in metadata:
            raise ValueError(f"invalid or duplicate evidence metadata key: {key}")
        metadata[key] = value
    return metadata, sections


def split_evidence(text: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    metadata, sections = split_named_evidence(text)
    required_sections = {"pmset custom", "pmset assertions", "recent sleep entries"}
    if set(sections) != required_sections:
        raise ValueError(
            "evidence section mismatch: "
            f"expected={sorted(required_sections)}, actual={sorted(sections)}"
        )
    return metadata, sections


def parse_guard_binding(
    guard_evidence_path: Path,
    power_metadata: dict[str, str],
    assertion_lines: list[str],
    captured_at: datetime,
    expected_controller_id: str,
) -> dict[str, Any]:
    metadata, sections = split_named_evidence(
        guard_evidence_path.read_text(encoding="utf-8")
    )
    if set(metadata) != {"captured_at", "host"}:
        raise ValueError("guard evidence metadata keys must be captured_at and host")
    if not {"controller", "guard"}.issubset(sections):
        raise ValueError("guard evidence is missing controller or guard sections")
    if metadata["host"].strip() != power_metadata["host"].strip():
        raise ValueError("guard and power evidence hosts differ")
    guard_captured_at = parse_timestamp(metadata["captured_at"], "guard captured_at")
    if guard_captured_at > captured_at:
        raise ValueError("guard evidence occurs after power evidence")

    controller_lines = [line for line in sections["controller"] if line.strip()]
    if len(controller_lines) != 1:
        raise ValueError("guard evidence must contain one controller record")
    controller = json.loads(controller_lines[0])
    if not isinstance(controller, dict):
        raise ValueError("guard controller record is not an object")
    controller_id = str(controller.get("controller_id") or "")
    controller_pid = int(controller.get("pid") or 0)
    if controller_id != expected_controller_id or controller_pid <= 0:
        raise ValueError("guard controller identity mismatch")

    guard_lines = [line for line in sections["guard"] if line.strip()]
    if len(guard_lines) != 1:
        raise ValueError("guard evidence must contain one guard process")
    guard_match = re.fullmatch(
        r"\s*(\d+)\s+(\d+)\s+\S+\s+\S+\s+"
        r"/usr/bin/caffeinate -s -w (\d+)\s*",
        guard_lines[0],
    )
    if not guard_match:
        raise ValueError("guard process command is invalid")
    guard_pid, guard_ppid, waited_pid = map(int, guard_match.groups())
    if guard_ppid != 1 or waited_pid != controller_pid:
        raise ValueError("guard process is not bound to the controller")

    owner_pattern = re.compile(
        rf"^\s*pid {guard_pid}\(caffeinate\): .* PreventSystemSleep named:"
    )
    owner_indexes = [
        index for index, line in enumerate(assertion_lines) if owner_pattern.match(line)
    ]
    if len(owner_indexes) != 1:
        raise ValueError("current PreventSystemSleep assertion is not owned by the guard")
    owner_index = owner_indexes[0]
    owner_block = []
    for line in assertion_lines[owner_index : owner_index + 8]:
        if owner_block and re.match(r"^\s*pid \d+\(", line):
            break
        owner_block.append(line.strip())
    if not any(
        line == f"Created for PID: {controller_pid}." for line in owner_block
    ):
        raise ValueError("guard assertion is not created for the controller")
    if not any(
        f"asserting on behalf of Process ID {controller_pid}" in line
        for line in owner_block
    ):
        raise ValueError("guard assertion does not name the controller")

    duration_sec = (captured_at - guard_captured_at).total_seconds()
    if duration_sec < 0:
        raise ValueError("guard observation duration is negative")
    return {
        "guard_evidence": str(guard_evidence_path.resolve()),
        "guard_evidence_sha256": sha256_file(guard_evidence_path),
        "guard_captured_at": guard_captured_at.isoformat(),
        "guard_pid": guard_pid,
        "guard_controller_id": controller_id,
        "guard_controller_pid": controller_pid,
        "guard_command": f"/usr/bin/caffeinate -s -w {controller_pid}",
        "guard_binding_verified": True,
        "guard_observation_duration_sec": duration_sec,
    }


def setting_value(lines: list[str], block: str, key: str) -> int:
    in_block = False
    matches: list[int] = []
    pattern = re.compile(rf"^\s*{re.escape(key)}\s+(\d+)\s*$")
    for line in lines:
        if line.endswith("Power:"):
            in_block = line == f"{block} Power:"
            continue
        if not in_block:
            continue
        match = pattern.fullmatch(line)
        if match:
            matches.append(int(match.group(1)))
    if len(matches) != 1:
        raise ValueError(f"expected one {block} Power {key} setting")
    return matches[0]


def assertion_value(lines: list[str], key: str) -> int:
    pattern = re.compile(rf"^\s*{re.escape(key)}\s+(\d+)\s*$")
    matches = [int(match.group(1)) for line in lines if (match := pattern.fullmatch(line))]
    if len(matches) != 1:
        raise ValueError(f"expected one system-wide {key} assertion value")
    return matches[0]


def parse_sleep_events(lines: list[str], captured_at: datetime) -> list[dict[str, Any]]:
    events = []
    for line in lines:
        if not line.strip():
            continue
        match = SLEEP_RE.fullmatch(line)
        if not match:
            raise ValueError(f"invalid sleep event line: {line}")
        offset = match.group("offset")
        timestamp = parse_timestamp(
            match.group("date") + offset[:3] + ":" + offset[3:],
            "sleep event timestamp",
        )
        if timestamp > captured_at + timedelta(seconds=5):
            raise ValueError("sleep event occurs after evidence capture")
        events.append(
            {
                "started_at": timestamp.isoformat(),
                "duration_sec": int(match.group("duration")),
            }
        )
    return events


def audit(
    evidence_path: Path,
    expected_host_substring: str,
    lookback_hours: float,
    output: Path,
    guard_evidence_path: Path | None = None,
    expected_controller_id: str | None = None,
) -> dict[str, Any]:
    if not expected_host_substring.strip():
        raise ValueError("expected host substring cannot be empty")
    if lookback_hours <= 0:
        raise ValueError("lookback hours must be positive")
    metadata, sections = split_evidence(evidence_path.read_text(encoding="utf-8"))
    if set(metadata) != {"captured_at", "host", "uptime"}:
        raise ValueError("evidence metadata keys must be captured_at, host, and uptime")
    captured_at = parse_timestamp(metadata["captured_at"], "captured_at")
    host = metadata["host"].strip()
    if expected_host_substring.casefold() not in host.casefold():
        raise ValueError("evidence host does not match expected host substring")

    ac_sleep_minutes = setting_value(sections["pmset custom"], "AC", "sleep")
    prevent_system_sleep = assertion_value(
        sections["pmset assertions"], "PreventSystemSleep"
    )
    prevent_user_idle_sleep = assertion_value(
        sections["pmset assertions"], "PreventUserIdleSystemSleep"
    )
    guard = None
    if guard_evidence_path is not None:
        if not expected_controller_id:
            raise ValueError("guard evidence requires an expected controller ID")
        if prevent_system_sleep <= 0:
            raise ValueError("guard evidence requires an active PreventSystemSleep assertion")
        guard = parse_guard_binding(
            guard_evidence_path,
            metadata,
            sections["pmset assertions"],
            captured_at,
            expected_controller_id,
        )
    events = parse_sleep_events(sections["recent sleep entries"], captured_at)
    cutoff = captured_at - timedelta(hours=lookback_hours)
    if not events or min(
        parse_timestamp(event["started_at"], "event") for event in events
    ) > cutoff:
        raise ValueError("sleep evidence does not cover the full lookback window")
    recent_events = [event for event in events if parse_timestamp(event["started_at"], "event") >= cutoff]
    recent_duration_sec = sum(int(event["duration_sec"]) for event in recent_events)

    recent_sleep_observed = bool(recent_events)
    ac_sleep_disabled = ac_sleep_minutes == 0
    guard_bound = guard is not None
    guard_duration_sec = float((guard or {}).get("guard_observation_duration_sec") or 0.0)
    guard_spans_lookback = guard_bound and guard_duration_sec >= lookback_hours * 3600
    ready = not recent_sleep_observed and (ac_sleep_disabled or guard_spans_lookback)
    if recent_sleep_observed and guard_bound:
        status = "guard_active_sleep_free_observation_pending"
        blocker = (
            "System-sleep prevention is active, but recent sleep remains in the lookback window."
        )
    elif recent_sleep_observed:
        status = "blocked_recent_system_sleep_observed"
        blocker = (
            "Recent AC-powered system sleep was observed during the long-running worker window."
        )
    elif guard_bound and not guard_spans_lookback:
        status = "guard_active_sleep_free_observation_pending"
        blocker = "The bound system-sleep guard has not yet spanned the full lookback window."
    elif guard_spans_lookback:
        status = "verified_long_running_host_availability"
        blocker = None
    elif prevent_system_sleep > 0 and not guard_bound and not ac_sleep_disabled:
        status = "blocked_unbound_system_sleep_prevention"
        blocker = "PreventSystemSleep is active but is not bound to verified guard provenance."
    elif not ac_sleep_disabled:
        status = "blocked_sleep_enabled_without_system_sleep_prevention"
        blocker = (
            "AC system sleep is enabled and no PreventSystemSleep assertion is active."
        )
    else:
        status = "verified_long_running_host_availability"
        blocker = None

    result = {
        "audit_version": AUDIT_VERSION,
        "status": status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "evidence": str(evidence_path.resolve()),
        "evidence_sha256": sha256_file(evidence_path),
        "captured_at": captured_at.isoformat(),
        "host": host,
        "uptime": metadata["uptime"],
        "lookback_hours": lookback_hours,
        "ac_system_sleep_minutes": ac_sleep_minutes,
        "prevent_system_sleep_assertion": prevent_system_sleep > 0,
        "prevent_user_idle_system_sleep_assertion": prevent_user_idle_sleep > 0,
        "availability_basis": (
            "ac_sleep_disabled"
            if ac_sleep_disabled
            else "bounded_controller_guard" if guard_bound else "unverified"
        ),
        "guard_evidence": (guard or {}).get("guard_evidence"),
        "guard_evidence_sha256": (guard or {}).get("guard_evidence_sha256"),
        "guard_captured_at": (guard or {}).get("guard_captured_at"),
        "guard_pid": (guard or {}).get("guard_pid"),
        "guard_controller_id": (guard or {}).get("guard_controller_id"),
        "guard_controller_pid": (guard or {}).get("guard_controller_pid"),
        "guard_command": (guard or {}).get("guard_command"),
        "guard_binding_verified": guard_bound,
        "guard_observation_duration_sec": (
            guard_duration_sec if guard_bound else None
        ),
        "guard_spans_lookback": guard_spans_lookback,
        "recent_ac_sleep_event_count": len(recent_events),
        "recent_ac_sleep_duration_sec": recent_duration_sec,
        "recent_ac_sleep_events": recent_events,
        "sleep_log_lookback_coverage_verified": True,
        "earliest_sleep_event_started_at": min(
            event["started_at"] for event in events
        ),
        "week_scale_job_ready": ready,
        "blocker": blocker,
        "operator_intervention_required_now": (
            not ready and status != "guard_active_sleep_free_observation_pending"
        ),
        "safe_next_action": (
            "continue_existing_jobs_without_power_changes"
            if ready
            else (
                "observe_guarded_host_until_lookback_window_is_sleep_free"
                if status == "guard_active_sleep_free_observation_pending"
                else "obtain_authorized_power_availability_remediation_or_migrate_worker"
            )
        ),
        "remote_state_changed_by_audit": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Host availability evidence can block unsafe or unreliable long-running work, but "
            "it does not establish source rights, corpus quality, queryability, human review, "
            "or accepted audio hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--expected-host-substring", required=True)
    parser.add_argument("--lookback-hours", type=float, default=4.0)
    parser.add_argument("--guard-evidence", type=Path)
    parser.add_argument("--expected-controller-id")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.evidence,
        args.expected_host_substring,
        args.lookback_hours,
        args.output,
        args.guard_evidence,
        args.expected_controller_id,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
