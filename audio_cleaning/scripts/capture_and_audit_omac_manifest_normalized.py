#!/usr/bin/env python3
"""Capture and audit the exact manifest-normalized OMAC chain after rollover."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
from types import ModuleType
from typing import Any


RUNNER_VERSION = "omac_manifest_normalized_capture_and_audit_v1"
CONTROLLER_ID = "k2_to_omac_controller_manifest_normalized_20260724T020820Z"
ROLLOVER_ID = "omac_manifest_normalized_rollover_20260724T020820Z"
CAPTURE_ID_PATTERN = re.compile(r"^[0-9]{8}T[0-9]{6}Z$")
SAFE_HOST = re.compile(r"^[A-Za-z0-9_.@-]+$")
SAFE_REMOTE_ROOT = re.compile(r"^/[A-Za-z0-9_./+-]+$")
CAPTURE_WRAPPER_FILENAME = "capture_omac_manifest_normalized_job_liveness.sh"
CAPTURE_WRAPPER_SHA256 = (
    "291fbe8da1d6db7e2e0852aa877b953719d19e6e22acf985e5b1f1e64b5b8d67"
)
BUNDLE_AUDITOR_FILENAME = "audit_omac_manifest_normalized_snapshot_bundle.py"
BUNDLE_AUDITOR_SHA256 = (
    "397d6971768732f09b5a8bab78c4157df02357b35ffe30eeff94d5268e6f4b25"
)
SNAPSHOT_MATERIALIZER_FILENAME = "materialize_remote_job_snapshot.py"
SNAPSHOT_MATERIALIZER_SHA256 = (
    "cdce2daf4922cf65ba1a6fbfe2497fa13cb600d4f91240600ba12cb96d592205"
)
SUCCESSFUL_ROLLOVER_STATUSES = {
    "launched_normalized_manifest_same_version_receiver_with_guarded_downstream_chain",
    "launched_normalized_manifest_openrsync_fallback_with_guarded_downstream_chain",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def scripts_dir() -> Path:
    return Path(__file__).resolve().parent


def load_bundle_auditor() -> tuple[ModuleType, Path]:
    path = scripts_dir() / BUNDLE_AUDITOR_FILENAME
    observed_sha256 = sha256_file(path)
    if observed_sha256 != BUNDLE_AUDITOR_SHA256:
        raise ValueError(
            "manifest-normalized bundle auditor hash mismatch: "
            f"expected {BUNDLE_AUDITOR_SHA256}, observed {observed_sha256}"
        )
    spec = importlib.util.spec_from_file_location(
        "_pinned_omac_manifest_normalized_snapshot_bundle", path
    )
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load bundle auditor: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def load_snapshot_materializer() -> tuple[ModuleType, Path]:
    path = scripts_dir() / SNAPSHOT_MATERIALIZER_FILENAME
    observed_sha256 = sha256_file(path)
    if observed_sha256 != SNAPSHOT_MATERIALIZER_SHA256:
        raise ValueError(
            "remote job snapshot materializer hash mismatch: "
            f"expected {SNAPSHOT_MATERIALIZER_SHA256}, observed {observed_sha256}"
        )
    spec = importlib.util.spec_from_file_location(
        "_pinned_remote_job_snapshot_materializer", path
    )
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load snapshot materializer: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def validate_rollover_receipt(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("rollover receipt must be a JSON object")
    if value.get("receipt_version") != "omac_manifest_normalized_serialized_rollover_v1":
        raise ValueError("rollover receipt version mismatch")
    if value.get("status") not in SUCCESSFUL_ROLLOVER_STATUSES:
        raise ValueError("manifest-normalized rollover is not complete")
    if value.get("controller_id") != CONTROLLER_ID:
        raise ValueError("rollover receipt controller ID mismatch")
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        observed = value.get(field)
        if (
            isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or float(observed) != 0.0
        ):
            raise ValueError(f"rollover receipt {field} must remain zero")
    return value


def validate_host(value: str, label: str) -> str:
    if not SAFE_HOST.fullmatch(value) or value.startswith("-"):
        raise ValueError(f"unsafe {label}: {value!r}")
    return value


def validate_remote_root(value: str) -> PurePosixPath:
    if not SAFE_REMOTE_ROOT.fullmatch(value):
        raise ValueError(f"unsafe OMAC root: {value!r}")
    path = PurePosixPath(value)
    if ".." in path.parts:
        raise ValueError(f"unsafe OMAC root: {value!r}")
    return path


def capture_and_audit(
    *,
    capture_id: str,
    catalog: Path,
    omac_host: str,
    omac_root: str,
    ssh_bin: str = "ssh",
    omac_ssh_host_name: str = "",
    omac_ssh_host_key_alias: str = "",
) -> dict[str, Any]:
    if not CAPTURE_ID_PATTERN.fullmatch(capture_id):
        raise ValueError("capture ID must use YYYYMMDDTHHMMSSZ")
    validate_host(omac_host, "OMAC SSH host")
    if omac_ssh_host_name:
        validate_host(omac_ssh_host_name, "OMAC SSH HostName")
    if omac_ssh_host_key_alias:
        validate_host(omac_ssh_host_key_alias, "OMAC SSH HostKeyAlias")
    remote_root = validate_remote_root(omac_root)
    catalog = catalog.resolve()
    catalog.mkdir(parents=True, exist_ok=True)

    capture_dir = catalog / f"omac_job_liveness_{capture_id}"
    local_rollover_receipt = (
        catalog / f"omac_manifest_normalized_rollover_receipt_{capture_id}.json"
    )
    bundle_dir = catalog / f"omac_manifest_normalized_snapshot_bundle_{capture_id}"
    for path in (capture_dir, local_rollover_receipt, bundle_dir):
        if path.exists():
            raise ValueError(f"capture output already exists: {path}")

    capture_wrapper = scripts_dir() / CAPTURE_WRAPPER_FILENAME
    observed_capture_sha256 = sha256_file(capture_wrapper)
    if observed_capture_sha256 != CAPTURE_WRAPPER_SHA256:
        raise ValueError(
            "manifest-normalized capture wrapper hash mismatch: "
            f"expected {CAPTURE_WRAPPER_SHA256}, observed {observed_capture_sha256}"
        )
    bundle_auditor, bundle_auditor_path = load_bundle_auditor()
    snapshot_materializer, snapshot_materializer_path = (
        load_snapshot_materializer()
    )

    remote_receipt = remote_root / "checkpoints" / f"{ROLLOVER_ID}.json"
    ssh_command = [
        ssh_bin,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=12",
        "-o",
        "ServerAliveInterval=12",
        "-o",
        "ServerAliveCountMax=2",
    ]
    if omac_ssh_host_name:
        ssh_command.extend(["-o", f"HostName={omac_ssh_host_name}"])
    if omac_ssh_host_key_alias:
        ssh_command.extend(["-o", f"HostKeyAlias={omac_ssh_host_key_alias}"])
    ssh_command.extend(
        [
            omac_host,
            f"/bin/cat -- {shlex.quote(str(remote_receipt))}",
        ]
    )
    receipt_process = subprocess.run(
        ssh_command,
        text=True,
        capture_output=True,
        timeout=45,
        check=False,
    )
    if receipt_process.returncode != 0:
        raise RuntimeError(
            "manifest-normalized rollover receipt is unavailable; "
            "no capture or audit was started"
        )
    try:
        receipt = validate_rollover_receipt(json.loads(receipt_process.stdout))
    except json.JSONDecodeError as exc:
        raise ValueError("remote rollover receipt is not valid JSON") from exc
    write_json_atomic(local_rollover_receipt, receipt)

    environment = os.environ.copy()
    environment.update(
        {
            "OMAC_CAPTURE_ID": capture_id,
            "OMAC_LIVENESS_CATALOG": str(catalog),
            "OMAC_HOST": omac_host,
            "OMAC_NEPALI_TTS_ROOT": str(remote_root),
            "SSH_BIN": ssh_bin,
            "OMAC_SSH_HOST_NAME": omac_ssh_host_name,
            "OMAC_SSH_HOST_KEY_ALIAS": omac_ssh_host_key_alias,
        }
    )
    capture_process = subprocess.run(
        ["sh", str(capture_wrapper)],
        env=environment,
        text=True,
        capture_output=True,
        timeout=90,
        check=False,
    )
    if capture_process.returncode != 0:
        raise RuntimeError(
            "manifest-normalized liveness capture failed: "
            f"exit {capture_process.returncode}"
        )
    expected_snapshot = (capture_dir / "snapshot.json").resolve()
    expected_line = f"snapshot={expected_snapshot}"
    if capture_process.stdout.strip() != expected_line or not expected_snapshot.is_file():
        raise ValueError("capture wrapper did not produce the exact expected snapshot")

    materialization_result = snapshot_materializer.materialize(
        expected_snapshot, capture_dir
    )
    bundle_result = bundle_auditor.audit(
        expected_snapshot, local_rollover_receipt, bundle_dir
    )
    runner_receipt_path = bundle_dir / "capture_runner_receipt.json"
    runner_result = {
        "runner_version": RUNNER_VERSION,
        "status": "verified_post_rollover_snapshot_captured_and_audited",
        "capture_id": capture_id,
        "host": omac_host,
        "remote_rollover_receipt": str(remote_receipt),
        "local_rollover_receipt": {
            "path": str(local_rollover_receipt),
            "sha256": sha256_file(local_rollover_receipt),
        },
        "snapshot": {
            "path": str(expected_snapshot),
            "sha256": sha256_file(expected_snapshot),
        },
        "capture_wrapper": {
            "path": str(capture_wrapper),
            "sha256": CAPTURE_WRAPPER_SHA256,
        },
        "bundle_auditor": {
            "path": str(bundle_auditor_path),
            "sha256": BUNDLE_AUDITOR_SHA256,
        },
        "snapshot_materializer": {
            "path": str(snapshot_materializer_path),
            "sha256": SNAPSHOT_MATERIALIZER_SHA256,
            "receipt": str(capture_dir / "materialization_receipt.json"),
            "receipt_sha256": sha256_file(
                capture_dir / "materialization_receipt.json"
            ),
            "materialized_record_count": materialization_result.get(
                "materialized_record_count"
            ),
        },
        "bundle_receipt": {
            "path": str(bundle_dir / "bundle_receipt.json"),
            "sha256": sha256_file(bundle_dir / "bundle_receipt.json"),
            "status": bundle_result.get("status"),
        },
        "remote_action": "read_only_receipt_fetch_and_liveness_capture",
        "downstream_compute_started": False,
        "checkpoint_promotion_authorized": False,
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "Read-only receipt retrieval, liveness capture, and audit execution "
            "grant no transfer completion, corpus promotion, or accepted hours."
        ),
    }
    write_json_atomic(runner_receipt_path, runner_result)
    return runner_result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture-id", required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--omac-host", default=os.environ.get("OMAC_HOST", "omac"))
    parser.add_argument(
        "--omac-root",
        default=os.environ.get(
            "OMAC_NEPALI_TTS_ROOT", "/Users/omac/nepali_tts_10000h"
        ),
    )
    parser.add_argument("--ssh-bin", default=os.environ.get("SSH_BIN", "ssh"))
    parser.add_argument(
        "--omac-ssh-host-name",
        default=os.environ.get("OMAC_SSH_HOST_NAME", ""),
    )
    parser.add_argument(
        "--omac-ssh-host-key-alias",
        default=os.environ.get("OMAC_SSH_HOST_KEY_ALIAS", ""),
    )
    args = parser.parse_args()
    try:
        result = capture_and_audit(
            capture_id=args.capture_id,
            catalog=args.catalog,
            omac_host=args.omac_host,
            omac_root=args.omac_root,
            ssh_bin=args.ssh_bin,
            omac_ssh_host_name=args.omac_ssh_host_name,
            omac_ssh_host_key_alias=args.omac_ssh_host_key_alias,
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
