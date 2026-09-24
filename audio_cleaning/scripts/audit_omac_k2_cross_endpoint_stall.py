#!/usr/bin/env python3
"""Audit a bounded rsync stall across OMAC and k2 transfer endpoints."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from audit_k2_sender_stall import (
    one_process,
    parse_key_lines,
    parse_processes,
    parse_socket,
    parse_source_fd,
    parse_stat,
    parse_timestamp,
    source_record,
    split_evidence,
)


AUDIT_VERSION = "omac_k2_cross_endpoint_stall_audit_v1"
SENDER_AUDIT_VERSION = "k2_sender_stall_audit_v1"
STATUS = "verified_cross_endpoint_idle_with_stable_incomplete_partial"


def parse_missing_path(lines: list[str], label: str) -> str:
    values = [line for line in lines if line.strip()]
    if len(values) != 1 or not values[0].startswith("missing path="):
        raise ValueError(f"{label}_is_not_missing")
    path = values[0].removeprefix("missing path=")
    if not path:
        raise ValueError(f"{label}_path_missing")
    return path


def parse_lsof_endpoint(lines: list[str], pid: int, label: str) -> str:
    endpoints = set()
    for line in lines:
        if not re.search(rf"^\S+\s+{pid}\s+", line):
            continue
        match = re.search(r" TCP (\S+->\S+) \(ESTABLISHED\)$", line)
        if match:
            endpoints.add(match.group(1))
    if len(endpoints) != 1:
        raise ValueError(f"{label}_tcp_endpoint_mismatch")
    return endpoints.pop()


def dotted_endpoint(value: str, label: str) -> str:
    host, separator, port = value.rpartition(".")
    if not separator or not host or not port.isdigit():
        raise ValueError(f"{label}_endpoint_invalid")
    return f"{host}:{port}"


def parse_omac_socket(lines: list[str], ssh_pid: int, label: str) -> dict[str, Any]:
    rows = [line.split() for line in lines if line.strip()]
    if len(rows) != 1 or len(rows[0]) < 11:
        raise ValueError(f"{label}_omac_socket_count_mismatch")
    row = rows[0]
    if row[10] != f"ssh:{ssh_pid}":
        raise ValueError(f"{label}_omac_socket_pid_mismatch")
    try:
        receive_queue = int(row[1])
        send_queue = int(row[2])
    except ValueError as exc:
        raise ValueError(f"{label}_omac_socket_queue_invalid") from exc
    return {
        "receive_queue_bytes": receive_queue,
        "send_queue_bytes": send_queue,
        "local_endpoint": dotted_endpoint(row[3], f"{label}_omac_local"),
        "remote_endpoint": dotted_endpoint(row[4], f"{label}_omac_remote"),
        "state": row[5],
    }


def payload_regular_fds(
    lines: list[str], receiver_pid: int, destination_root: str
) -> list[dict[str, str]]:
    rows = []
    for line in lines:
        parts = line.split(maxsplit=8)
        if (
            len(parts) == 9
            and parts[1].isdigit()
            and int(parts[1]) == receiver_pid
            and parts[4] == "REG"
            and parts[8].startswith(destination_root.rstrip("/") + "/")
        ):
            rows.append({"fd": parts[3], "path": parts[8]})
    return rows


def load_sender_audit(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("sender_audit_json_invalid") from exc
    if not isinstance(value, dict):
        raise ValueError("sender_audit_not_object")
    if (
        value.get("audit_version") != SENDER_AUDIT_VERSION
        or value.get("status")
        != "verified_k2_sender_idle_with_source_fd_at_eof_and_empty_tcp_queues"
        or value.get("root_cause_status") != "not_identified"
        or value.get("transfer_completion_verified") is not False
        or float(value.get("final_accepted_hours") or 0.0) != 0.0
    ):
        raise ValueError("sender_audit_contract_mismatch")
    return value


def audit(
    sender_audit_path: Path,
    before_path: Path,
    after_path: Path,
    output: Path,
    source_root: str = "/Volumes/T9/asr_work",
    destination_root: str = "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
    min_observation_sec: float = 60,
    max_observation_sec: float = 300,
) -> dict[str, Any]:
    if min_observation_sec <= 0 or max_observation_sec < min_observation_sec:
        raise ValueError("observation_window_invalid")
    sender_audit = load_sender_audit(sender_audit_path)

    required_metadata = {
        "captured_at",
        "omac_host",
        "job_path",
        "worker_pid",
        "receiver_pid",
        "receiver_ssh_pid",
    }
    required_sections = {
        "omac_job",
        "omac_processes",
        "omac_receiver_lsof",
        "omac_ssh_tcp",
        "omac_tcp_queue",
        "destination_final_stat",
        "destination_partial_stat",
        "k2_metadata",
        "k2_processes",
        "k2_sender_lsof",
        "k2_parent_tcp",
        "k2_tcp_queue",
        "source_stat",
    }
    probes: dict[str, dict[str, Any]] = {}
    for label, path in (("before", before_path), ("after", after_path)):
        metadata, sections = split_evidence(path)
        if set(metadata) != required_metadata:
            raise ValueError(f"{label}_metadata_mismatch")
        if set(sections) != required_sections:
            raise ValueError(f"{label}_sections_mismatch")
        if "omac" not in metadata["omac_host"].casefold():
            raise ValueError(f"{label}_omac_host_mismatch")
        try:
            job = json.loads("\n".join(sections["omac_job"]))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{label}_job_json_invalid") from exc
        if not isinstance(job, dict) or job.get("status") != "running":
            raise ValueError(f"{label}_job_not_running")

        worker_pid = int(metadata["worker_pid"])
        receiver_pid = int(metadata["receiver_pid"])
        receiver_ssh_pid = int(metadata["receiver_ssh_pid"])
        if worker_pid != int(job.get("pid") or 0):
            raise ValueError(f"{label}_worker_job_pid_mismatch")
        omac_processes = parse_processes(
            sections["omac_processes"], f"{label}_omac", include_wchan=True
        )
        worker = one_process(omac_processes, worker_pid, f"{label}_worker")
        receiver = one_process(omac_processes, receiver_pid, f"{label}_receiver")
        receiver_ssh = one_process(
            omac_processes, receiver_ssh_pid, f"{label}_receiver_ssh"
        )
        if (
            receiver["ppid"] != worker_pid
            or not str(receiver["command"]).startswith("/usr/bin/rsync ")
            or receiver_ssh["ppid"] != receiver_pid
            or not str(receiver_ssh["command"]).startswith("ssh ")
        ):
            raise ValueError(f"{label}_omac_process_chain_invalid")

        k2_metadata = parse_key_lines(sections["k2_metadata"], f"{label}_k2")
        if set(k2_metadata) != {
            "captured_at",
            "host",
            "sender_pid",
            "sender_ppid",
        }:
            raise ValueError(f"{label}_k2_metadata_mismatch")
        if "khatra" not in k2_metadata["host"].casefold():
            raise ValueError(f"{label}_k2_host_mismatch")
        sender_pid = int(k2_metadata["sender_pid"])
        sender_ppid = int(k2_metadata["sender_ppid"])
        k2_processes = parse_processes(
            sections["k2_processes"], f"{label}_k2", include_wchan=True
        )
        sender_parent = one_process(
            k2_processes, sender_ppid, f"{label}_sender_parent"
        )
        sender = one_process(k2_processes, sender_pid, f"{label}_sender")
        if (
            sender["ppid"] != sender_ppid
            or "rsync --server --sender" not in str(sender["command"])
            or not str(sender_parent["command"]).startswith("sshd: k2@notty")
        ):
            raise ValueError(f"{label}_k2_process_chain_invalid")

        source_fd = parse_source_fd(
            sections["k2_sender_lsof"], sender_pid, source_root, label
        )
        source_stat = parse_stat(sections["source_stat"], f"{label}_source")
        if (
            source_fd["path"] != source_stat["path"]
            or source_fd["inode"] != source_stat["inode"]
            or source_fd["offset"] != source_stat["size"]
        ):
            raise ValueError(f"{label}_source_fd_not_at_eof")

        expected_final = destination_root.rstrip("/") + source_fd["path"].removeprefix(
            source_root.rstrip("/")
        )
        final_path = parse_missing_path(
            sections["destination_final_stat"], f"{label}_destination_final"
        )
        if final_path != expected_final:
            raise ValueError(f"{label}_destination_final_path_mismatch")
        partial_stat = parse_stat(
            sections["destination_partial_stat"], f"{label}_destination_partial"
        )
        expected_partial = str(
            Path(expected_final).parent / ".rsync-partial" / Path(expected_final).name
        )
        if partial_stat["path"] != expected_partial:
            raise ValueError(f"{label}_destination_partial_path_mismatch")
        if not 0 < partial_stat["size"] < source_stat["size"]:
            raise ValueError(f"{label}_destination_partial_size_invalid")
        open_payload_fds = payload_regular_fds(
            sections["omac_receiver_lsof"], receiver_pid, destination_root
        )
        if open_payload_fds:
            raise ValueError(f"{label}_receiver_payload_regular_fd_open")

        omac_lsof_endpoint = parse_lsof_endpoint(
            sections["omac_ssh_tcp"], receiver_ssh_pid, f"{label}_omac"
        )
        k2_lsof_endpoint = parse_lsof_endpoint(
            sections["k2_parent_tcp"], sender_ppid, f"{label}_k2"
        )
        omac_socket = parse_omac_socket(
            sections["omac_tcp_queue"], receiver_ssh_pid, label
        )
        raw_k2_socket = parse_socket(sections["k2_tcp_queue"], sender_ppid, label)
        k2_socket = {
            **raw_k2_socket,
            "local_endpoint": dotted_endpoint(
                str(raw_k2_socket["local_endpoint"]), f"{label}_k2_local"
            ),
            "remote_endpoint": dotted_endpoint(
                str(raw_k2_socket["remote_endpoint"]), f"{label}_k2_remote"
            ),
        }
        for host_label, socket in (("omac", omac_socket), ("k2", k2_socket)):
            if socket["state"] != "ESTABLISHED":
                raise ValueError(f"{label}_{host_label}_socket_not_established")
            if socket["receive_queue_bytes"] or socket["send_queue_bytes"]:
                raise ValueError(f"{label}_{host_label}_socket_queue_nonzero")
        omac_queue_endpoint = (
            f"{omac_socket['local_endpoint']}->{omac_socket['remote_endpoint']}"
        )
        k2_queue_endpoint = (
            f"{k2_socket['local_endpoint']}->{k2_socket['remote_endpoint']}"
        )
        if omac_lsof_endpoint != omac_queue_endpoint:
            raise ValueError(f"{label}_omac_socket_provenance_mismatch")
        if k2_lsof_endpoint != k2_queue_endpoint:
            raise ValueError(f"{label}_k2_socket_provenance_mismatch")
        if (
            omac_socket["local_endpoint"] != k2_socket["remote_endpoint"]
            or omac_socket["remote_endpoint"] != k2_socket["local_endpoint"]
        ):
            raise ValueError(f"{label}_cross_endpoint_mismatch")

        probes[label] = {
            "path": path,
            "captured_at": metadata["captured_at"],
            "captured_time": parse_timestamp(metadata["captured_at"], label),
            "omac_host": metadata["omac_host"],
            "job": job,
            "worker": worker,
            "receiver": receiver,
            "receiver_ssh": receiver_ssh,
            "k2_host": k2_metadata["host"],
            "k2_captured_time": parse_timestamp(
                k2_metadata["captured_at"], f"{label}_k2"
            ),
            "sender": sender,
            "sender_parent": sender_parent,
            "source_fd": source_fd,
            "source_stat": source_stat,
            "final_path": final_path,
            "partial_stat": partial_stat,
            "open_payload_fds": open_payload_fds,
            "omac_socket": omac_socket,
            "k2_socket": k2_socket,
        }

    before = probes["before"]
    after = probes["after"]
    interval_sec = (after["captured_time"] - before["captured_time"]).total_seconds()
    if not min_observation_sec <= interval_sec <= max_observation_sec:
        raise ValueError("observation_interval_out_of_bounds")
    for probe_label, probe in probes.items():
        skew = abs((probe["k2_captured_time"] - probe["captured_time"]).total_seconds())
        if skew > 5:
            raise ValueError(f"{probe_label}_cross_host_capture_skew_excessive")

    stable_keys = (
        "omac_host",
        "k2_host",
        "job",
        "source_fd",
        "source_stat",
        "final_path",
        "partial_stat",
        "open_payload_fds",
        "omac_socket",
        "k2_socket",
    )
    for key in stable_keys:
        if before[key] != after[key]:
            raise ValueError(f"{key}_changed")
    for role in ("worker", "receiver", "receiver_ssh", "sender", "sender_parent"):
        first = before[role]
        second = after[role]
        if first["pid"] != second["pid"] or first["command"] != second["command"]:
            raise ValueError(f"{role}_identity_changed")
        if second["elapsed_sec"] <= first["elapsed_sec"]:
            raise ValueError(f"{role}_elapsed_did_not_advance")
        if second["cpu_time_sec"] != first["cpu_time_sec"]:
            raise ValueError(f"{role}_cpu_time_advanced")

    job = after["job"]
    attempts_completed = int(job.get("attempts_completed") or 0)
    active_attempt = attempts_completed + 1
    max_attempts = int(job.get("max_attempts") or 0)
    if max_attempts <= active_attempt:
        raise ValueError("retry_contract_invalid")
    sender_bindings = {
        "current_transfer_job_id": job.get("job_id"),
        "current_transfer_pid": after["worker"]["pid"],
        "active_attempt_number": active_attempt,
        "attempts_completed": attempts_completed,
        "max_attempts": max_attempts,
        "attempts_remaining": max_attempts - attempts_completed,
        "omac_receiver_rsync_pid": after["receiver"]["pid"],
        "omac_receiver_ssh_pid": after["receiver_ssh"]["pid"],
        "k2_sender_pid": after["sender"]["pid"],
        "k2_sender_parent_sshd_pid": after["sender_parent"]["pid"],
        "source_file_path": after["source_fd"]["path"],
        "source_file_inode": after["source_fd"]["inode"],
        "source_file_size_bytes": after["source_stat"]["size"],
        "source_fd_offset_bytes": after["source_fd"]["offset"],
    }
    for field, expected in sender_bindings.items():
        if sender_audit.get(field) != expected:
            raise ValueError(f"sender_audit_binding_mismatch: {field}")
    sender_generated_at = parse_timestamp(sender_audit.get("generated_at"), "sender_audit")
    if sender_generated_at >= before["captured_time"]:
        raise ValueError("sender_audit_chronology_invalid")

    source_size = after["source_stat"]["size"]
    partial_size = after["partial_stat"]["size"]
    result = {
        "audit_version": AUDIT_VERSION,
        "status": STATUS,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "inputs": {
            "k2_sender_stall_audit": source_record(sender_audit_path),
            "before_probe": source_record(before_path),
            "after_probe": source_record(after_path),
        },
        "omac_host": after["omac_host"],
        "k2_host": after["k2_host"],
        **sender_bindings,
        "observation_interval_sec": interval_sec,
        "receiver_cpu_time_advance_sec": 0.0,
        "receiver_ssh_cpu_time_advance_sec": 0.0,
        "sender_cpu_time_advance_sec": 0.0,
        "sender_parent_cpu_time_advance_sec": 0.0,
        "source_fd_at_eof": True,
        "source_file_changed": False,
        "destination_final_path": after["final_path"],
        "destination_final_missing": True,
        "destination_partial_path": after["partial_stat"]["path"],
        "destination_partial_inode": after["partial_stat"]["inode"],
        "destination_partial_size_bytes": partial_size,
        "destination_partial_missing_bytes": source_size - partial_size,
        "destination_partial_changed": False,
        "receiver_open_payload_regular_file_count": 0,
        "omac_tcp_state": after["omac_socket"]["state"],
        "omac_tcp_local_endpoint": after["omac_socket"]["local_endpoint"],
        "omac_tcp_remote_endpoint": after["omac_socket"]["remote_endpoint"],
        "omac_tcp_receive_queue_bytes": 0,
        "omac_tcp_send_queue_bytes": 0,
        "k2_tcp_state": after["k2_socket"]["state"],
        "k2_tcp_local_endpoint": after["k2_socket"]["local_endpoint"],
        "k2_tcp_remote_endpoint": after["k2_socket"]["remote_endpoint"],
        "k2_tcp_receive_queue_bytes": 0,
        "k2_tcp_send_queue_bytes": 0,
        "active_cross_endpoint_progress_observed": False,
        "localized_wait": (
            "cross_endpoint_idle_after_source_fd_eof_with_stable_incomplete_partial"
        ),
        "root_cause_status": "not_identified",
        "root_cause_not_distinguished_between": [
            "rsync_or_ssh_application_protocol_wait",
            "network_path_responsiveness_below_observed_queueing",
            "filesystem_or_process_state_not_visible_to_bounded_samples",
        ],
        "diagnosis": (
            "Across two bounded cross-host samples, the same OMAC receiver and k2 sender "
            "process chains accumulated no CPU time, the reverse-matched established TCP "
            "sockets retained empty queues, the source descriptor stayed at EOF, and the "
            "incomplete OMAC partial neither changed nor remained open as a regular payload "
            "file. This localizes the observed interval after source-file reading and before "
            "further destination-file progress, but it does not identify a protocol, network, "
            "filesystem, or hidden process-state cause."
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
    parser.add_argument("--k2-sender-stall-audit", type=Path, required=True)
    parser.add_argument("--before-probe", type=Path, required=True)
    parser.add_argument("--after-probe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-root", default="/Volumes/T9/asr_work")
    parser.add_argument(
        "--destination-root",
        default="/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
    )
    parser.add_argument("--min-observation-sec", type=float, default=60)
    parser.add_argument("--max-observation-sec", type=float, default=300)
    args = parser.parse_args()
    result = audit(
        args.k2_sender_stall_audit,
        args.before_probe,
        args.after_probe,
        args.output,
        args.source_root,
        args.destination_root,
        args.min_observation_sec,
        args.max_observation_sec,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
