from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_omac_transfer_resume.py"
SPEC = importlib.util.spec_from_file_location("audit_omac_transfer_resume", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class AuditOmacTransferResumeTests(unittest.TestCase):
    controller_id = "controller-resume"
    current_id = "k2_to_omac_v2_resume_r1"
    predecessor_id = "k2_to_omac_v2_resume_old"
    v1_id = "k2_to_omac_v1_complete"
    v2_sha = "2" * 64
    v1_sha = "1" * 64
    effective_sha = "3" * 64

    def record(self, job, *, live=False, role=None, ppid=1, age=30):
        return {
            "path": f"/Users/omac/nepali_tts_10000h/jobs/{job['job_id']}.json",
            "file_age_sec": age,
            "updated_age_sec": age,
            "pid_live": live,
            "process_role": role,
            "process": (
                {"pid": job["pid"], "ppid": ppid, "command": role, "rss_kib": 10}
                if live
                else None
            ),
            "log": {"exists": True, "age_sec": age},
            "job": job,
        }

    def snapshot(self):
        controller_job = {
            "controller_id": self.controller_id,
            "kind": "sequential_transfer_controller",
            "status": "waiting",
            "phase": "v2",
            "pid": 100,
            "active_transfer_pid": 101,
            "current_job": f"/jobs/{self.current_id}.json",
        }
        current = self.record(
            {
                "job_id": self.current_id,
                "kind": "rsync_transfer",
                "status": "running",
                "pid": 101,
                "attempts_completed": 0,
                "max_attempts": 64,
                "active_rsync_pid": 102,
                "active_rsync_phase": "transfer",
                "bandwidth_limit_kib": 5000,
                "transfer_manifest_sha256": self.v2_sha,
            },
            live=True,
            role="transfer_worker",
            ppid=100,
        )
        predecessor = self.record(
            {
                "job_id": self.predecessor_id,
                "kind": "rsync_transfer",
                "status": "interrupted",
                "pid": 90,
                "active_rsync_pid": None,
                "terminal_state_source": "controller_dead_pid_reconciliation",
                "reconciliation": {"reconciled_by_controller": self.controller_id},
            }
        )
        v1 = self.record(
            {
                "job_id": self.v1_id,
                "kind": "rsync_transfer",
                "status": "complete",
                "pid": 80,
                "exit_code": 0,
                "verification_differences": 0,
                "transfer_manifest_sha256": self.v1_sha,
            }
        )
        return {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-22T19:10:49+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": {
                "job": controller_job,
                "pid_live": True,
                "process_role": "transfer_controller",
                "updated_age_sec": 30,
            },
            "transfer_records": [v1, predecessor, current],
            "dependent_records": [{"job": {"job_id": "observer", "counted_hours": 0.0}}],
            "relevant_processes": [
                {
                    "pid": 102,
                    "ppid": 101,
                    "role": "rsync_descendant",
                    "state": "SN",
                    "elapsed": "15:49",
                    "command": (
                        "/usr/bin/rsync --partial --bwlimit=5000 --timeout=1800 "
                        "--files-from=/manifests/omac_k2_transfer_v2.txt"
                    ),
                }
            ],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def run_audit(
        self,
        mutate=None,
        *,
        predecessor_terminal_source="controller_dead_pid_reconciliation",
        remote_rsync_binary=None,
        normalization_expectations=None,
    ):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        snapshot = self.snapshot()
        if mutate:
            mutate(snapshot)
        snapshot_path = root / "snapshot.json"
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
        return MODULE.audit(
            snapshot_path,
            self.controller_id,
            self.current_id,
            self.predecessor_id,
            self.v1_id,
            self.v2_sha,
            self.v1_sha,
            5000,
            180,
            300,
            root / "audit.json",
            predecessor_terminal_source,
            remote_rsync_binary,
            *(normalization_expectations or (None, None, None, None, None)),
        )

    def test_live_serialized_resume_passes_without_counting_hours(self):
        result = self.run_audit()
        self.assertEqual(result["status"], "verified_omac_v2_resume_live")
        self.assertEqual(result["live_transfer_worker_count"], 1)
        self.assertEqual(result["stale_running_transfer_record_count"], 0)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertFalse(result["current_transfer_record_activity_stale"])
        self.assertEqual(
            result["current_transfer_activity_evidence"],
            "recent_job_or_log_and_live_recorded_rsync_process",
        )

    def test_quiet_live_rsync_outlasting_record_age_is_current(self):
        def mutate(snapshot):
            current = snapshot["transfer_records"][2]
            current["file_age_sec"] = 901
            current["updated_age_sec"] = 901
            current["log"]["age_sec"] = 901

        result = self.run_audit(mutate)
        self.assertTrue(result["current_transfer_record_activity_stale"])
        self.assertEqual(
            result["current_transfer_activity_evidence"],
            "live_recorded_rsync_process",
        )

    def test_signal_trapped_predecessor_and_remote_sender_are_pinned(self):
        remote_rsync = "/opt/homebrew/bin/rsync"

        def mutate(snapshot):
            snapshot["controller"]["job"]["transfer_remote_rsync_binary"] = remote_rsync
            current = snapshot["transfer_records"][2]["job"]
            current["remote_rsync_binary"] = remote_rsync
            current["remote_rsync_path"] = f"/usr/bin/nice -n 19 {remote_rsync}"
            predecessor = snapshot["transfer_records"][1]["job"]
            predecessor["terminal_state_source"] = "worker_signal_trap"
            predecessor["interrupted_signal"] = "TERM"
            predecessor.pop("reconciliation")
            snapshot["relevant_processes"][0]["command"] += (
                f" --rsync-path=/usr/bin/nice -n 19 {remote_rsync}"
            )

        result = self.run_audit(
            mutate,
            predecessor_terminal_source="worker_signal_trap",
            remote_rsync_binary=remote_rsync,
        )

        self.assertEqual(result["predecessor_terminal_source"], "worker_signal_trap")
        self.assertEqual(result["remote_rsync_binary"], remote_rsync)
        self.assertEqual(result["terminal_predecessor_job_id"], self.predecessor_id)

    def test_normalized_manifest_contract_and_active_command_are_pinned(self):
        effective_manifest = "/jobs/current.files-from"

        def mutate(snapshot):
            current = snapshot["transfer_records"][2]["job"]
            current.update(
                {
                    "effective_transfer_manifest": effective_manifest,
                    "effective_transfer_manifest_sha256": self.effective_sha,
                    "transfer_manifest_total_lines": 86,
                    "transfer_manifest_comment_lines_excluded": 5,
                    "transfer_manifest_blank_lines_excluded": 0,
                    "transfer_manifest_data_lines": 81,
                }
            )
            snapshot["relevant_processes"][0]["command"] = (
                "/rsync --partial --bwlimit=5000 --timeout=1800 "
                f"--files-from={effective_manifest}"
            )

        result = self.run_audit(
            mutate,
            normalization_expectations=(self.effective_sha, 86, 5, 0, 81),
        )

        normalization = result["manifest_normalization"]
        self.assertEqual(
            normalization["effective_manifest_sha256"], self.effective_sha
        )
        self.assertEqual(normalization["comment_lines_excluded"], 5)
        self.assertEqual(normalization["data_lines"], 81)
        self.assertTrue(normalization["active_rsync_uses_effective_manifest"])
        self.assertTrue(normalization["missing_data_paths_remain_fatal"])

    def test_normalized_manifest_hash_mismatch_is_rejected(self):
        def mutate(snapshot):
            current = snapshot["transfer_records"][2]["job"]
            current.update(
                {
                    "effective_transfer_manifest": "/jobs/current.files-from",
                    "effective_transfer_manifest_sha256": "wrong",
                    "transfer_manifest_total_lines": 86,
                    "transfer_manifest_comment_lines_excluded": 5,
                    "transfer_manifest_blank_lines_excluded": 0,
                    "transfer_manifest_data_lines": 81,
                }
            )

        with self.assertRaisesRegex(ValueError, "current_effective_manifest_mismatch"):
            self.run_audit(
                mutate,
                normalization_expectations=(self.effective_sha, 86, 5, 0, 81),
            )

    def test_partial_normalized_manifest_expectations_are_rejected(self):
        with self.assertRaisesRegex(
            ValueError, "normalized manifest expectations must be supplied together"
        ):
            self.run_audit(
                normalization_expectations=(self.effective_sha, None, None, None, None)
            )

    def test_stale_record_without_live_rsync_is_rejected(self):
        def mutate(snapshot):
            current = snapshot["transfer_records"][2]
            current["file_age_sec"] = 901
            current["updated_age_sec"] = 901
            current["log"]["age_sec"] = 901
            snapshot["relevant_processes"] = []

        with self.assertRaisesRegex(
            ValueError, "current_transfer_activity_stale_without_live_rsync"
        ):
            self.run_audit(mutate)

    def test_dead_current_worker_is_rejected(self):
        def mutate(snapshot):
            current = snapshot["transfer_records"][2]
            current.update(pid_live=False, process_role=None, process=None)

        with self.assertRaisesRegex(ValueError, "current_transfer_process_not_live"):
            self.run_audit(mutate)

    def test_unreconciled_predecessor_is_rejected(self):
        def mutate(snapshot):
            snapshot["transfer_records"][1]["job"]["status"] = "running"

        with self.assertRaisesRegex(ValueError, "predecessor_not_reconciled_dead"):
            self.run_audit(mutate)

    def test_missing_active_rsync_is_rejected(self):
        def mutate(snapshot):
            snapshot["relevant_processes"] = []

        with self.assertRaisesRegex(ValueError, "active_rsync_process_missing_or_duplicated"):
            self.run_audit(mutate)

    def test_zombie_active_rsync_is_rejected(self):
        def mutate(snapshot):
            snapshot["relevant_processes"][0]["state"] = "Z"

        with self.assertRaisesRegex(ValueError, "active_rsync_state_invalid"):
            self.run_audit(mutate)

    def test_bandwidth_limit_mismatch_is_rejected(self):
        def mutate(snapshot):
            snapshot["transfer_records"][2]["job"]["bandwidth_limit_kib"] = 9000

        with self.assertRaisesRegex(ValueError, "current_transfer_bandwidth_limit_mismatch"):
            self.run_audit(mutate)

    def test_stale_controller_heartbeat_is_rejected(self):
        def mutate(snapshot):
            snapshot["controller"]["updated_age_sec"] = 181

        with self.assertRaisesRegex(ValueError, "controller_heartbeat_stale"):
            self.run_audit(mutate)


if __name__ == "__main__":
    unittest.main()
