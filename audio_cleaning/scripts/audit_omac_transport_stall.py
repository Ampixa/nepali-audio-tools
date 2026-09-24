#!/usr/bin/env python3
"""Audit a bounded OMAC-side rsync/SSH transport-stall probe."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "omac_transport_stall_audit_v1"
REQUIRED_SECTIONS = {
    "job",
    "processes",
    "rsync_lsof",
    "ssh_lsof",
    "k2_tcp",
    "log_stat",
    "partial_dir",
    "log_tail",
}
PROCESS_RE = re.compile(
    r"^\s*(?P<pid>\d+)\s+(?P<ppid>\d+)\s+(?P<elapsed>\S+)\s+"
    r"(?P<cpu_time>\S+)\s+(?P<cpu_pct>\S+)\s+(?P<mem_pct>\S+)\s+"
    r"(?P<state>\S+)\s+(?P<rss>\d+)\s+(?P<command>.+)$"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_timestamp(value: str, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label}_captured_at_invalid") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label}_captured_at_missing_timezone")
    return parsed.astimezone(timezone.utc)


def parse_duration(value: str, label: str) -> float:
    text = value.strip()
    days = 0
    if "-" in text:
        day_text, text = text.split("-", 1)
        try:
            days = int(day_text)
        except ValueError as exc:
            raise ValueError(f"{label}_duration_invalid") from exc
    parts = text.split(":")
    try:
        if len(parts) == 3:
            hours = int(parts[0])
            minutes = int(parts[1])
            seconds = float(parts[2])
        elif len(parts) == 2:
            hours = 0
            minutes = int(parts[0])
            seconds = float(parts[1])
        else:
            raise ValueError
    except ValueError as exc:
        raise ValueError(f"{label}_duration_invalid") from exc
    if days < 0 or hours < 0 or not 0 <= minutes < 60 or not 0 <= seconds < 60:
        raise ValueError(f"{label}_duration_invalid")
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def parse_probe(path: Path, label: str) -> dict[str, Any]:
    metadata: dict[str, str] = {}
    sections: dict[str, list[str]] = {}
    current_section: str | None = None
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if raw_line.startswith("[") and raw_line.endswith("]"):
            current_section = raw_line[1:-1]
            if current_section in sections:
                raise ValueError(f"{label}_duplicate_section:{current_section}")
            sections[current_section] = []
        elif current_section is None:
            key, separator, value = raw_line.partition("=")
            if not separator or not key or not value:
                raise ValueError(f"{label}_metadata_invalid")
            metadata[key] = value
        else:
            sections[current_section].append(raw_line)

    missing = sorted(REQUIRED_SECTIONS - sections.keys())
    if missing:
        raise ValueError(f"{label}_sections_missing:" + ",".join(missing))
    if set(metadata) != {"captured_at", "host"}:
        raise ValueError(f"{label}_metadata_fields_invalid")
    if "omac" not in metadata["host"].casefold():
        raise ValueError(f"{label}_host_is_not_omac")
    try:
        job = json.loads("\n".join(sections["job"]))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label}_job_json_invalid") from exc
    if not isinstance(job, dict):
        raise ValueError(f"{label}_job_is_not_object")

    processes: list[dict[str, Any]] = []
    for line in sections["processes"]:
        if not line.strip():
            continue
        match = PROCESS_RE.match(line)
        if match is None:
            raise ValueError(f"{label}_process_row_invalid")
        process = match.groupdict()
        process["pid"] = int(process["pid"])
        process["ppid"] = int(process["ppid"])
        process["rss_kib"] = int(process.pop("rss"))
        process["elapsed_sec"] = parse_duration(
            str(process["elapsed"]), f"{label}_process_elapsed"
        )
        process["cpu_time_sec"] = parse_duration(
            str(process["cpu_time"]), f"{label}_process_cpu"
        )
        processes.append(process)
    return {
        "path": path,
        "captured_at": metadata["captured_at"],
        "captured_time": parse_timestamp(metadata["captured_at"], label),
        "host": metadata["host"],
        "job": job,
        "processes": processes,
        "sections": sections,
    }


def one_process(
    probe: dict[str, Any], label: str, role: str, command_prefix: str
) -> dict[str, Any]:
    matches = [
        process
        for process in probe["processes"]
        if str(process["command"]).startswith(command_prefix)
    ]
    if len(matches) != 1:
        raise ValueError(f"{label}_{role}_process_count_mismatch")
    process = matches[0]
    if str(process["state"]).startswith("Z"):
        raise ValueError(f"{label}_{role}_process_is_zombie")
    return process


def parse_socket(lines: list[str], label: str, endpoint: str) -> dict[str, Any]:
    rows = [line.split() for line in lines if line.strip()]
    matches = [row for row in rows if len(row) >= 6 and row[4] == endpoint]
    if len(matches) != 1:
        raise ValueError(f"{label}_k2_socket_count_mismatch")
    row = matches[0]
    try:
        receive_queue = int(row[1])
        send_queue = int(row[2])
    except ValueError as exc:
        raise ValueError(f"{label}_k2_socket_queue_invalid") from exc
    return {
        "protocol": row[0],
        "receive_queue_bytes": receive_queue,
        "send_queue_bytes": send_queue,
        "local_endpoint": row[3],
        "remote_endpoint": row[4],
        "state": row[5],
    }


def parse_stat(lines: list[str], label: str) -> dict[str, int]:
    values: dict[str, int] = {}
    for token in " ".join(lines).split():
        key, separator, value = token.partition("=")
        if separator and key in {"size", "mtime_epoch"}:
            try:
                values[key] = int(value)
            except ValueError as exc:
                raise ValueError(f"{label}_stat_invalid") from exc
    if set(values) != {"size", "mtime_epoch"}:
        raise ValueError(f"{label}_stat_incomplete")
    return values


def payload_regular_files(lines: list[str], destination_root: str) -> list[str]:
    root = destination_root.rstrip("/") + "/"
    return [line for line in lines if " REG " in line and root in line]


def audit(
    before_path: Path,
    after_path: Path,
    output: Path,
    destination_root: str,
    k2_endpoint: str,
    min_observation_sec: float = 60,
    max_observation_sec: float = 300,
) -> dict[str, Any]:
    if min_observation_sec <= 0 or max_observation_sec < min_observation_sec:
        raise ValueError("observation_window_invalid")
    before = parse_probe(before_path, "before")
    after = parse_probe(after_path, "after")
    if before["host"] != after["host"]:
        raise ValueError("probe_host_changed")
    interval_sec = (after["captured_time"] - before["captured_time"]).total_seconds()
    if not min_observation_sec <= interval_sec <= max_observation_sec:
        raise ValueError("observation_interval_out_of_bounds")

    before_job = before["job"]
    after_job = after["job"]
    for label, job in (("before", before_job), ("after", after_job)):
        if job.get("status") != "running":
            raise ValueError(f"{label}_job_not_running")
        attempts = int(job.get("attempts_completed") or 0)
        maximum = int(job.get("max_attempts") or 0)
        if maximum <= 0 or attempts >= maximum:
            raise ValueError(f"{label}_retry_budget_invalid")
    for field in ("attempts_completed", "max_attempts", "last_exit_code"):
        if before_job.get(field) != after_job.get(field):
            raise ValueError(f"job_{field}_changed")

    process_rows: dict[str, dict[str, dict[str, Any]]] = {}
    for label, probe in (("before", before), ("after", after)):
        worker = one_process(probe, label, "worker", "/bin/sh ")
        rsync = one_process(probe, label, "rsync", "/usr/bin/rsync ")
        ssh = one_process(probe, label, "ssh", "ssh ")
        if rsync["ppid"] != worker["pid"] or ssh["ppid"] != rsync["pid"]:
            raise ValueError(f"{label}_worker_rsync_ssh_chain_invalid")
        if k2_endpoint.rsplit(".", 1)[0] not in str(rsync["command"]):
            raise ValueError(f"{label}_rsync_command_missing_k2_host")
        if "--sender" not in str(ssh["command"]):
            raise ValueError(f"{label}_ssh_command_missing_sender")
        process_rows[label] = {"worker": worker, "rsync": rsync, "ssh": ssh}

    for role in ("worker", "rsync", "ssh"):
        first = process_rows["before"][role]
        second = process_rows["after"][role]
        if first["pid"] != second["pid"] or first["ppid"] != second["ppid"]:
            raise ValueError(f"{role}_process_identity_changed")
        if first["command"] != second["command"]:
            raise ValueError(f"{role}_process_command_changed")
        if second["elapsed_sec"] <= first["elapsed_sec"]:
            raise ValueError(f"{role}_elapsed_did_not_advance")

    cpu_advances: dict[str, float] = {}
    for role in ("rsync", "ssh"):
        advance = (
            process_rows["after"][role]["cpu_time_sec"]
            - process_rows["before"][role]["cpu_time_sec"]
        )
        if advance != 0:
            raise ValueError(f"{role}_cpu_time_advanced")
        cpu_advances[role] = advance

    sockets: dict[str, dict[str, Any]] = {}
    k2_host, k2_port = k2_endpoint.rsplit(".", 1)
    lsof_remote_endpoint = f"{k2_host}:{k2_port}"
    for label, probe in (("before", before), ("after", after)):
        socket = parse_socket(probe["sections"]["k2_tcp"], label, k2_endpoint)
        if socket["state"] != "ESTABLISHED":
            raise ValueError(f"{label}_k2_socket_not_established")
        if socket["receive_queue_bytes"] != 0 or socket["send_queue_bytes"] != 0:
            raise ValueError(f"{label}_k2_socket_queue_nonzero")
        ssh_pid = process_rows[label]["ssh"]["pid"]
        ssh_lsof = "\n".join(probe["sections"]["ssh_lsof"])
        if (
            f"ssh:{ssh_pid}" not in "\n".join(probe["sections"]["k2_tcp"])
            or f"->{lsof_remote_endpoint}" not in ssh_lsof
            or "(ESTABLISHED)" not in ssh_lsof
        ):
            raise ValueError(f"{label}_ssh_socket_provenance_mismatch")
        sockets[label] = socket
    if sockets["before"]["local_endpoint"] != sockets["after"]["local_endpoint"]:
        raise ValueError("ssh_local_endpoint_changed")

    payload_files: dict[str, list[str]] = {}
    for label, probe in (("before", before), ("after", after)):
        rsync_pid = process_rows[label]["rsync"]["pid"]
        rsync_lsof = probe["sections"]["rsync_lsof"]
        if not any(line.startswith(f"rsync   {rsync_pid} ") for line in rsync_lsof):
            raise ValueError(f"{label}_rsync_lsof_pid_mismatch")
        payload_files[label] = payload_regular_files(rsync_lsof, destination_root)
        if payload_files[label]:
            raise ValueError(f"{label}_destination_payload_regular_file_open")

    before_log = parse_stat(before["sections"]["log_stat"], "before_log")
    after_log = parse_stat(after["sections"]["log_stat"], "after_log")
    before_partial = parse_stat(before["sections"]["partial_dir"], "before_partial")
    after_partial = parse_stat(after["sections"]["partial_dir"], "after_partial")
    if before_log != after_log or before["sections"]["log_tail"] != after["sections"]["log_tail"]:
        raise ValueError("transfer_log_changed")
    if before_partial != after_partial:
        raise ValueError("partial_directory_changed")

    attempts_completed = int(after_job["attempts_completed"])
    max_attempts = int(after_job["max_attempts"])
    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_established_idle_wait_upstream_of_omac_payload_write",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "before_probe": {
            "path": str(before_path.resolve()),
            "sha256": sha256_file(before_path),
            "captured_at": before["captured_at"],
        },
        "after_probe": {
            "path": str(after_path.resolve()),
            "sha256": sha256_file(after_path),
            "captured_at": after["captured_at"],
        },
        "host": after["host"],
        "observation_interval_sec": interval_sec,
        "attempts_completed": attempts_completed,
        "active_attempt_number": attempts_completed + 1,
        "max_attempts": max_attempts,
        "attempts_remaining": max_attempts - attempts_completed,
        "worker_pid": process_rows["after"]["worker"]["pid"],
        "rsync_pid": process_rows["after"]["rsync"]["pid"],
        "ssh_pid": process_rows["after"]["ssh"]["pid"],
        "rsync_cpu_time_advance_sec": cpu_advances["rsync"],
        "ssh_cpu_time_advance_sec": cpu_advances["ssh"],
        "ssh_connection_state": "ESTABLISHED",
        "ssh_local_endpoint": sockets["after"]["local_endpoint"],
        "ssh_remote_endpoint": sockets["after"]["remote_endpoint"],
        "socket_receive_queue_bytes": 0,
        "socket_send_queue_bytes": 0,
        "open_destination_payload_regular_file_count": 0,
        "transfer_log_changed": False,
        "partial_directory_changed": False,
        "localized_wait": "upstream_of_omac_payload_write_observation",
        "root_cause_status": "not_identified",
        "root_cause_not_distinguished_between": [
            "k2_sender_or_source_storage_responsiveness",
            "network_path_responsiveness",
        ],
        "diagnosis": (
            "Across two bounded OMAC-side samples, the same live rsync/SSH process chain had "
            "an established SSH socket with empty queues, no CPU-time advance, no open regular "
            "file under the destination payload root, and no log or partial-directory change. "
            "This localizes the observed wait before OMAC payload writing but does not identify "
            "whether the cause is the k2 sender/source storage or the network path."
        ),
        "transfer_completion_verified": False,
        "operator_intervention_required_now": False,
        "safe_next_action": "continue_existing_transfer_without_parallel_launch",
        "remote_state_changed_by_audit": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-probe", type=Path, required=True)
    parser.add_argument("--after-probe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--destination-root",
        default="/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
    )
    parser.add_argument("--k2-endpoint", default="192.168.10.30.22")
    parser.add_argument("--min-observation-sec", type=float, default=60)
    parser.add_argument("--max-observation-sec", type=float, default=300)
    args = parser.parse_args()
    result = audit(
        args.before_probe,
        args.after_probe,
        args.output,
        args.destination_root,
        args.k2_endpoint,
        args.min_observation_sec,
        args.max_observation_sec,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
