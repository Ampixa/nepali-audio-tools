#!/usr/bin/env python3
"""Audit a bounded k2 rsync-sender stall observed through OMAC."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "k2_sender_stall_audit_v1"
SECTION_RE = re.compile(r"^\[(?P<name>[^]]+)]$")
PROCESS_RE = re.compile(
    r"^\s*(?P<pid>\d+)\s+(?P<ppid>\d+)\s+(?P<elapsed>\S+)\s+"
    r"(?P<cpu_time>\S+)\s+(?P<cpu_pct>\S+)\s+(?P<mem_pct>\S+)\s+"
    r"(?P<state>\S+)\s+(?P<rss>\d+)\s+(?P<command>.+)$"
)
OFFSET_PROCESS_RE = re.compile(
    r"^\s*(?P<pid>\d+)\s+(?P<ppid>\d+)\s+(?P<elapsed>\S+)\s+"
    r"(?P<cpu_time>\S+)\s+(?P<cpu_pct>\S+)\s+(?P<mem_pct>\S+)\s+"
    r"(?P<state>\S+)\s+(?P<wchan>\S+)\s+(?P<rss>\d+)\s+(?P<command>.+)$"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_record(path: Path) -> dict[str, str]:
    return {"path": str(path.resolve()), "sha256": sha256_file(path)}


def parse_timestamp(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}_timestamp_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label}_timestamp_missing_timezone")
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
            hours, minutes = map(int, parts[:2])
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


def split_evidence(path: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    metadata: dict[str, str] = {}
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        match = SECTION_RE.fullmatch(line)
        if match:
            current = match.group("name")
            if current in sections:
                raise ValueError(f"{path}: duplicate section {current}")
            sections[current] = []
        elif current is None:
            key, separator, value = line.partition("=")
            if not separator or not key or not value or key in metadata:
                raise ValueError(f"{path}: invalid metadata")
            metadata[key] = value
        else:
            sections[current].append(line)
    return metadata, sections


def parse_key_lines(lines: list[str], label: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            continue
        key, separator, value = line.partition("=")
        if not separator or not key or not value or key in values:
            raise ValueError(f"{label}_metadata_invalid")
        values[key] = value
    return values


def parse_processes(
    lines: list[str], label: str, *, include_wchan: bool = False
) -> list[dict[str, Any]]:
    pattern = OFFSET_PROCESS_RE if include_wchan else PROCESS_RE
    processes = []
    for line in lines:
        if not line.strip():
            continue
        match = pattern.fullmatch(line)
        if match is None:
            raise ValueError(f"{label}_process_row_invalid")
        process = match.groupdict()
        process["pid"] = int(process["pid"])
        process["ppid"] = int(process["ppid"])
        process["rss_kib"] = int(process.pop("rss"))
        process["elapsed_sec"] = parse_duration(
            str(process["elapsed"]), f"{label}_elapsed"
        )
        process["cpu_time_sec"] = parse_duration(
            str(process["cpu_time"]), f"{label}_cpu"
        )
        processes.append(process)
    return processes


def one_process(
    processes: list[dict[str, Any]], pid: int, label: str
) -> dict[str, Any]:
    matches = [process for process in processes if process["pid"] == pid]
    if len(matches) != 1:
        raise ValueError(f"{label}_process_count_mismatch")
    if str(matches[0]["state"]).startswith("Z"):
        raise ValueError(f"{label}_process_is_zombie")
    return matches[0]


def parse_stat(lines: list[str], label: str) -> dict[str, Any]:
    text = " ".join(lines).strip()
    match = re.fullmatch(
        r"size=(?P<size>\d+) mtime_epoch=(?P<mtime>\d+) "
        r"(?:inode=(?P<inode>\d+) )?path=(?P<path>.+)",
        text,
    )
    if match is None:
        raise ValueError(f"{label}_stat_invalid")
    values = match.groupdict()
    return {
        "size": int(values["size"]),
        "mtime_epoch": int(values["mtime"]),
        "inode": int(values["inode"]) if values["inode"] is not None else None,
        "path": values["path"],
    }


def parse_source_fd(
    lines: list[str], sender_pid: int, source_root: str, label: str
) -> dict[str, Any]:
    rows = []
    for line in lines:
        parts = line.split(maxsplit=8)
        if (
            len(parts) == 9
            and parts[0].startswith("rsync")
            and parts[1].isdigit()
            and int(parts[1]) == sender_pid
            and parts[4] == "REG"
            and parts[8].startswith(source_root.rstrip("/") + "/")
        ):
            rows.append(parts)
    if len(rows) != 1:
        raise ValueError(f"{label}_source_regular_fd_count_mismatch")
    row = rows[0]
    if not row[3].endswith("r"):
        raise ValueError(f"{label}_source_fd_not_read_only")
    try:
        offset = int(row[6])
        inode = int(row[7])
    except ValueError as exc:
        raise ValueError(f"{label}_source_fd_offset_invalid") from exc
    return {
        "fd": row[3],
        "offset": offset,
        "inode": inode,
        "path": row[8],
    }


def parse_parent_endpoint(lines: list[str], parent_pid: int, label: str) -> str:
    endpoints = []
    for line in lines:
        if str(parent_pid) not in line or " TCP " not in line or "(ESTABLISHED)" not in line:
            continue
        match = re.search(r"TCP ([^ ]+->[^s]+) \(ESTABLISHED\)$", line)
        if match:
            endpoints.append(match.group(1))
    if not endpoints or len(set(endpoints)) != 1:
        raise ValueError(f"{label}_parent_tcp_endpoint_mismatch")
    return endpoints[0]


def parse_socket(lines: list[str], parent_pid: int, label: str) -> dict[str, Any]:
    rows = [line.split() for line in lines if line.strip()]
    matches = [row for row in rows if len(row) >= 9 and row[8] == str(parent_pid)]
    if len(matches) != 1:
        raise ValueError(f"{label}_socket_count_mismatch")
    row = matches[0]
    try:
        receive_queue = int(row[1])
        send_queue = int(row[2])
    except ValueError as exc:
        raise ValueError(f"{label}_socket_queue_invalid") from exc
    return {
        "receive_queue_bytes": receive_queue,
        "send_queue_bytes": send_queue,
        "local_endpoint": row[3],
        "remote_endpoint": row[4],
        "state": row[5],
    }


def audit(
    binding_path: Path,
    before_path: Path,
    after_path: Path,
    output: Path,
    source_root: str = "/Volumes/T9/asr_work",
    min_observation_sec: float = 60,
    max_observation_sec: float = 300,
) -> dict[str, Any]:
    if min_observation_sec <= 0 or max_observation_sec < min_observation_sec:
        raise ValueError("observation_window_invalid")

    binding_metadata, binding_sections = split_evidence(binding_path)
    required_binding_sections = {
        "omac_job",
        "omac_processes",
        "k2_probe",
        "sender_processes",
        "sender_lsof",
        "sender_parent_lsof",
        "omac_tcp",
        "source_stat",
    }
    if set(binding_sections) != required_binding_sections:
        raise ValueError("binding_sections_mismatch")
    if set(binding_metadata) != {"omac_captured_at", "omac_host"}:
        raise ValueError("binding_metadata_mismatch")
    if "omac" not in binding_metadata["omac_host"].casefold():
        raise ValueError("binding_host_is_not_omac")
    try:
        job = json.loads("\n".join(binding_sections["omac_job"]))
    except json.JSONDecodeError as exc:
        raise ValueError("binding_job_json_invalid") from exc
    if not isinstance(job, dict) or job.get("status") != "running":
        raise ValueError("binding_job_not_running")
    attempts_completed = int(job.get("attempts_completed") or 0)
    max_attempts = int(job.get("max_attempts") or 0)
    worker_pid = int(job.get("pid") or 0)
    if max_attempts <= attempts_completed or worker_pid <= 0:
        raise ValueError("binding_retry_contract_invalid")
    omac_processes = parse_processes(binding_sections["omac_processes"], "binding_omac")
    one_process(omac_processes, worker_pid, "binding_worker")
    direct_rsync = [
        process
        for process in omac_processes
        if process["ppid"] == worker_pid
        and str(process["command"]).startswith("/usr/bin/rsync ")
    ]
    if len(direct_rsync) != 1:
        raise ValueError("binding_direct_rsync_count_mismatch")
    receiver_rsync = direct_rsync[0]
    receiver_ssh = [
        process
        for process in omac_processes
        if process["ppid"] == receiver_rsync["pid"]
        and str(process["command"]).startswith("ssh ")
    ]
    if len(receiver_ssh) != 1:
        raise ValueError("binding_receiver_ssh_count_mismatch")

    k2_binding = parse_key_lines(binding_sections["k2_probe"], "binding_k2")
    if set(k2_binding) != {"captured_at", "host", "sender_pid", "sender_ppid"}:
        raise ValueError("binding_k2_metadata_mismatch")
    if "khatra" not in k2_binding["host"].casefold():
        raise ValueError("binding_k2_host_mismatch")
    sender_pid = int(k2_binding["sender_pid"])
    sender_ppid = int(k2_binding["sender_ppid"])
    binding_sender_processes = parse_processes(
        binding_sections["sender_processes"], "binding_sender"
    )
    binding_parent = one_process(
        binding_sender_processes, sender_ppid, "binding_sender_parent"
    )
    binding_sender = one_process(binding_sender_processes, sender_pid, "binding_sender")
    if (
        binding_sender["ppid"] != sender_ppid
        or "rsync --server --sender" not in str(binding_sender["command"])
        or not str(binding_parent["command"]).startswith("sshd: k2@notty")
    ):
        raise ValueError("binding_k2_sender_chain_invalid")
    binding_fd = parse_source_fd(
        binding_sections["sender_lsof"], sender_pid, source_root, "binding"
    )
    if not any(source_root in line for line in binding_sections["source_stat"]):
        raise ValueError("binding_source_root_stat_missing")
    binding_endpoint = parse_parent_endpoint(
        binding_sections["sender_parent_lsof"], sender_ppid, "binding"
    )
    if "192.168.10.30:22->192.168.10.41:" not in binding_endpoint:
        raise ValueError("binding_sender_endpoint_mismatch")

    probes = {}
    for label, path in (("before", before_path), ("after", after_path)):
        metadata, sections = split_evidence(path)
        required_sections = {
            "sender_processes",
            "sender_offsets",
            "sender_parent_tcp",
            "sender_tcp_queue",
            "source_file_stat",
        }
        if set(sections) != required_sections:
            raise ValueError(f"{label}_sections_mismatch")
        if set(metadata) != {"captured_at", "host", "sender_pid", "sender_ppid"}:
            raise ValueError(f"{label}_metadata_mismatch")
        if metadata["host"] != k2_binding["host"]:
            raise ValueError(f"{label}_host_changed")
        if int(metadata["sender_pid"]) != sender_pid or int(metadata["sender_ppid"]) != sender_ppid:
            raise ValueError(f"{label}_sender_identity_changed")
        processes = parse_processes(
            sections["sender_processes"], label, include_wchan=True
        )
        sender = one_process(processes, sender_pid, f"{label}_sender")
        parent = one_process(processes, sender_ppid, f"{label}_parent")
        if sender["ppid"] != sender_ppid:
            raise ValueError(f"{label}_sender_parent_changed")
        source_fd = parse_source_fd(
            sections["sender_offsets"], sender_pid, source_root, label
        )
        source_stat = parse_stat(sections["source_file_stat"], f"{label}_source")
        endpoint = parse_parent_endpoint(
            sections["sender_parent_tcp"], sender_ppid, label
        )
        socket = parse_socket(sections["sender_tcp_queue"], sender_ppid, label)
        if socket["state"] != "ESTABLISHED":
            raise ValueError(f"{label}_sender_socket_not_established")
        if socket["receive_queue_bytes"] != 0 or socket["send_queue_bytes"] != 0:
            raise ValueError(f"{label}_sender_socket_queue_nonzero")
        local_host, local_port = str(socket["local_endpoint"]).rsplit(".", 1)
        remote_host, remote_port = str(socket["remote_endpoint"]).rsplit(".", 1)
        expected_endpoint = f"{local_host}:{local_port}->{remote_host}:{remote_port}"
        if endpoint != expected_endpoint:
            raise ValueError(f"{label}_sender_socket_provenance_mismatch")
        if (
            source_fd["path"] != source_stat["path"]
            or source_fd["inode"] != source_stat["inode"]
            or source_fd["offset"] != source_stat["size"]
        ):
            raise ValueError(f"{label}_source_fd_not_at_eof")
        probes[label] = {
            "path": path,
            "captured_at": metadata["captured_at"],
            "captured_time": parse_timestamp(metadata["captured_at"], label),
            "sender": sender,
            "parent": parent,
            "source_fd": source_fd,
            "source_stat": source_stat,
            "socket": socket,
        }

    interval_sec = (
        probes["after"]["captured_time"] - probes["before"]["captured_time"]
    ).total_seconds()
    if not min_observation_sec <= interval_sec <= max_observation_sec:
        raise ValueError("observation_interval_out_of_bounds")
    binding_time = parse_timestamp(k2_binding["captured_at"], "binding")
    if not binding_time < probes["before"]["captured_time"] < probes["after"]["captured_time"]:
        raise ValueError("probe_chronology_invalid")
    for role in ("sender", "parent"):
        before_process = probes["before"][role]
        after_process = probes["after"][role]
        if before_process["command"] != after_process["command"]:
            raise ValueError(f"{role}_command_changed")
        if after_process["elapsed_sec"] <= before_process["elapsed_sec"]:
            raise ValueError(f"{role}_elapsed_did_not_advance")
        if after_process["cpu_time_sec"] != before_process["cpu_time_sec"]:
            raise ValueError(f"{role}_cpu_time_advanced")
    if probes["before"]["source_fd"] != probes["after"]["source_fd"]:
        raise ValueError("source_fd_changed")
    if binding_fd != probes["before"]["source_fd"]:
        raise ValueError("binding_source_file_identity_mismatch")
    if probes["before"]["source_stat"] != probes["after"]["source_stat"]:
        raise ValueError("source_file_changed")
    if probes["before"]["socket"] != probes["after"]["socket"]:
        raise ValueError("sender_socket_changed")

    source_fd = probes["after"]["source_fd"]
    source_stat = probes["after"]["source_stat"]
    socket = probes["after"]["socket"]
    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_k2_sender_idle_with_source_fd_at_eof_and_empty_tcp_queues",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inputs": {
            "cross_host_binding": source_record(binding_path),
            "before_probe": source_record(before_path),
            "after_probe": source_record(after_path),
        },
        "omac_host": binding_metadata["omac_host"],
        "k2_host": k2_binding["host"],
        "current_transfer_job_id": job.get("job_id"),
        "current_transfer_pid": worker_pid,
        "active_attempt_number": attempts_completed + 1,
        "attempts_completed": attempts_completed,
        "max_attempts": max_attempts,
        "attempts_remaining": max_attempts - attempts_completed,
        "omac_receiver_rsync_pid": receiver_rsync["pid"],
        "omac_receiver_ssh_pid": receiver_ssh[0]["pid"],
        "k2_sender_pid": sender_pid,
        "k2_sender_parent_sshd_pid": sender_ppid,
        "observation_interval_sec": interval_sec,
        "sender_cpu_time_advance_sec": 0.0,
        "sender_parent_cpu_time_advance_sec": 0.0,
        "source_file_path": source_fd["path"],
        "source_file_inode": source_fd["inode"],
        "source_file_size_bytes": source_stat["size"],
        "source_fd_offset_bytes": source_fd["offset"],
        "source_fd_at_eof": True,
        "source_fd_open_mode": "read_only",
        "source_file_changed": False,
        "sender_tcp_state": socket["state"],
        "sender_tcp_local_endpoint": socket["local_endpoint"],
        "sender_tcp_remote_endpoint": socket["remote_endpoint"],
        "sender_tcp_receive_queue_bytes": 0,
        "sender_tcp_send_queue_bytes": 0,
        "active_source_read_progress_observed": False,
        "localized_wait": "k2_sender_idle_with_source_fd_positioned_at_eof_before_observed_tcp_queueing",
        "root_cause_status": "not_identified",
        "root_cause_not_distinguished_between": [
            "rsync_or_ssh_application_protocol_wait",
            "network_path_responsiveness",
            "omac_receiver_responsiveness",
        ],
        "diagnosis": (
            "Across two bounded k2-side samples routed through OMAC, the same rsync sender and "
            "parent SSH process accumulated no CPU time, the read-only source descriptor stayed "
            "positioned at the source file size, and the established sender socket retained empty "
            "queues. No active source-read progress was observed. This narrows the wait beyond an "
            "observed in-progress source read but does not identify an rsync/SSH protocol, network, "
            "or OMAC receiver cause."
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
    parser.add_argument("--cross-host-binding", type=Path, required=True)
    parser.add_argument("--before-probe", type=Path, required=True)
    parser.add_argument("--after-probe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-root", default="/Volumes/T9/asr_work")
    parser.add_argument("--min-observation-sec", type=float, default=60)
    parser.add_argument("--max-observation-sec", type=float, default=300)
    args = parser.parse_args()
    result = audit(
        args.cross_host_binding,
        args.before_probe,
        args.after_probe,
        args.output,
        args.source_root,
        args.min_observation_sec,
        args.max_observation_sec,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
