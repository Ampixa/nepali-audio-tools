from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO_ROOT
    / "audio_cleaning"
    / "scripts"
    / "audit_omac_manifest_normalized_snapshot_bundle.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "audit_omac_manifest_normalized_snapshot_bundle", SCRIPT
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bundle = load_module()


class OMACManifestNormalizedSnapshotBundleTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> tuple[Path, Path, str]:
        transfer_id = "k2_to_omac_v2_resume_r1_20260724T040000Z"
        transfer_path = str(bundle.REMOTE_JOB_ROOT / f"{transfer_id}.json")
        snapshot = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-24T04:01:00+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": {
                "job": {
                    "controller_id": bundle.CONTROLLER_ID,
                    "current_job": transfer_path,
                    "pid": 100,
                }
            },
            "transfer_records": [
                {
                    "path": transfer_path,
                    "job": {
                        "job_id": transfer_id,
                        "pid": 101,
                        "active_rsync_pid": 102,
                        "rsync_binary": bundle.BUNDLED_LOCAL_RSYNC_BINARY,
                        "remote_rsync_binary": bundle.REMOTE_RSYNC_BINARY,
                    },
                }
            ],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        snapshot_path = root / "snapshot.json"
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")

        receipt = {
            "receipt_version": "omac_manifest_normalized_serialized_rollover_v1",
            "status": (
                "launched_normalized_manifest_same_version_receiver_with_"
                "guarded_downstream_chain"
            ),
            "old_controller_id": bundle.OLD_CONTROLLER_ID,
            "old_transfer_id": bundle.OLD_TRANSFER_ID,
            "natural_boundary_attempt": 1,
            "remote_rsync_binary": bundle.REMOTE_RSYNC_BINARY,
            "selected_local_rsync_binary": bundle.BUNDLED_LOCAL_RSYNC_BINARY,
            "manifest_normalization": {
                "source_manifest_sha256": bundle.V2_MANIFEST_SHA256,
                "effective_manifest": str(
                    bundle.REMOTE_JOB_ROOT / f"{transfer_id}.files-from"
                ),
                "effective_manifest_sha256": bundle.EFFECTIVE_MANIFEST_SHA256,
                "comment_lines_excluded": bundle.MANIFEST_COMMENT_LINES_EXCLUDED,
                "data_lines": bundle.MANIFEST_DATA_LINES,
            },
            "receiver_probe": {
                "status": "passed_same_version_receiver_probe",
                "verified_equal": True,
            },
            "controller_id": bundle.CONTROLLER_ID,
            "controller_path": str(
                bundle.REMOTE_JOB_ROOT / f"{bundle.CONTROLLER_ID}.json"
            ),
            "controller_pid": 100,
            "transfer_path": transfer_path,
            "transfer_pid": 101,
            "rsync_pid": 102,
            "dependent_job_ids": list(bundle.DEPENDENT_JOB_IDS),
            "downstream_compute_started": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        receipt_path = root / "rollover.json"
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        return snapshot_path, receipt_path, transfer_id

    def fake_loader(self, calls: dict[str, dict]):
        def load(name: str):
            def run(**kwargs):
                calls[name] = kwargs
                result = {
                    "status": bundle.AUDITOR_SPECS[name]["success_status"],
                    "snapshot_sha256": bundle.sha256_file(kwargs["snapshot_path"]),
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                }
                kwargs["output"].write_text(json.dumps(result), encoding="utf-8")
                return result

            return SimpleNamespace(audit=run), SCRIPT

        return load

    def test_bundle_binds_all_audits_to_one_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot, rollover, transfer_id = self.write_inputs(root)
            output = root / "bundle"
            calls: dict[str, dict] = {}
            with mock.patch.object(
                bundle, "load_pinned_auditor", side_effect=self.fake_loader(calls)
            ):
                result = bundle.audit(snapshot, rollover, output)

            self.assertEqual(result["status"], bundle.BUNDLE_STATUS)
            self.assertEqual(result["current_transfer_job_id"], transfer_id)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertEqual(set(calls), set(bundle.AUDITOR_SPECS))
            self.assertEqual(
                {kwargs["snapshot_path"] for kwargs in calls.values()},
                {snapshot.resolve()},
            )
            self.assertEqual(
                calls["transfer_resume"]["expected_current_job_id"], transfer_id
            )
            self.assertEqual(
                calls["transfer_resume"]["expected_predecessor_terminal_source"],
                "worker_signal_trap",
            )
            self.assertEqual(
                calls["downstream_chain"]["expected_ast_full_job_id"],
                bundle.DEPENDENT_JOB_IDS[-1],
            )
            self.assertEqual(
                json.loads((output / "bundle_receipt.json").read_text()), result
            )

    def test_receipt_dependent_drift_is_rejected_before_audits(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot, rollover, _ = self.write_inputs(root)
            value = json.loads(rollover.read_text())
            value["dependent_job_ids"][-1] = "wrong_job"
            rollover.write_text(json.dumps(value))
            with mock.patch.object(bundle, "load_pinned_auditor") as loader:
                with self.assertRaisesRegex(ValueError, "dependent job IDs"):
                    bundle.audit(snapshot, rollover, root / "bundle")
            loader.assert_not_called()

    def test_snapshot_and_receipt_transfer_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot, rollover, _ = self.write_inputs(root)
            value = json.loads(snapshot.read_text())
            value["controller"]["job"]["current_job"] = str(
                bundle.REMOTE_JOB_ROOT
                / "k2_to_omac_v2_resume_r2_20260724T040100Z.json"
            )
            snapshot.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "snapshot current transfer path"):
                bundle.audit(snapshot, rollover, root / "bundle")

    def test_receipt_pid_or_receiver_binary_replay_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot, rollover, _ = self.write_inputs(root)
            value = json.loads(rollover.read_text())
            value["rsync_pid"] = 999
            rollover.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "snapshot active rsync PID"):
                bundle.audit(snapshot, rollover, root / "pid_bundle")

            _, rollover, _ = self.write_inputs(root)
            value = json.loads(rollover.read_text())
            value["selected_local_rsync_binary"] = "/usr/bin/rsync"
            rollover.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "same-version local rsync binary"):
                bundle.audit(snapshot, rollover, root / "binary_bundle")

    def test_pinned_auditors_and_contract_resolve(self) -> None:
        self.assertEqual(
            bundle.sha256_file(bundle.dependent_contract_path()),
            bundle.DEPENDENT_CONTRACT_SHA256,
        )
        for name, expected in bundle.AUDITOR_SPECS.items():
            _, path = bundle.load_pinned_auditor(name)
            self.assertEqual(bundle.sha256_file(path), expected["sha256"])


if __name__ == "__main__":
    unittest.main()
