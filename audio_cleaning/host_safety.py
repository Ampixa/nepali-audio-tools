#!/usr/bin/env python3
"""Fail-closed host checks shared by heavy audio and model entry points."""

from __future__ import annotations

import os
import platform
import subprocess


MIN_HEAVY_WORKER_MEMORY_BYTES = 32 * 1024**3


def total_memory_bytes() -> int:
    if platform.system() == "Darwin":
        completed = subprocess.run(
            ["sysctl", "-n", "hw.memsize"],
            check=True,
            capture_output=True,
            text=True,
        )
        return int(completed.stdout.strip())
    page_size = os.sysconf("SC_PAGE_SIZE")
    page_count = os.sysconf("SC_PHYS_PAGES")
    return int(page_size) * int(page_count)


def require_heavy_worker(
    job_class: str,
    *,
    minimum_memory_bytes: int = MIN_HEAVY_WORKER_MEMORY_BYTES,
) -> int:
    if not job_class.strip():
        raise ValueError("heavy job class must be nonempty")
    try:
        memory_bytes = total_memory_bytes()
    except (OSError, subprocess.SubprocessError, TypeError, ValueError) as exc:
        raise RuntimeError("cannot verify host memory; refusing heavy compute") from exc
    if memory_bytes < minimum_memory_bytes:
        memory_gib = memory_bytes / 1024**3
        minimum_gib = minimum_memory_bytes / 1024**3
        raise RuntimeError(
            f"refusing {job_class}: host has {memory_gib:.1f} GiB RAM; "
            f"heavy workers require at least {minimum_gib:.0f} GiB"
        )
    return memory_bytes
