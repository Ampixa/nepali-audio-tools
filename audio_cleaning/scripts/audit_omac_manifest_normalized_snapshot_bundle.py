#!/usr/bin/env python3
"""Run the pinned post-rollover OMAC audits against one liveness snapshot."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from types import ModuleType
from typing import Any


BUNDLE_VERSION = "omac_manifest_normalized_snapshot_bundle_v1"
BUNDLE_STATUS = "verified_manifest_normalized_live_snapshot_bundle"
REMOTE_JOB_ROOT = PurePosixPath("/Users/omac/nepali_tts_10000h/jobs")
CONTROLLER_ID = "k2_to_omac_controller_manifest_normalized_20260724T020820Z"
OLD_CONTROLLER_ID = "k2_to_omac_controller_receiver_rsync3_20260724T003330Z"
OLD_TRANSFER_ID = "k2_to_omac_v2_resume_r1_20260724T013932Z"
V1_TRANSFER_ID = "k2_to_omac_v1_resume_20260716T211657Z"
V2_MANIFEST_SHA256 = (
    "212b5d4218abc42fa52d944c0de51941c15a703df52d0d8debf3b357678c2a77"
)
V1_MANIFEST_SHA256 = (
    "728d8656734ed1c5952328d740d786bc4da71babe1d083808722d55091eb7f84"
)
EFFECTIVE_MANIFEST_SHA256 = (
    "6ef01adcc456d7dc27867986d94224560d23d31e97aca8d4242c4d327b4e03d1"
)
REMOTE_RSYNC_BINARY = "/opt/homebrew/bin/rsync"
BUNDLED_LOCAL_RSYNC_BINARY = (
    "/Users/omac/nepali_tts_10000h/tools/rsync-3.4.1/run_rsync.sh"
)
BANDWIDTH_LIMIT_KIB = 5000
MANIFEST_TOTAL_LINES = 86
MANIFEST_COMMENT_LINES_EXCLUDED = 5
MANIFEST_BLANK_LINES_EXCLUDED = 0
MANIFEST_DATA_LINES = 81
MAX_CONTROLLER_AGE_SEC = 180.0
MAX_TRANSFER_ACTIVITY_AGE_SEC = 300.0
MAX_NAMED_ACTIVITY_AGE_SEC = 14400.0
MAX_DEPENDENT_HEARTBEAT_AGE_SEC = 900.0
TRANSFER_ID_PATTERN = re.compile(
    r"^k2_to_omac_v2_resume_r[1-9][0-9]*_[0-9]{8}T[0-9]{6}Z$"
)

DEPENDENT_CONTRACT_FILENAME = "omac_manifest_normalized_dependent_chain_v1.json"
DEPENDENT_CONTRACT_SHA256 = (
    "12a8bd846fb4d4f2f662985b80154617b69da995668aa4e6f77bda2bd643e778"
)
DEPENDENT_JOB_IDS = (
    "omac_post_transfer_audits_manifest_normalized_20260724T020820Z",
    "omac_queryable_reproduction_audit_manifest_normalized_20260724T020820Z",
    "omac_indicvoices_ast_pilot_manifest_normalized_20260724T020820Z",
    "omac_indicvoices_fingerprint_audit_manifest_normalized_20260724T020820Z",
    "omac_indicvoices_ast_full_quality_manifest_normalized_20260724T020820Z",
)

AUDITOR_SPECS = {
    "named_liveness": {
        "filename": "audit_remote_named_job_liveness.py",
        "sha256": "60ac22f3d63c89633b2839c754dccb9b4b6499ceefd1461d69b27e16f58993c8",
        "output": "named_liveness.json",
        "success_status": "verified_live_transfer_with_stale_superseded_records",
    },
    "transfer_resume": {
        "filename": "audit_omac_transfer_resume.py",
        "sha256": "6357d20c12d76ff0e778cac48b8ea140401289b8e84c866495750b763edffa28",
        "output": "transfer_resume.json",
        "success_status": "verified_omac_v2_resume_live",
    },
    "downstream_chain": {
        "filename": "audit_omac_downstream_relaunch.py",
        "sha256": "e76c52091555c4acb8c96231c2affd633ff872df18ba7dd727bcbd163ffe0e13",
        "output": "downstream_chain.json",
        "success_status": "verified_omac_downstream_relaunch_waiting",
    },
}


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
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def require_zero_hours(value: dict[str, Any], label: str) -> None:
    for field in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        observed = value.get(field)
        if isinstance(observed, bool) or not isinstance(observed, (int, float)):
            raise ValueError(f"{label}.{field} must be numeric")
        if float(observed) != 0.0:
            raise ValueError(f"{label}.{field} must remain zero")


def require_exact(value: Any, expected: Any, label: str) -> None:
    if value != expected:
        raise ValueError(f"{label} mismatch: expected {expected!r}, observed {value!r}")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def dependent_contract_path() -> Path:
    return (
        repo_root()
        / "audio_cleaning"
        / "sources"
        / DEPENDENT_CONTRACT_FILENAME
    )


def load_pinned_auditor(name: str) -> tuple[ModuleType, Path]:
    try:
        spec_record = AUDITOR_SPECS[name]
    except KeyError as exc:
        raise ValueError(f"unknown auditor: {name}") from exc
    path = Path(__file__).resolve().with_name(str(spec_record["filename"]))
    observed_sha256 = sha256_file(path)
    if observed_sha256 != spec_record["sha256"]:
        raise ValueError(
            f"{name} auditor hash mismatch: expected {spec_record['sha256']}, "
            f"observed {observed_sha256}"
        )
    module_spec = importlib.util.spec_from_file_location(
        f"_pinned_{name}_auditor", path
    )
    if module_spec is None or module_spec.loader is None:
        raise ValueError(f"cannot load {name} auditor: {path}")
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module, path


def validate_rollover_receipt(
    receipt: dict[str, Any], snapshot: dict[str, Any]
) -> str:
    require_exact(
        receipt.get("receipt_version"),
        "omac_manifest_normalized_serialized_rollover_v1",
        "rollover receipt version",
    )
    allowed_statuses = {
        "launched_normalized_manifest_same_version_receiver_with_guarded_downstream_chain",
        "launched_normalized_manifest_openrsync_fallback_with_guarded_downstream_chain",
    }
    status = receipt.get("status")
    if status not in allowed_statuses:
        raise ValueError(f"rollover receipt status is not successful: {status!r}")
    require_exact(receipt.get("old_controller_id"), OLD_CONTROLLER_ID, "old controller ID")
    require_exact(receipt.get("old_transfer_id"), OLD_TRANSFER_ID, "old transfer ID")
    require_exact(receipt.get("controller_id"), CONTROLLER_ID, "controller ID")
    require_exact(
        receipt.get("remote_rsync_binary"),
        REMOTE_RSYNC_BINARY,
        "remote rsync binary",
    )
    require_exact(
        receipt.get("dependent_job_ids"),
        list(DEPENDENT_JOB_IDS),
        "dependent job IDs",
    )
    require_exact(
        receipt.get("downstream_compute_started"),
        False,
        "downstream compute state",
    )
    require_zero_hours(receipt, "rollover_receipt")

    boundary_attempt = receipt.get("natural_boundary_attempt")
    if (
        isinstance(boundary_attempt, bool)
        or not isinstance(boundary_attempt, int)
        or boundary_attempt < 1
    ):
        raise ValueError("natural boundary attempt must be a positive integer")

    normalization = receipt.get("manifest_normalization")
    if not isinstance(normalization, dict):
        raise ValueError("manifest normalization receipt is missing")
    require_exact(
        normalization.get("source_manifest_sha256"),
        V2_MANIFEST_SHA256,
        "source manifest SHA-256",
    )
    require_exact(
        normalization.get("effective_manifest_sha256"),
        EFFECTIVE_MANIFEST_SHA256,
        "effective manifest SHA-256",
    )
    require_exact(
        normalization.get("comment_lines_excluded"),
        MANIFEST_COMMENT_LINES_EXCLUDED,
        "excluded comment line count",
    )
    require_exact(
        normalization.get("data_lines"),
        MANIFEST_DATA_LINES,
        "manifest data line count",
    )

    transfer_path = PurePosixPath(str(receipt.get("transfer_path") or ""))
    controller_path = PurePosixPath(str(receipt.get("controller_path") or ""))
    expected_controller_path = REMOTE_JOB_ROOT / f"{CONTROLLER_ID}.json"
    require_exact(controller_path, expected_controller_path, "controller path")
    if transfer_path.parent != REMOTE_JOB_ROOT or transfer_path.suffix != ".json":
        raise ValueError("transfer path is outside the exact OMAC job root")
    transfer_id = transfer_path.stem
    if not TRANSFER_ID_PATTERN.fullmatch(transfer_id):
        raise ValueError(f"unexpected normalized transfer job ID: {transfer_id!r}")
    require_exact(
        PurePosixPath(str(normalization.get("effective_manifest") or "")),
        REMOTE_JOB_ROOT / f"{transfer_id}.files-from",
        "effective manifest path",
    )

    controller_job = (snapshot.get("controller") or {}).get("job") or {}
    require_exact(
        controller_job.get("controller_id"),
        CONTROLLER_ID,
        "snapshot controller ID",
    )
    require_exact(
        PurePosixPath(str(controller_job.get("current_job") or "")),
        transfer_path,
        "snapshot current transfer path",
    )
    current_records = [
        record
        for record in snapshot.get("transfer_records") or []
        if PurePosixPath(str(record.get("path") or "")) == transfer_path
    ]
    if len(current_records) != 1:
        raise ValueError("snapshot current transfer record missing or duplicated")
    current_job = current_records[0].get("job") or {}
    require_exact(
        current_job.get("job_id"), transfer_id, "snapshot current transfer job ID"
    )

    controller_pid = receipt.get("controller_pid")
    transfer_pid = receipt.get("transfer_pid")
    rsync_pid = receipt.get("rsync_pid")
    for value, label in (
        (controller_pid, "controller PID"),
        (transfer_pid, "transfer PID"),
        (rsync_pid, "rsync PID"),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"rollover receipt {label} must be a positive integer")
    require_exact(
        controller_job.get("pid"), controller_pid, "snapshot controller PID"
    )
    require_exact(current_job.get("pid"), transfer_pid, "snapshot transfer PID")
    require_exact(
        current_job.get("active_rsync_pid"), rsync_pid, "snapshot active rsync PID"
    )
    require_exact(
        current_job.get("remote_rsync_binary"),
        REMOTE_RSYNC_BINARY,
        "snapshot remote rsync binary",
    )

    receiver_probe = receipt.get("receiver_probe")
    if not isinstance(receiver_probe, dict):
        raise ValueError("receiver probe receipt is missing")
    selected_local_rsync = receipt.get("selected_local_rsync_binary")
    if status.startswith("launched_normalized_manifest_same_version"):
        require_exact(
            receiver_probe.get("status"),
            "passed_same_version_receiver_probe",
            "receiver probe status",
        )
        require_exact(
            receiver_probe.get("verified_equal"), True, "receiver probe equality"
        )
        require_exact(
            selected_local_rsync,
            BUNDLED_LOCAL_RSYNC_BINARY,
            "same-version local rsync binary",
        )
    else:
        require_exact(
            receiver_probe.get("status"),
            "failed_same_version_probe_fallback_openrsync",
            "receiver probe fallback status",
        )
        require_exact(
            receiver_probe.get("verified_equal"), False, "receiver probe equality"
        )
        require_exact(
            selected_local_rsync,
            "/usr/bin/rsync",
            "fallback local rsync binary",
        )
    require_exact(
        current_job.get("rsync_binary"),
        selected_local_rsync,
        "snapshot selected local rsync binary",
    )
    return transfer_id


def audit(
    snapshot_path: Path, rollover_receipt_path: Path, output_dir: Path
) -> dict[str, Any]:
    snapshot_path = snapshot_path.resolve()
    rollover_receipt_path = rollover_receipt_path.resolve()
    output_dir = output_dir.resolve()
    if output_dir.exists():
        raise ValueError(f"output directory already exists: {output_dir}")

    snapshot = load_json(snapshot_path)
    rollover_receipt = load_json(rollover_receipt_path)
    require_zero_hours(snapshot, "snapshot")
    transfer_id = validate_rollover_receipt(rollover_receipt, snapshot)

    contract_path = dependent_contract_path()
    observed_contract_sha256 = sha256_file(contract_path)
    if observed_contract_sha256 != DEPENDENT_CONTRACT_SHA256:
        raise ValueError(
            "dependent contract hash mismatch: "
            f"expected {DEPENDENT_CONTRACT_SHA256}, observed {observed_contract_sha256}"
        )
    contract = load_json(contract_path)
    require_exact(contract.get("controller_id"), CONTROLLER_ID, "contract controller ID")
    require_exact(
        [row.get("job_id") for row in contract.get("dependents") or []],
        list(DEPENDENT_JOB_IDS),
        "contract dependent job IDs",
    )
    require_zero_hours(contract, "dependent_contract")

    loaded_auditors = {
        name: load_pinned_auditor(name) for name in AUDITOR_SPECS
    }
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary_dir = Path(
        tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=output_dir.parent)
    )
    try:
        named_output = temporary_dir / str(AUDITOR_SPECS["named_liveness"]["output"])
        named_result = loaded_auditors["named_liveness"][0].audit(
            snapshot_path=snapshot_path,
            dependent_contract_path=contract_path,
            expected_controller_id=CONTROLLER_ID,
            expected_stale_running_records=0,
            max_current_activity_age_sec=MAX_NAMED_ACTIVITY_AGE_SEC,
            max_dependent_heartbeat_age_sec=MAX_DEPENDENT_HEARTBEAT_AGE_SEC,
            output=named_output,
        )
        transfer_output = temporary_dir / str(
            AUDITOR_SPECS["transfer_resume"]["output"]
        )
        transfer_result = loaded_auditors["transfer_resume"][0].audit(
            snapshot_path=snapshot_path,
            expected_controller_id=CONTROLLER_ID,
            expected_current_job_id=transfer_id,
            expected_predecessor_job_id=OLD_TRANSFER_ID,
            expected_v1_job_id=V1_TRANSFER_ID,
            expected_v2_manifest_sha256=V2_MANIFEST_SHA256,
            expected_v1_manifest_sha256=V1_MANIFEST_SHA256,
            expected_bandwidth_limit_kib=BANDWIDTH_LIMIT_KIB,
            max_controller_age_sec=MAX_CONTROLLER_AGE_SEC,
            max_transfer_activity_age_sec=MAX_TRANSFER_ACTIVITY_AGE_SEC,
            output=transfer_output,
            expected_predecessor_terminal_source="worker_signal_trap",
            expected_remote_rsync_binary=REMOTE_RSYNC_BINARY,
            expected_effective_manifest_sha256=EFFECTIVE_MANIFEST_SHA256,
            expected_manifest_total_lines=MANIFEST_TOTAL_LINES,
            expected_manifest_comment_lines_excluded=(
                MANIFEST_COMMENT_LINES_EXCLUDED
            ),
            expected_manifest_blank_lines_excluded=(
                MANIFEST_BLANK_LINES_EXCLUDED
            ),
            expected_manifest_data_lines=MANIFEST_DATA_LINES,
        )
        downstream_output = temporary_dir / str(
            AUDITOR_SPECS["downstream_chain"]["output"]
        )
        downstream_result = loaded_auditors["downstream_chain"][0].audit(
            snapshot_path=snapshot_path,
            expected_controller_id=CONTROLLER_ID,
            expected_post_job_id=DEPENDENT_JOB_IDS[0],
            expected_query_job_id=DEPENDENT_JOB_IDS[1],
            expected_ast_pilot_job_id=DEPENDENT_JOB_IDS[2],
            expected_fingerprint_job_id=DEPENDENT_JOB_IDS[3],
            expected_ast_full_job_id=DEPENDENT_JOB_IDS[4],
            max_heartbeat_age_sec=MAX_DEPENDENT_HEARTBEAT_AGE_SEC,
            output=downstream_output,
        )
        results = {
            "named_liveness": (named_result, named_output),
            "transfer_resume": (transfer_result, transfer_output),
            "downstream_chain": (downstream_result, downstream_output),
        }
        for name, (result, path) in results.items():
            require_exact(
                result.get("status"),
                AUDITOR_SPECS[name]["success_status"],
                f"{name} audit status",
            )
            require_exact(
                result.get("snapshot_sha256"),
                sha256_file(snapshot_path),
                f"{name} snapshot SHA-256",
            )
            require_zero_hours(result, f"{name}_audit")
            if not path.is_file():
                raise ValueError(f"{name} audit did not write its output")

        receipt_path = temporary_dir / "bundle_receipt.json"
        bundle_result = {
            "bundle_version": BUNDLE_VERSION,
            "status": BUNDLE_STATUS,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "inputs": {
                "snapshot": {
                    "path": str(snapshot_path),
                    "sha256": sha256_file(snapshot_path),
                    "captured_at": snapshot.get("captured_at"),
                },
                "rollover_receipt": {
                    "path": str(rollover_receipt_path),
                    "sha256": sha256_file(rollover_receipt_path),
                },
                "dependent_contract": {
                    "path": str(contract_path.resolve()),
                    "sha256": DEPENDENT_CONTRACT_SHA256,
                },
            },
            "controller_id": CONTROLLER_ID,
            "current_transfer_job_id": transfer_id,
            "old_controller_id": OLD_CONTROLLER_ID,
            "reconciled_predecessor_job_id": OLD_TRANSFER_ID,
            "verified_complete_v1_job_id": V1_TRANSFER_ID,
            "manifest_normalization": {
                "source_manifest_sha256": V2_MANIFEST_SHA256,
                "effective_manifest_sha256": EFFECTIVE_MANIFEST_SHA256,
                "total_lines": MANIFEST_TOTAL_LINES,
                "comment_lines_excluded": MANIFEST_COMMENT_LINES_EXCLUDED,
                "blank_lines_excluded": MANIFEST_BLANK_LINES_EXCLUDED,
                "data_lines": MANIFEST_DATA_LINES,
            },
            "audits": {
                name: {
                    "auditor": str(loaded_auditors[name][1].resolve()),
                    "auditor_sha256": AUDITOR_SPECS[name]["sha256"],
                    "output": str(output_dir / path.name),
                    "output_sha256": sha256_file(path),
                    "status": result["status"],
                }
                for name, (result, path) in results.items()
            },
            "shared_snapshot_verified": True,
            "dependent_job_count": len(DEPENDENT_JOB_IDS),
            "downstream_compute_started": False,
            "transfer_completion_status": "in_progress_not_verified_complete",
            "checkpoint_promotion_authorized": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "counting_rule": (
                "This bundle verifies one live normalized transfer snapshot and its "
                "guarded downstream chain. It grants no transfer completion, corpus "
                "promotion, or accepted audio hours."
            ),
        }
        write_json_atomic(receipt_path, bundle_result)
        temporary_dir.rename(output_dir)
        return bundle_result
    except BaseException:
        shutil.rmtree(temporary_dir, ignore_errors=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--rollover-receipt", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.snapshot, args.rollover_receipt, args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
