#!/usr/bin/env python3
"""Run bounded, checkpointed Claude Code cycles for the Nepali TTS program."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


DRIVER_VERSION = "claude_tts_program_driver_v1"
DEFAULT_REMOTE_HOST = "omac"
DEFAULT_MODEL = "opus"
DEFAULT_EFFORT = "max"
DEFAULT_MAX_NO_PROGRESS_CYCLES = 3
DEFAULT_MIN_LOCAL_MEMORY_FREE_PERCENT = 20.0
DEFAULT_MIN_LOCAL_SWAP_FREE_MIB = 2048.0

REQUIRED_PROJECT_FILES = (
    "AGENTS.md",
    "GOAL.md",
    "PIPELINE.md",
    "audio_cleaning/docs/NEPALI_TTS_10000H_PLAN.md",
    "audio_cleaning/sources/host_execution_policy_v1.json",
    "audio_cleaning/sources/nepali_tts_10000h_program_v1.json",
    "audio_cleaning/sources/nepali_tts_acquisition_queue_v2.json",
)

AVAILABLE_TOOLS = (
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "Bash",
    "WebSearch",
    "WebFetch",
)

ALLOWED_TOOLS = (
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "WebSearch",
    "WebFetch",
    "Bash(pwd)",
    "Bash(ls *)",
    "Bash(find *)",
    "Bash(rg *)",
    "Bash(sed *)",
    "Bash(head *)",
    "Bash(tail *)",
    "Bash(wc *)",
    "Bash(stat *)",
    "Bash(file *)",
    "Bash(shasum *)",
    "Bash(sha256sum *)",
    "Bash(git status *)",
    "Bash(git diff *)",
    "Bash(git log *)",
    "Bash(git show *)",
    "Bash(git branch *)",
    "Bash(bash -n *)",
    "Bash(python3 -m unittest *)",
    "Bash(python3 -m pytest *)",
    "Bash(ssh omac *)",
    "Bash(ssh cdjk *)",
    "Bash(ssh ubuntu *)",
)

REPORT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "cycle_status",
        "milestone",
        "summary",
        "metrics",
        "metric_evidence",
        "artifacts",
        "remote_jobs",
        "blockers",
        "next_action",
    ],
    "properties": {
        "cycle_status": {
            "type": "string",
            "enum": ["completed", "no_safe_action", "blocked", "failed"],
        },
        "milestone": {"type": "string", "minLength": 1},
        "summary": {"type": "string", "minLength": 1},
        "metrics": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "gross_opportunity_hours",
                "retrieved_hours",
                "new_retrieved_hours_this_cycle",
                "machine_gated_candidate_hours",
                "new_machine_gated_hours_this_cycle",
                "human_reviewed_candidate_hours",
                "new_human_reviewed_hours_this_cycle",
                "final_accepted_hours",
                "new_final_accepted_hours_this_cycle",
            ],
            "properties": {
                name: {"type": ["number", "null"], "minimum": 0}
                for name in (
                    "gross_opportunity_hours",
                    "retrieved_hours",
                    "new_retrieved_hours_this_cycle",
                    "machine_gated_candidate_hours",
                    "new_machine_gated_hours_this_cycle",
                    "human_reviewed_candidate_hours",
                    "new_human_reviewed_hours_this_cycle",
                    "final_accepted_hours",
                    "new_final_accepted_hours_this_cycle",
                )
            },
        },
        "metric_evidence": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "retrieved_hours",
                "machine_gated_candidate_hours",
                "human_reviewed_candidate_hours",
                "final_accepted_hours",
            ],
            "properties": {
                name: {
                    "type": ["object", "null"],
                    "additionalProperties": False,
                    "required": ["path", "sha256", "field"],
                    "properties": {
                        "path": {"type": "string", "minLength": 1},
                        "sha256": {
                            "type": "string",
                            "pattern": "^[0-9a-f]{64}$",
                        },
                        "field": {"type": "string", "minLength": 1},
                    },
                }
                for name in (
                    "retrieved_hours",
                    "machine_gated_candidate_hours",
                    "human_reviewed_candidate_hours",
                    "final_accepted_hours",
                )
            },
        },
        "artifacts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["path", "purpose"],
                "properties": {
                    "path": {"type": "string", "minLength": 1},
                    "sha256": {
                        "type": ["string", "null"],
                        "pattern": "^[0-9a-f]{64}$",
                    },
                    "purpose": {"type": "string", "minLength": 1},
                },
            },
        },
        "remote_jobs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["host", "job_id", "status", "record_path"],
                "properties": {
                    "host": {"type": "string", "minLength": 1},
                    "job_id": {"type": "string", "minLength": 1},
                    "status": {"type": "string", "minLength": 1},
                    "record_path": {"type": "string", "minLength": 1},
                },
            },
        },
        "blockers": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
        },
        "next_action": {"type": "string", "minLength": 1},
    },
}

REMOTE_PREFLIGHT = r"""
set -u
printf 'captured_at_utc='
date -u '+%Y-%m-%dT%H:%M:%SZ'
printf 'host='
hostname
printf 'uptime='
uptime
printf 'disk='
df -h "$HOME" | tail -1
printf 'swap='
sysctl vm.swapusage 2>/dev/null || true
printf 'memory_pressure:\n'
memory_pressure 2>/dev/null | sed -n '1,18p' || true
printf 'largest_processes:\n'
ps -Ao pid,ppid,%cpu,%mem,rss,etime,state,command | sort -k5 -nr | head -15
printf 'program_jobs:\n'
find "$HOME/nepali_tts_10000h/jobs" -maxdepth 1 -type f -print 2>/dev/null \
  | xargs ls -lt 2>/dev/null | head -20
""".strip()

SYSTEM_PROMPT = """
You are executing one bounded cycle of the private Nepali TTS corpus program.
Act as a rigorous senior data engineer. Do the work, verify it, persist evidence,
and then return the required structured report. Never claim progress from plans,
monitoring, estimates, or source claims. Preserve all unrelated user changes.
""".strip()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def timestamp(value: datetime | None = None) -> str:
    return (value or utc_now()).strftime("%Y%m%dT%H%M%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_text_atomic(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(value, encoding="utf-8")
    temporary.replace(path)


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    write_text_atomic(
        path,
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )


def load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def default_state_dir(repo_root: Path) -> Path:
    configured = os.environ.get("NEPALI_TTS_DRIVER_STATE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    shared_catalog = repo_root.parent / "audio_cleaning" / "catalog"
    return (shared_catalog / DRIVER_VERSION).resolve()


def verify_project(repo_root: Path) -> None:
    missing = [
        str(repo_root / relative)
        for relative in REQUIRED_PROJECT_FILES
        if not (repo_root / relative).is_file()
    ]
    if missing:
        raise ValueError("required project files are missing: " + ", ".join(missing))


@contextmanager
def exclusive_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"another driver owns {path}") from exc
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid={os.getpid()}\n")
        handle.flush()
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def capture_remote_preflight(
    host: str,
    output_path: Path,
    timeout_seconds: int,
) -> dict[str, Any]:
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=15",
        host,
        REMOTE_PREFLIGHT,
    ]
    started = utc_now()
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        stdout = completed.stdout
        stderr = completed.stderr
        returncode = completed.returncode
        status = "captured" if returncode == 0 else "failed"
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        returncode = None
        status = "timed_out"
    value = (
        f"driver_version={DRIVER_VERSION}\n"
        f"status={status}\n"
        f"started_at={started.isoformat()}\n"
        f"host={host}\n"
        f"returncode={returncode}\n"
        "--- stdout ---\n"
        f"{stdout.rstrip()}\n"
        "--- stderr ---\n"
        f"{stderr.rstrip()}\n"
    )
    write_text_atomic(output_path, value)
    return {
        "status": status,
        "host": host,
        "returncode": returncode,
        "path": str(output_path.resolve()),
        "sha256": sha256_file(output_path),
    }


def assess_local_capacity(
    memory_free_percent: float | None,
    swap_total_mib: float | None,
    swap_free_mib: float | None,
    minimum_memory_free_percent: float,
    minimum_swap_free_mib: float,
) -> tuple[bool, list[str]]:
    reasons = []
    if memory_free_percent is None:
        reasons.append("memory availability could not be measured")
    elif memory_free_percent < minimum_memory_free_percent:
        reasons.append(
            f"available memory {memory_free_percent:.1f}% is below "
            f"{minimum_memory_free_percent:.1f}%"
        )
    if swap_total_mib is None or swap_free_mib is None:
        reasons.append("swap availability could not be measured")
    elif swap_total_mib > 0 and swap_free_mib < minimum_swap_free_mib:
        reasons.append(
            f"free swap {swap_free_mib:.1f} MiB is below "
            f"{minimum_swap_free_mib:.1f} MiB"
        )
    return not reasons, reasons


def parse_meminfo(text: str) -> dict[str, float]:
    values = {}
    for line in text.splitlines():
        match = re.fullmatch(r"([A-Za-z_()]+):\s+(\d+)\s+kB", line.strip())
        if match:
            values[match.group(1)] = int(match.group(2)) / 1024.0
    return values


def capture_local_preflight(
    output_path: Path,
    minimum_memory_free_percent: float,
    minimum_swap_free_mib: float,
) -> dict[str, Any]:
    system = platform.system()
    memory_free_percent = None
    swap_total_mib = None
    swap_free_mib = None
    raw: dict[str, Any] = {"system": system}

    if system == "Darwin":
        pressure = subprocess.run(
            ["memory_pressure"],
            check=False,
            capture_output=True,
            text=True,
        )
        swap = subprocess.run(
            ["sysctl", "vm.swapusage"],
            check=False,
            capture_output=True,
            text=True,
        )
        raw["memory_pressure"] = pressure.stdout
        raw["swapusage"] = swap.stdout
        memory_match = re.search(
            r"System-wide memory free percentage:\s*([0-9.]+)%",
            pressure.stdout,
        )
        swap_match = re.search(
            r"total\s*=\s*([0-9.]+)M.*free\s*=\s*([0-9.]+)M",
            swap.stdout,
        )
        if memory_match:
            memory_free_percent = float(memory_match.group(1))
        if swap_match:
            swap_total_mib = float(swap_match.group(1))
            swap_free_mib = float(swap_match.group(2))
    elif system == "Linux":
        meminfo_path = Path("/proc/meminfo")
        if meminfo_path.is_file():
            raw["meminfo"] = meminfo_path.read_text(encoding="utf-8")
            values = parse_meminfo(raw["meminfo"])
            total = values.get("MemTotal")
            available = values.get("MemAvailable")
            swap_total_mib = values.get("SwapTotal")
            swap_free_mib = values.get("SwapFree")
            if total and available is not None:
                memory_free_percent = available / total * 100.0

    safe, reasons = assess_local_capacity(
        memory_free_percent,
        swap_total_mib,
        swap_free_mib,
        minimum_memory_free_percent,
        minimum_swap_free_mib,
    )
    report = {
        "driver_version": DRIVER_VERSION,
        "captured_at": utc_now().isoformat(),
        "host": platform.node(),
        "system": system,
        "safe_to_start_claude": safe,
        "reasons": reasons,
        "memory_free_percent": memory_free_percent,
        "minimum_memory_free_percent": minimum_memory_free_percent,
        "swap_total_mib": swap_total_mib,
        "swap_free_mib": swap_free_mib,
        "minimum_swap_free_mib": minimum_swap_free_mib,
        "raw": raw,
    }
    write_json_atomic(output_path, report)
    return {
        "safe": safe,
        "reasons": reasons,
        "path": str(output_path.resolve()),
        "sha256": sha256_file(output_path),
        "memory_free_percent": memory_free_percent,
        "swap_free_mib": swap_free_mib,
    }


def empty_state() -> dict[str, Any]:
    return {
        "driver_version": DRIVER_VERSION,
        "created_at": utc_now().isoformat(),
        "updated_at": utc_now().isoformat(),
        "next_cycle": 1,
        "consecutive_no_data_progress_cycles": 0,
        "last_cycle": None,
    }


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return empty_state()
    state = load_json_object(path)
    if state.get("driver_version") != DRIVER_VERSION:
        raise ValueError(f"{path}: unsupported driver version")
    return state


def nullable_metric(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"invalid metric value: {value!r}")
    if value < 0:
        raise ValueError(f"negative metric value: {value!r}")
    return float(value)


def has_data_progress(report: dict[str, Any]) -> bool:
    metrics = report["metrics"]
    return any(
        nullable_metric(metrics[name]) > 0
        for name in (
            "new_retrieved_hours_this_cycle",
            "new_machine_gated_hours_this_cycle",
            "new_human_reviewed_hours_this_cycle",
            "new_final_accepted_hours_this_cycle",
        )
    )


def validate_report(report: dict[str, Any]) -> None:
    missing = [name for name in REPORT_SCHEMA["required"] if name not in report]
    if missing:
        raise ValueError("structured report is missing: " + ", ".join(missing))
    metrics = report.get("metrics")
    evidence = report.get("metric_evidence")
    if not isinstance(metrics, dict) or not isinstance(evidence, dict):
        raise ValueError("metrics and metric_evidence must be objects")
    for name in REPORT_SCHEMA["properties"]["metrics"]["required"]:
        if name not in metrics:
            raise ValueError(f"metrics.{name} is missing")
        nullable_metric(metrics[name])
    evidence_pairs = (
        ("retrieved_hours", "new_retrieved_hours_this_cycle"),
        ("machine_gated_candidate_hours", "new_machine_gated_hours_this_cycle"),
        ("human_reviewed_candidate_hours", "new_human_reviewed_hours_this_cycle"),
        ("final_accepted_hours", "new_final_accepted_hours_this_cycle"),
    )
    for total_name, delta_name in evidence_pairs:
        item = evidence.get(total_name)
        if nullable_metric(metrics[delta_name]) > 0 and not isinstance(item, dict):
            raise ValueError(f"positive metrics.{delta_name} requires metric evidence")
        if isinstance(item, dict):
            for field in ("path", "sha256", "field"):
                if not item.get(field):
                    raise ValueError(f"metric_evidence.{total_name}.{field} is missing")


def extract_structured_report(payload: dict[str, Any]) -> dict[str, Any]:
    candidates: list[Any] = [
        payload.get("structured_output"),
        payload.get("result"),
        payload,
    ]
    for candidate in candidates:
        if isinstance(candidate, str):
            try:
                candidate = json.loads(candidate)
            except json.JSONDecodeError:
                continue
        if isinstance(candidate, dict) and "cycle_status" in candidate:
            validate_report(candidate)
            return candidate
    raise ValueError("Claude output does not contain the required structured report")


def render_prompt(
    repo_root: Path,
    state_dir: Path,
    run_dir: Path,
    cycle_number: int,
    local_preflight: dict[str, Any],
    preflight: dict[str, Any],
    previous_report_path: Path | None,
) -> str:
    previous = str(previous_report_path) if previous_report_path else "none"
    return f"""
# Current task

Execute cycle {cycle_number} of the 10,000-hour Nepali TTS corpus program.

Repository: {repo_root}
Durable driver state: {state_dir}
This cycle's immutable evidence directory: {run_dir}
Local controller preflight: {local_preflight["path"]}
Local controller preflight SHA-256: {local_preflight["sha256"]}
Remote preflight: {preflight["path"]}
Remote preflight SHA-256: {preflight["sha256"]}
Previous structured cycle report: {previous}

Read `AGENTS.md`, `GOAL.md`, `PIPELINE.md`,
`audio_cleaning/docs/NEPALI_TTS_10000H_PLAN.md`, the current acquisition queue,
the latest program checkpoint, current `git status`, and relevant remote job
records before acting. Reconstruct state; do not repeat completed work.

## Non-negotiable execution constraints

- This 18 GiB local Mac is orchestration-only. Never run bulk audio decoding,
  model inference, alignment, diarization, embeddings, training, large Parquet
  work, or memory-intensive catalog scans locally.
- `omac` is the primary worker. Before substantial work, use the captured
  preflight and re-check memory pressure, swap, load, disk, competing processes,
  and serialized dependencies. Do not start a substantial job while capacity is
  unsafe. Start with a bounded pilot and low concurrency.
- Do not kill, reprioritize, or modify unrelated processes. Do not start a new
  direct job on `k2`; its serialized transfer is already managed.
- Do not copy credentials, expose secrets, purchase data, contact vendors,
  publish datasets, push commits, open PRs, or publish a blog post.
- Preserve frozen canonical v6 and its rollback artifact. Preserve all unrelated
  dirty-worktree changes.
- Never fabricate rights, provenance, revisions, transcripts, speaker identity,
  gender, quality scores, human review, fingerprints, or acceptance.

## Progress contract

Choose the highest-value safe milestone that produces additive corpus progress:

1. newly retrieved, prior-disjoint audio with pinned provenance and usable rights;
2. newly machine-gated TTS candidate hours with complete measured ledgers;
3. newly packaged rows ready for actual human listening review;
4. newly final-accepted hours backed by every required receipt.

Source discovery is useful only when it produces a concrete revision-pinned,
rights-audited retrieval candidate or immediately unblocks retrieval. Transfer
observability, liveness polling, monitoring scripts, documentation churn,
provenance-only audits, and additional scaffolding do not by themselves count
as corpus progress. Do not spend the cycle polishing those while an independent
acquisition or promotion route is executable.

If `omac` is temporarily saturated, use the cycle for light source/right/revision
work and prepare a bounded, resumable acquisition pilot, but do not claim
downloaded or accepted hours. Redirect away from blocked sources.

All hour totals and deltas in the report must come from a named field in a
content-hashed artifact. Use null when no authoritative total exists. A positive
delta without metric evidence is invalid. `final_accepted_hours` may come only
from the contract-aware counting receipt; machine-clean and unreviewed material
remain separate.

Carry one milestone through implementation and verification. Persist scripts,
tests, manifests, checksums, job records, and checkpoints in their established
locations. Return the required structured report only after completing the
cycle's work.
""".strip() + "\n"


def build_claude_command(
    executable: str,
    repo_root: Path,
    extra_dir: Path,
    model: str,
    effort: str,
    max_budget_usd: float | None,
) -> list[str]:
    command = [
        executable,
        "--safe-mode",
        "--print",
        "--model",
        model,
        "--effort",
        effort,
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(REPORT_SCHEMA, separators=(",", ":")),
        "--permission-mode",
        "dontAsk",
        "--add-dir",
        str(extra_dir),
        "--tools",
        *AVAILABLE_TOOLS,
        "--allowedTools",
        *ALLOWED_TOOLS,
        "--append-system-prompt",
        SYSTEM_PROMPT,
    ]
    if max_budget_usd is not None:
        command.extend(["--max-budget-usd", str(max_budget_usd)])
    return command


def run_claude(
    command: list[str],
    prompt: str,
    repo_root: Path,
    raw_output_path: Path,
    stderr_path: Path,
    timeout_seconds: int,
) -> tuple[int, bool]:
    with raw_output_path.open("w", encoding="utf-8") as stdout_handle:
        with stderr_path.open("w", encoding="utf-8") as stderr_handle:
            process = subprocess.Popen(
                command,
                cwd=repo_root,
                stdin=subprocess.PIPE,
                stdout=stdout_handle,
                stderr=stderr_handle,
                text=True,
            )
            try:
                process.communicate(prompt, timeout=timeout_seconds)
                return process.returncode, False
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                return process.returncode, True
            except KeyboardInterrupt:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise


def run_cycle(args: argparse.Namespace, state: dict[str, Any]) -> dict[str, Any]:
    repo_root = args.repo_root
    state_dir = args.state_dir
    cycle_number = int(state["next_cycle"])
    run_dir = state_dir / "runs" / f"{timestamp()}-cycle-{cycle_number:04d}"
    run_dir.mkdir(parents=True, exist_ok=False)

    local_preflight = capture_local_preflight(
        run_dir / "local_preflight.json",
        args.min_local_memory_free_percent,
        args.min_local_swap_free_mib,
    )
    preflight_path = run_dir / "remote_preflight.txt"
    if args.skip_remote_preflight:
        write_text_atomic(
            preflight_path,
            f"driver_version={DRIVER_VERSION}\nstatus=skipped\nhost={args.remote_host}\n",
        )
        preflight = {
            "status": "skipped",
            "host": args.remote_host,
            "returncode": None,
            "path": str(preflight_path.resolve()),
            "sha256": sha256_file(preflight_path),
        }
    else:
        preflight = capture_remote_preflight(
            args.remote_host,
            preflight_path,
            args.preflight_timeout_seconds,
        )

    previous_path = state_dir / "latest_report.json"
    previous_report_path = previous_path if previous_path.is_file() else None
    prompt = render_prompt(
        repo_root,
        state_dir,
        run_dir,
        cycle_number,
        local_preflight,
        preflight,
        previous_report_path,
    )
    prompt_path = run_dir / "prompt.md"
    write_text_atomic(prompt_path, prompt)

    run_record: dict[str, Any] = {
        "driver_version": DRIVER_VERSION,
        "cycle": cycle_number,
        "started_at": utc_now().isoformat(),
        "status": "dry_run" if args.dry_run else "running",
        "repo_root": str(repo_root),
        "state_dir": str(state_dir),
        "run_dir": str(run_dir),
        "prompt": {
            "path": str(prompt_path.resolve()),
            "sha256": sha256_file(prompt_path),
        },
        "local_preflight": local_preflight,
        "remote_preflight": preflight,
        "claude": {
            "executable": args.claude_command,
            "model": args.model,
            "effort": args.effort,
            "max_budget_usd": args.max_budget_usd,
            "timeout_seconds": args.cycle_timeout_seconds,
        },
    }
    run_record_path = run_dir / "run.json"
    write_json_atomic(run_record_path, run_record)

    if args.dry_run:
        return {
            "run_record": run_record,
            "report": None,
            "data_progress": False,
            "dry_run": True,
        }

    if not local_preflight["safe"]:
        run_record["status"] = "local_host_unsafe"
        run_record["finished_at"] = utc_now().isoformat()
        run_record["error"] = "; ".join(local_preflight["reasons"])
        write_json_atomic(run_record_path, run_record)
        return {
            "run_record": run_record,
            "report": None,
            "data_progress": False,
            "dry_run": False,
        }

    command = build_claude_command(
        args.claude_command,
        repo_root,
        state_dir.parent,
        args.model,
        args.effort,
        args.max_budget_usd,
    )
    raw_output_path = run_dir / "claude_output.json"
    stderr_path = run_dir / "claude_stderr.log"
    returncode, timed_out = run_claude(
        command,
        prompt,
        repo_root,
        raw_output_path,
        stderr_path,
        args.cycle_timeout_seconds,
    )

    run_record["finished_at"] = utc_now().isoformat()
    run_record["claude"].update(
        {
            "returncode": returncode,
            "timed_out": timed_out,
            "raw_output_path": str(raw_output_path.resolve()),
            "stderr_path": str(stderr_path.resolve()),
        }
    )
    report = None
    error = None
    if returncode == 0 and not timed_out:
        try:
            payload = load_json_object(raw_output_path)
            report = extract_structured_report(payload)
            write_json_atomic(run_dir / "report.json", report)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            error = str(exc)
    elif timed_out:
        error = f"Claude cycle exceeded {args.cycle_timeout_seconds} seconds"
    else:
        error = f"Claude exited with status {returncode}"

    data_progress = bool(report and has_data_progress(report))
    run_record["status"] = "completed" if report else "failed"
    run_record["data_progress"] = data_progress
    run_record["error"] = error
    write_json_atomic(run_record_path, run_record)
    return {
        "run_record": run_record,
        "report": report,
        "data_progress": data_progress,
        "dry_run": False,
    }


def update_state_after_cycle(
    state: dict[str, Any],
    result: dict[str, Any],
    state_path: Path,
) -> dict[str, Any]:
    if result["dry_run"]:
        return state
    report = result["report"]
    run_record = result["run_record"]
    state["updated_at"] = utc_now().isoformat()
    state["next_cycle"] = int(state["next_cycle"]) + 1
    state["consecutive_no_data_progress_cycles"] = (
        0
        if result["data_progress"]
        else int(state["consecutive_no_data_progress_cycles"]) + 1
    )
    state["last_cycle"] = {
        "cycle": run_record["cycle"],
        "run_dir": run_record["run_dir"],
        "status": run_record["status"],
        "data_progress": result["data_progress"],
        "error": run_record.get("error"),
    }
    write_json_atomic(state_path, state)
    if report:
        write_json_atomic(state_path.parent / "latest_report.json", report)
    return state


def build_parser() -> argparse.ArgumentParser:
    script_path = Path(__file__).resolve()
    repo_default = script_path.parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=repo_default)
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--remote-host", default=DEFAULT_REMOTE_HOST)
    parser.add_argument("--claude-command", default="claude")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", default=DEFAULT_EFFORT)
    parser.add_argument("--max-budget-usd", type=float, default=20.0)
    parser.add_argument("--max-cycles", type=int, default=1)
    parser.add_argument("--sleep-seconds", type=int, default=300)
    parser.add_argument("--cycle-timeout-seconds", type=int, default=7200)
    parser.add_argument("--preflight-timeout-seconds", type=int, default=45)
    parser.add_argument(
        "--max-no-progress-cycles",
        type=int,
        default=DEFAULT_MAX_NO_PROGRESS_CYCLES,
    )
    parser.add_argument(
        "--min-local-memory-free-percent",
        type=float,
        default=DEFAULT_MIN_LOCAL_MEMORY_FREE_PERCENT,
    )
    parser.add_argument(
        "--min-local-swap-free-mib",
        type=float,
        default=DEFAULT_MIN_LOCAL_SWAP_FREE_MIB,
    )
    parser.add_argument("--skip-remote-preflight", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def normalize_args(args: argparse.Namespace) -> argparse.Namespace:
    args.repo_root = args.repo_root.expanduser().resolve()
    args.state_dir = (
        args.state_dir.expanduser().resolve()
        if args.state_dir
        else default_state_dir(args.repo_root)
    )
    if args.max_cycles < 1:
        raise ValueError("--max-cycles must be positive")
    if args.sleep_seconds < 0:
        raise ValueError("--sleep-seconds must be nonnegative")
    if args.cycle_timeout_seconds < 1:
        raise ValueError("--cycle-timeout-seconds must be positive")
    if args.max_no_progress_cycles < 1:
        raise ValueError("--max-no-progress-cycles must be positive")
    if not 0 < args.min_local_memory_free_percent <= 100:
        raise ValueError("--min-local-memory-free-percent must be in (0, 100]")
    if args.min_local_swap_free_mib < 0:
        raise ValueError("--min-local-swap-free-mib must be nonnegative")
    if args.max_budget_usd is not None and args.max_budget_usd <= 0:
        raise ValueError("--max-budget-usd must be positive")
    verify_project(args.repo_root)
    if not args.dry_run and shutil.which(args.claude_command) is None:
        raise ValueError(f"Claude executable not found: {args.claude_command}")
    return args


def main() -> int:
    try:
        args = normalize_args(build_parser().parse_args())
        state_path = args.state_dir / "state.json"
        with exclusive_lock(args.state_dir / "driver.lock"):
            state = load_state(state_path)
            for index in range(args.max_cycles):
                result = run_cycle(args, state)
                run_dir = result["run_record"]["run_dir"]
                if result["dry_run"]:
                    print(f"Dry run prepared: {run_dir}")
                    return 0
                state = update_state_after_cycle(state, result, state_path)
                status = result["run_record"]["status"]
                progress = result["data_progress"]
                print(
                    f"Cycle {result['run_record']['cycle']}: "
                    f"status={status} data_progress={str(progress).lower()} "
                    f"run_dir={run_dir}",
                    flush=True,
                )
                if not result["report"]:
                    return 2
                if (
                    state["consecutive_no_data_progress_cycles"]
                    >= args.max_no_progress_cycles
                ):
                    print(
                        "Stopping after "
                        f"{state['consecutive_no_data_progress_cycles']} consecutive "
                        "cycles without new retrieved, gated, reviewed, or accepted hours.",
                        file=sys.stderr,
                    )
                    return 3
                if index + 1 < args.max_cycles and args.sleep_seconds:
                    time.sleep(args.sleep_seconds)
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
