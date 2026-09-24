#!/usr/bin/env python3
"""Capture a sanitized live rsync endpoint binding across OMAC and k2."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


CAPTURE_VERSION = "omac_k2_active_endpoint_capture_v1"
OMAC_OBSERVATION_VERSION = "omac_receiver_endpoint_observation_v1"
K2_OBSERVATION_VERSION = "k2_sender_endpoint_observation_v1"
CAPTURE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

REMOTE_PROBE = r'''
import datetime
import json
import os
import re
import socket
import subprocess

config = json.loads(CONFIG)
mode = config["mode"]

ps = subprocess.run(
    ["/bin/ps", "-axo", "pid=,ppid=,etime=,state=,rss=,command="],
    check=True,
    capture_output=True,
    text=True,
)
process_rows = {}
for line in ps.stdout.splitlines():
    fields = line.strip().split(None, 5)
    if len(fields) == 6 and fields[0].isdigit():
        process_rows[int(fields[0])] = fields

def process(pid, role):
    fields = process_rows.get(pid)
    if fields is None:
        raise SystemExit(f"missing expected {role} process")
    if fields[3].startswith("Z"):
        raise SystemExit(f"expected {role} process is a zombie")
    return {
        "pid": pid,
        "ppid": int(fields[1]),
        "elapsed": fields[2],
        "state": fields[3],
        "rss_kib": int(fields[4]),
        "live": True,
    }, fields[5]

def offset_value(value):
    return int(value[2:] if value.startswith("0t") else value)

def established_endpoint(pid):
    probe = subprocess.run(
        [
            "/usr/sbin/lsof",
            "-nP",
            "-a",
            "-p",
            str(pid),
            "-iTCP",
            "-sTCP:ESTABLISHED",
        ],
        capture_output=True,
        text=True,
    )
    endpoints = []
    for line in probe.stdout.splitlines()[1:]:
        match = re.search(r"TCP ([^ ]+)->([^ ]+) \(ESTABLISHED\)$", line)
        if match:
            pair = (match.group(1), match.group(2))
            if pair not in endpoints:
                endpoints.append(pair)
    if probe.returncode != 0 or len(endpoints) != 1:
        raise SystemExit("expected exactly one established endpoint pair")
    return probe.returncode, endpoints[0]

def regular_files(pid, root, access):
    probe = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-o", "-a", "-p", str(pid)],
        capture_output=True,
        text=True,
    )
    files = []
    prefix = root.rstrip("/") + "/"
    for line in probe.stdout.splitlines()[1:]:
        fields = line.split(None, 8)
        if len(fields) != 9:
            continue
        command, row_pid, user, fd, file_type, device, offset, inode, path = fields
        if file_type != "REG" or not path.startswith(prefix):
            continue
        if access == "read" and not fd.endswith("r"):
            continue
        if access == "update" and not (fd.endswith("u") or fd.endswith("w")):
            continue
        files.append(
            {
                "fd": fd,
                "inode": int(inode),
                "offset": offset_value(offset),
                "path": path,
                "audio_hex_prefix": os.path.basename(os.path.dirname(path)),
            }
        )
    if probe.returncode != 0 or len(files) != 1:
        raise SystemExit(f"expected exactly one {access} payload file")
    return probe.returncode, files

if mode == "omac":
    parent_pid = int(config["receiver_parent_pid"])
    ssh_pid = int(config["ssh_client_pid"])
    child_pid = int(config["receiver_child_pid"])
    parent, parent_command = process(parent_pid, "receiver parent")
    ssh_client, ssh_command = process(ssh_pid, "ssh client")
    child, child_command = process(child_pid, "receiver child")
    if (
        ssh_client["ppid"] != parent_pid
        or child["ppid"] != parent_pid
        or not ssh_command.startswith("ssh ")
        or "rsync" not in parent_command
        or "rsync" not in child_command
    ):
        raise SystemExit("OMAC receiver process chain mismatch")
    file_exit, files = regular_files(
        child_pid, config["destination_root"], "update"
    )
    socket_exit, endpoint = established_endpoint(ssh_pid)
    result = {
        "active_destination_files": files,
        "candidate_audio_hours": 0.0,
        "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "counted_hours": 0.0,
        "file_probe_exit_code": file_exit,
        "final_accepted_hours": 0.0,
        "host": socket.gethostname(),
        "observation_version": "omac_receiver_endpoint_observation_v1",
        "processes": {
            "receiver_parent": parent,
            "ssh_client": ssh_client,
            "receiver_child": child,
        },
        "remote_action": "read_only_process_socket_and_open_file_observation",
        "socket": {
            "local": endpoint[0],
            "remote": endpoint[1],
            "state": "ESTABLISHED",
        },
        "socket_probe_exit_code": socket_exit,
        "status": "captured_live_omac_receiver_endpoint",
        "transfer_completion_verified": False,
    }
elif mode == "k2":
    sender_pid = int(config["sender_pid"])
    parent_pid = int(config["sender_parent_pid"])
    sender, sender_command = process(sender_pid, "sender")
    parent, parent_command = process(parent_pid, "sender parent")
    if (
        sender["ppid"] != parent_pid
        or "rsync --server --sender" not in sender_command
        or not parent_command.startswith("sshd:")
    ):
        raise SystemExit("k2 sender process chain mismatch")
    file_exit, files = regular_files(sender_pid, config["source_root"], "read")
    socket_exit, endpoint = established_endpoint(parent_pid)
    result = {
        "active_source_files": files,
        "candidate_audio_hours": 0.0,
        "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "counted_hours": 0.0,
        "file_probe_exit_code": file_exit,
        "final_accepted_hours": 0.0,
        "host": socket.gethostname(),
        "observation_version": "k2_sender_endpoint_observation_v1",
        "processes": {"sender": sender, "sender_parent": parent},
        "remote_action": "read_only_process_socket_and_open_file_observation",
        "socket": {
            "local": endpoint[0],
            "remote": endpoint[1],
            "state": "ESTABLISHED",
        },
        "socket_probe_exit_code": socket_exit,
        "status": "captured_live_k2_sender_endpoint",
        "transfer_completion_verified": False,
    }
else:
    raise SystemExit("unsupported endpoint mode")

print(json.dumps(result, sort_keys=True))
'''


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_timestamp(value: Any, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}_timestamp_invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label}_timestamp_missing_timezone")
    return parsed.astimezone(timezone.utc)


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        if float(value.get(key, -1.0)) != 0.0:
            raise ValueError(f"{label}_{key}_nonzero")
    if value.get("transfer_completion_verified") is not False:
        raise ValueError(f"{label}_transfer_completion_not_false")


def validate_process(
    value: dict[str, Any], expected_pid: int, expected_ppid: int, label: str
) -> None:
    if (
        value.get("pid") != expected_pid
        or value.get("ppid") != expected_ppid
        or value.get("live") is not True
        or str(value.get("state", "")).startswith("Z")
    ):
        raise ValueError(f"{label}_process_mismatch")


def validate_endpoint_pair(
    omac: dict[str, Any],
    k2: dict[str, Any],
    *,
    receiver_parent_pid: int,
    ssh_client_pid: int,
    receiver_child_pid: int,
    transfer_pid: int,
    sender_pid: int,
    sender_parent_pid: int,
    destination_root: str,
    source_root: str,
    max_cross_host_skew_sec: float,
) -> dict[str, Any]:
    if max_cross_host_skew_sec <= 0:
        raise ValueError("max_cross_host_skew_sec_must_be_positive")
    if (
        omac.get("observation_version") != OMAC_OBSERVATION_VERSION
        or omac.get("status") != "captured_live_omac_receiver_endpoint"
    ):
        raise ValueError("omac_observation_contract_mismatch")
    if (
        k2.get("observation_version") != K2_OBSERVATION_VERSION
        or k2.get("status") != "captured_live_k2_sender_endpoint"
    ):
        raise ValueError("k2_observation_contract_mismatch")
    require_zero_hours(omac, "omac")
    require_zero_hours(k2, "k2")

    omac_processes = omac.get("processes")
    k2_processes = k2.get("processes")
    if not isinstance(omac_processes, dict) or not isinstance(k2_processes, dict):
        raise ValueError("endpoint_processes_missing")
    validate_process(
        omac_processes.get("receiver_parent", {}),
        receiver_parent_pid,
        transfer_pid,
        "omac_receiver_parent",
    )
    validate_process(
        omac_processes.get("ssh_client", {}),
        ssh_client_pid,
        receiver_parent_pid,
        "omac_ssh_client",
    )
    validate_process(
        omac_processes.get("receiver_child", {}),
        receiver_child_pid,
        receiver_parent_pid,
        "omac_receiver_child",
    )
    validate_process(
        k2_processes.get("sender", {}),
        sender_pid,
        sender_parent_pid,
        "k2_sender",
    )
    sender_parent = k2_processes.get("sender_parent", {})
    if (
        sender_parent.get("pid") != sender_parent_pid
        or sender_parent.get("live") is not True
        or str(sender_parent.get("state", "")).startswith("Z")
    ):
        raise ValueError("k2_sender_parent_process_mismatch")

    destination_files = omac.get("active_destination_files")
    source_files = k2.get("active_source_files")
    if not isinstance(destination_files, list) or len(destination_files) != 1:
        raise ValueError("omac_destination_file_count_mismatch")
    if not isinstance(source_files, list) or len(source_files) != 1:
        raise ValueError("k2_source_file_count_mismatch")
    destination_file = destination_files[0]
    source_file = source_files[0]
    if not str(destination_file.get("path", "")).startswith(
        destination_root.rstrip("/") + "/"
    ):
        raise ValueError("omac_destination_path_outside_root")
    if not str(source_file.get("path", "")).startswith(source_root.rstrip("/") + "/"):
        raise ValueError("k2_source_path_outside_root")
    if not str(destination_file.get("fd", "")).endswith(("u", "w")):
        raise ValueError("omac_destination_fd_not_open_for_update")
    if not str(source_file.get("fd", "")).endswith("r"):
        raise ValueError("k2_source_fd_not_read_only")

    omac_socket = omac.get("socket")
    k2_socket = k2.get("socket")
    if not isinstance(omac_socket, dict) or not isinstance(k2_socket, dict):
        raise ValueError("endpoint_socket_missing")
    if (
        omac_socket.get("state") != "ESTABLISHED"
        or k2_socket.get("state") != "ESTABLISHED"
        or omac_socket.get("local") != k2_socket.get("remote")
        or omac_socket.get("remote") != k2_socket.get("local")
    ):
        raise ValueError("cross_endpoint_socket_mismatch")

    omac_time = parse_timestamp(omac.get("captured_at"), "omac")
    k2_time = parse_timestamp(k2.get("captured_at"), "k2")
    skew_sec = abs((k2_time - omac_time).total_seconds())
    if skew_sec > max_cross_host_skew_sec:
        raise ValueError("cross_host_capture_skew_excessive")
    return {
        "capture_separation_seconds": skew_sec,
        "destination_audio_hex_prefix": destination_file.get("audio_hex_prefix"),
        "destination_path": destination_file["path"],
        "source_audio_hex_prefix": source_file.get("audio_hex_prefix"),
        "source_path": source_file["path"],
        "omac_endpoint": (
            f"{omac_socket['local']}->{omac_socket['remote']}"
        ),
        "k2_endpoint": f"{k2_socket['local']}->{k2_socket['remote']}",
    }


def capture_remote_endpoint(
    ssh_bin: str, host: str, config: dict[str, Any], timeout_sec: float
) -> dict[str, Any]:
    remote_source = f"CONFIG = {json.dumps(json.dumps(config))}\n{REMOTE_PROBE}"
    result = subprocess.run(
        [ssh_bin, host, "python3", "-"],
        input=remote_source,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
    )
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise RuntimeError(f"{config['mode']}_endpoint_probe_failed{suffix}")
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{config['mode']}_endpoint_probe_invalid_json") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{config['mode']}_endpoint_probe_not_object")
    return value


def json_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def write_bytes(path: Path, value: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(value)


def run_capture(
    args: argparse.Namespace,
    capture_fn: Callable[[str, str, dict[str, Any], float], dict[str, Any]] = (
        capture_remote_endpoint
    ),
) -> dict[str, Any]:
    output_dir = Path(args.output_dir).resolve()
    if output_dir.exists():
        raise FileExistsError(f"output directory already exists: {output_dir}")
    if not CAPTURE_ID_RE.fullmatch(args.capture_id):
        raise ValueError("capture_id_invalid")
    if args.max_capture_attempts <= 0 or args.retry_delay_sec < 0:
        raise ValueError("capture_retry_contract_invalid")

    omac_config = {
        "mode": "omac",
        "receiver_parent_pid": args.omac_receiver_parent_pid,
        "ssh_client_pid": args.omac_ssh_client_pid,
        "receiver_child_pid": args.omac_receiver_child_pid,
        "destination_root": args.destination_root,
    }
    k2_config = {
        "mode": "k2",
        "sender_pid": args.k2_sender_pid,
        "sender_parent_pid": args.k2_sender_parent_pid,
        "source_root": args.source_root,
    }
    last_error: Exception | None = None
    for attempt in range(1, args.max_capture_attempts + 1):
        try:
            omac = capture_fn(
                args.ssh_bin, args.omac_host, omac_config, args.ssh_timeout_sec
            )
            k2 = capture_fn(
                args.ssh_bin, args.k2_host, k2_config, args.ssh_timeout_sec
            )
            summary = validate_endpoint_pair(
                omac,
                k2,
                receiver_parent_pid=args.omac_receiver_parent_pid,
                ssh_client_pid=args.omac_ssh_client_pid,
                receiver_child_pid=args.omac_receiver_child_pid,
                transfer_pid=args.omac_transfer_pid,
                sender_pid=args.k2_sender_pid,
                sender_parent_pid=args.k2_sender_parent_pid,
                destination_root=args.destination_root,
                source_root=args.source_root,
                max_cross_host_skew_sec=args.max_cross_host_skew_sec,
            )
            break
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            last_error = exc
            if attempt == args.max_capture_attempts:
                raise
            time.sleep(args.retry_delay_sec)
    else:
        raise RuntimeError("endpoint capture attempts exhausted") from last_error

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_dir.parent / f".{output_dir.name}.tmp.{os.getpid()}"
    if temporary.exists():
        raise FileExistsError(f"temporary output already exists: {temporary}")
    temporary.mkdir()
    try:
        omac_name = "omac_receiver_endpoint.json"
        k2_name = "k2_sender_endpoint.json"
        omac_path = temporary / omac_name
        k2_path = temporary / k2_name
        write_bytes(omac_path, json_bytes(omac))
        write_bytes(k2_path, json_bytes(k2))
        receipt = {
            "artifacts": {
                "omac_receiver_endpoint": {
                    "path": str(output_dir / omac_name),
                    "sha256": sha256_file(omac_path),
                },
                "k2_sender_endpoint": {
                    "path": str(output_dir / k2_name),
                    "sha256": sha256_file(k2_path),
                },
            },
            "candidate_audio_hours": 0.0,
            "capture_attempt": attempt,
            "capture_id": args.capture_id,
            "capture_version": CAPTURE_VERSION,
            "captured_at": utc_now().isoformat(),
            "counted_hours": 0.0,
            "endpoint_binding": summary,
            "final_accepted_hours": 0.0,
            "remote_action": "read_only_process_socket_and_open_file_observation",
            "status": "captured_live_cross_endpoint_binding",
            "transfer_completion_verified": False,
        }
        write_bytes(temporary / "capture_receipt.json", json_bytes(receipt))
        temporary.rename(output_dir)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return receipt


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--capture-id", required=True)
    parser.add_argument("--omac-host", default="omac")
    parser.add_argument("--k2-host", default="k2")
    parser.add_argument("--ssh-bin", default="ssh")
    parser.add_argument("--ssh-timeout-sec", type=float, default=45.0)
    parser.add_argument("--max-cross-host-skew-sec", type=float, default=15.0)
    parser.add_argument("--max-capture-attempts", type=int, default=5)
    parser.add_argument("--retry-delay-sec", type=float, default=1.0)
    parser.add_argument("--omac-transfer-pid", type=int, required=True)
    parser.add_argument("--omac-receiver-parent-pid", type=int, required=True)
    parser.add_argument("--omac-ssh-client-pid", type=int, required=True)
    parser.add_argument("--omac-receiver-child-pid", type=int, required=True)
    parser.add_argument("--k2-sender-parent-pid", type=int, required=True)
    parser.add_argument("--k2-sender-pid", type=int, required=True)
    parser.add_argument(
        "--destination-root",
        default="/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
    )
    parser.add_argument("--source-root", default="/Volumes/T9/asr_work")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    receipt = run_capture(args)
    print(f"capture_receipt={Path(args.output_dir).resolve() / 'capture_receipt.json'}")
    print(f"capture_attempt={receipt['capture_attempt']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
