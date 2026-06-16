#!/usr/bin/env python3
"""Capture a sanitized read-only k2 utilization snapshot."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT = CATALOG / "k2_utilization_audit_20260614.json"
DEFAULT_PASSWORD = "codingjokers"

TOKEN_RE = re.compile(r"hf_[A-Za-z0-9_\\-]+")
ASSIGNMENT_TOKEN_RE = re.compile(r"(HF_TOKEN=)(\S+)")


REMOTE_SCRIPT = r"""
echo SECTION:HOST
hostname
date
uptime
sw_vers 2>/dev/null || true
echo SECTION:CPU
sysctl -n hw.ncpu hw.memsize 2>/dev/null || true
top -l 1 -n 20 -stats pid,command,cpu,mem,state,time 2>/dev/null || true
echo SECTION:MEM
vm_stat 2>/dev/null || true
echo SECTION:DISK
df -h / /Volumes/T9 2>/dev/null || df -h
echo SECTION:GPU
system_profiler SPDisplaysDataType 2>/dev/null | egrep "Chipset Model|Cores|VRAM|Metal|Displays" || true
echo SECTION:PROCS
ps auxww | egrep -i "python|ffmpeg|yt-dlp|whisper|asr|tts|indicvoices|audio|vad|clean" | egrep -v "egrep" | head -n 80 || true
"""


def sanitize(text: str) -> str:
    text = TOKEN_RE.sub("hf_[REDACTED]", text)
    text = ASSIGNMENT_TOKEN_RE.sub(r"\1[REDACTED]", text)
    return text


def split_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = "preamble"
    for line in text.splitlines():
        if line.startswith("SECTION:"):
            current = line.split(":", 1)[1].strip().lower()
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return {key: "\n".join(lines).strip() for key, lines in sections.items()}


def parse_top_cpu(cpu_section: str) -> dict[str, float | None]:
    match = re.search(r"CPU usage:\s*([0-9.]+)% user,\s*([0-9.]+)% sys,\s*([0-9.]+)% idle", cpu_section)
    if not match:
        return {"user_pct": None, "sys_pct": None, "idle_pct": None}
    return {
        "user_pct": float(match.group(1)),
        "sys_pct": float(match.group(2)),
        "idle_pct": float(match.group(3)),
    }


def parse_load(host_section: str) -> dict[str, float | None]:
    match = re.search(r"load averages?:\s*([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)", host_section)
    if not match:
        return {"load_1m": None, "load_5m": None, "load_15m": None}
    return {
        "load_1m": float(match.group(1)),
        "load_5m": float(match.group(2)),
        "load_15m": float(match.group(3)),
    }


def parse_ncpu_mem(cpu_section: str) -> dict[str, int | None]:
    numbers = [line.strip() for line in cpu_section.splitlines() if line.strip().isdigit()]
    ncpu = int(numbers[0]) if len(numbers) >= 1 else None
    mem_bytes = int(numbers[1]) if len(numbers) >= 2 else None
    return {"cpu_count": ncpu, "mem_bytes": mem_bytes}


def parse_disk(disk_section: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in disk_section.splitlines():
        parts = line.split()
        if not parts or parts[0] == "Filesystem" or len(parts) < 6:
            continue
        rows.append(
            {
                "filesystem": parts[0],
                "size": parts[1],
                "used": parts[2],
                "available": parts[3],
                "capacity": parts[4],
                "mount": parts[-1],
            }
        )
    return rows


def summarize_processes(procs: str) -> dict[str, Any]:
    lines = [line for line in procs.splitlines() if line.strip()]
    clean_terms = re.compile(r"indicvoices|yt-dlp|whisper|asr_work|tts_handoffs|tts_audio|clean_audio|vad", re.I)
    clean_lines = [line for line in lines if clean_terms.search(line)]
    active_clean_lines = [
        line
        for line in clean_lines
        if not re.search(r"limbu_review_server|sirittsd|audioanalyticsd|coreaudiod|download_hf_corpora", line, re.I)
    ]
    return {
        "matching_process_lines": len(lines),
        "clean_audio_related_process_lines": len(clean_lines),
        "active_clean_audio_job_lines": len(active_clean_lines),
        "clean_audio_process_samples": active_clean_lines[:20],
    }


def run_ssh(user_host: str, timeout_sec: int, password: str) -> tuple[int, str, str]:
    base = [
        "ssh",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        f"ConnectTimeout={min(timeout_sec, 15)}",
        user_host,
        REMOTE_SCRIPT,
    ]
    env = os.environ.copy()
    if env.get("SSHPASS"):
        cmd = ["sshpass", "-e", *base]
    elif password:
        cmd = ["sshpass", "-p", password, *base]
    else:
        cmd = [*base[:1], "-o", "BatchMode=yes", *base[1:]]
    proc = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout_sec, env=env, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-host", default="k2@100.97.238.103")
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--timeout-sec", type=int, default=30)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    try:
        returncode, stdout, stderr = run_ssh(args.user_host, args.timeout_sec, args.password)
    except Exception as exc:  # pragma: no cover - operational fallback
        returncode, stdout, stderr = 255, "", str(exc)

    sanitized_stdout = sanitize(stdout)
    sanitized_stderr = sanitize(stderr)
    sections = split_sections(sanitized_stdout)
    cpu = parse_top_cpu(sections.get("cpu", ""))
    load = parse_load(sections.get("host", ""))
    host_shape = parse_ncpu_mem(sections.get("cpu", ""))
    disk_rows = parse_disk(sections.get("disk", ""))
    procs = summarize_processes(sections.get("procs", ""))
    cpu_count = host_shape["cpu_count"] or 0
    load_1m = load["load_1m"] or 0.0
    idle_pct = cpu["idle_pct"]
    utilization_state = "unknown"
    if returncode == 0 and idle_pct is not None and cpu_count:
        if idle_pct >= 75 and load_1m < cpu_count * 0.25:
            utilization_state = "underused_for_clean_audio"
        elif idle_pct >= 40:
            utilization_state = "available_with_some_load"
        else:
            utilization_state = "busy"

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": args.user_host,
        "status": "ok" if returncode == 0 else "ssh_unavailable",
        "ssh_returncode": returncode,
        "utilization_state": utilization_state,
        "cpu": {**host_shape, **load, **cpu},
        "disk_rows": disk_rows,
        "gpu_summary": sections.get("gpu", ""),
        "process_summary": procs,
        "sanitization": {
            "hf_token_present_after_redaction": bool(TOKEN_RE.search(sanitized_stdout + sanitized_stderr)),
            "redaction_rule": "HF token-like strings are replaced with hf_[REDACTED] before artifact write.",
        },
        "known_holes": [
            "This is a point-in-time utilization snapshot, not a scheduler trace.",
            "Apple GPU/Neural Engine utilization is not sampled because available read-only macOS tools do not expose reliable per-job utilization without privileged powermetrics.",
            "Process classification is keyword-based and can miss clean-audio jobs with unrelated command names.",
        ],
        "next_action": (
            "k2 has spare CPU/disk capacity, but current clean-audio blockers are human listening labels, "
            "license/internal-repeat policy decisions, final packaging, or explicit approval for guarded YouTube."
        ),
        "sections": sections,
        "stderr": sanitized_stderr,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out} status={out['status']} utilization_state={utilization_state}")


if __name__ == "__main__":
    main()
