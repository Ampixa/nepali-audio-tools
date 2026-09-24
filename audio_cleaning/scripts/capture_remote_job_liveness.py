#!/usr/bin/env python3
"""Capture a bounded local-host snapshot of serialized remote job liveness."""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SNAPSHOT_VERSION = "remote_job_liveness_snapshot_v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def parse_process_table(text: str) -> dict[int, dict[str, Any]]:
    processes = {}
    for line in text.splitlines():
        parts = line.strip().split(None, 5)
        if len(parts) != 6:
            continue
        try:
            pid, ppid, rss_kib = map(int, parts[:3])
        except ValueError:
            continue
        processes[pid] = {
            "pid": pid,
            "ppid": ppid,
            "rss_kib": rss_kib,
            "elapsed": parts[3],
            "state": parts[4],
            "command": parts[5],
        }
    return processes


def process_role(command: str) -> str:
    lowered = command.casefold()
    roles = (
        ("continue_k2_to_omac_transfers", "transfer_controller"),
        ("transfer_k2_to_omac", "transfer_worker"),
        ("run_omac_post_transfer_audits.sh", "post_transfer_audit"),
        ("run_omac_queryable_reproduction_audit.sh", "queryable_reproduction_audit"),
        ("run_omac_indicvoices_ast_pilot.sh", "indicvoices_ast_pilot"),
        ("run_omac_indicvoices_fingerprint_audit.sh", "indicvoices_fingerprint_audit"),
        ("run_omac_indicvoices_ast_full_quality.sh", "indicvoices_ast_full_quality"),
    )
    for fragment, role in roles:
        if fragment in lowered:
            return role
    if "/rsync " in lowered or lowered.startswith("rsync "):
        return "rsync_descendant"
    if " ssh " in f" {lowered} ":
        return "ssh_descendant"
    return "other"


def age_seconds(timestamp: float, captured_timestamp: float) -> float:
    return max(0.0, captured_timestamp - timestamp)


def parse_iso_timestamp(value: Any) -> float | None:
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def capture_job(
    path: Path,
    processes: dict[int, dict[str, Any]],
    captured_timestamp: float,
) -> dict[str, Any]:
    job = load_json(path)
    pid = int(job.get("pid") or 0)
    process = processes.get(pid)
    log_path = Path(str(job.get("log") or "")) if job.get("log") else None
    log_exists = bool(log_path and log_path.is_file())
    updated_timestamp = parse_iso_timestamp(job.get("updated_at"))
    if updated_timestamp is None:
        updated_timestamp = parse_iso_timestamp(job.get("started_at"))
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "file_age_sec": round(age_seconds(path.stat().st_mtime, captured_timestamp), 3),
        "updated_age_sec": (
            round(age_seconds(updated_timestamp, captured_timestamp), 3)
            if updated_timestamp is not None
            else None
        ),
        "pid_live": process is not None,
        "process_role": process_role(process["command"]) if process else None,
        "process": process,
        "log": (
            {
                "path": str(log_path),
                "exists": log_exists,
                "bytes": log_path.stat().st_size if log_exists else None,
                "age_sec": (
                    round(age_seconds(log_path.stat().st_mtime, captured_timestamp), 3)
                    if log_exists
                    else None
                ),
            }
            if log_path
            else None
        ),
        "job": job,
    }


def capture(
    jobs_dir: Path,
    controller_name: str,
    transfer_glob: str,
    dependent_names: list[str],
    output: Path | None,
) -> dict[str, Any]:
    captured_at = datetime.now(timezone.utc)
    completed = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,rss=,etime=,state=,command="],
        check=True,
        capture_output=True,
        text=True,
    )
    processes = parse_process_table(completed.stdout)
    controller_path = jobs_dir / controller_name
    transfer_paths = sorted(Path(path) for path in glob.glob(str(jobs_dir / transfer_glob)))
    dependent_paths = [jobs_dir / name for name in dependent_names]
    required_paths = [controller_path, *dependent_paths]
    missing = [str(path) for path in required_paths if not path.is_file()]
    if missing:
        raise ValueError("required job records are missing: " + ", ".join(missing))
    if not transfer_paths:
        raise ValueError("no transfer job records match the requested glob")

    captured_timestamp = captured_at.timestamp()
    controller = capture_job(controller_path, processes, captured_timestamp)
    transfers = [capture_job(path, processes, captured_timestamp) for path in transfer_paths]
    dependents = [capture_job(path, processes, captured_timestamp) for path in dependent_paths]
    tracked_pids = {
        int(record["job"].get("pid") or 0)
        for record in [controller, *transfers, *dependents]
        if int(record["job"].get("pid") or 0) > 0
    }
    relevant_processes = []
    for process in processes.values():
        role = process_role(process["command"])
        if process["pid"] in tracked_pids or process["ppid"] in tracked_pids or role != "other":
            relevant_processes.append({**process, "role": role})
    relevant_processes.sort(key=lambda row: row["pid"])

    result = {
        "snapshot_version": SNAPSHOT_VERSION,
        "status": "captured_read_only_job_liveness",
        "captured_at": captured_at.isoformat(),
        "host": socket.gethostname(),
        "jobs_dir": str(jobs_dir.resolve()),
        "controller": controller,
        "transfer_records": transfers,
        "dependent_records": dependents,
        "relevant_processes": relevant_processes,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "A read-only process and job-record snapshot establishes liveness evidence only. "
            "It does not verify transfer completion, source rights, corpus quality, overlap, "
            "human review, queryability, or accepted hours."
        ),
    }
    if output is not None:
        write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs-dir", type=Path, required=True)
    parser.add_argument("--controller-name", required=True)
    parser.add_argument("--transfer-glob", required=True)
    parser.add_argument("--dependent-name", action="append", required=True)
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--output", type=Path)
    destination.add_argument("--stdout-only", action="store_true")
    args = parser.parse_args()
    result = capture(
        args.jobs_dir,
        args.controller_name,
        args.transfer_glob,
        args.dependent_name,
        None if args.stdout_only else args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
