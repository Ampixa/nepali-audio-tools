from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "audit_omac_repeated_timeouts.py"
SPEC = importlib.util.spec_from_file_location("audit_omac_repeated_timeouts", SCRIPT)
assert SPEC and SPEC.loader
timeout_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(timeout_audit)


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class OmacRepeatedTimeoutAuditTests(unittest.TestCase):
    def fixture(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        log = root / "transfer.log"
        log.write_text(
            """
[2026-07-16T21:16:57Z] attempt 1 of 64
rsync(101): error: poll: timeout

[2026-07-16T21:47:45Z] attempt 2 of 64
rsync(102): error: poll: timeout

[2026-07-16T22:19:05Z] attempt 3 of 64
rsync(103): error: poll: timeout

[2026-07-16T22:51:22Z] attempt 4 of 64
""",
            encoding="utf-8",
        )
        snapshot = root / "snapshot.json"
        snapshot_value = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-16T22:52:27+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": {
                "job": {"controller_id": "controller", "pid": 10}
            },
            "transfer_records": [
                {
                    "path": "/jobs/current.json",
                    "pid_live": True,
                    "process_role": "transfer_worker",
                    "job": {
                        "job_id": "current",
                        "status": "running",
                        "pid": 20,
                        "started_at": "2026-07-16T21:16:57Z",
                        "attempts_completed": 3,
                        "max_attempts": 64,
                        "last_exit_code": 12,
                        "rsync_timeout_sec": 1800,
                        "initial_retry_delay_sec": 30,
                        "max_retry_delay_sec": 120,
                    },
                }
            ],
            "relevant_processes": [
                {
                    "pid": 104,
                    "ppid": 20,
                    "state": "SN",
                    "role": "rsync_descendant",
                    "command": "/usr/bin/rsync",
                }
            ],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        snapshot.write_text(json.dumps(snapshot_value), encoding="utf-8")
        progress = root / "progress.json"
        progress_value = {
            "audit_version": "remote_job_liveness_progress_audit_v1",
            "status": "verified_retry_progress_with_active_rsync",
            "after_snapshot_sha256": file_hash(snapshot),
            "controller_id": "controller",
            "controller_pid": 10,
            "current_transfer_job_id": "current",
            "current_transfer_pid": 20,
            "attempts_completed_before": 2,
            "attempts_completed_after": 3,
            "attempt_advance": 1,
            "max_attempts": 64,
            "attempts_remaining_after": 61,
            "active_direct_rsync_child_count": 1,
            "active_direct_rsync_child_pids": [104],
            "transfer_completion_verified": False,
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_observation_without_parallel_launch",
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        progress.write_text(json.dumps(progress_value), encoding="utf-8")
        transport = root / "transport.json"
        transport_value = {
            "audit_version": "omac_transport_stall_audit_v1",
            "status": "verified_established_idle_wait_upstream_of_omac_payload_write",
            "active_attempt_number": 3,
            "attempts_completed": 2,
            "max_attempts": 64,
            "worker_pid": 20,
            "rsync_pid": 103,
            "before_probe": {"captured_at": "2026-07-16T22:35:31Z"},
            "after_probe": {"captured_at": "2026-07-16T22:36:54Z"},
            "socket_receive_queue_bytes": 0,
            "socket_send_queue_bytes": 0,
            "open_destination_payload_regular_file_count": 0,
            "localized_wait": "upstream_of_omac_payload_write_observation",
            "root_cause_status": "not_identified",
            "root_cause_not_distinguished_between": ["storage", "network"],
            "transfer_completion_verified": False,
            "remote_state_changed_by_audit": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        transport.write_text(json.dumps(transport_value), encoding="utf-8")
        availability = root / "availability.json"
        availability_value = {
            "audit_version": "remote_host_availability_audit_v2",
            "status": "verified_long_running_host_availability",
            "captured_at": "2026-07-16T22:53:03+00:00",
            "lookback_hours": 4.0,
            "guard_captured_at": "2026-07-16T17:45:08+00:00",
            "guard_controller_id": "controller",
            "guard_controller_pid": 10,
            "guard_spans_lookback": True,
            "sleep_log_lookback_coverage_verified": True,
            "recent_ac_sleep_event_count": 0,
            "recent_ac_sleep_duration_sec": 0,
            "week_scale_job_ready": True,
            "operator_intervention_required_now": False,
            "remote_state_changed_by_audit": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        availability.write_text(json.dumps(availability_value), encoding="utf-8")
        return root, log, snapshot, progress, transport, availability

    def run_fixture(self, mutate=None):
        root, log, snapshot, progress, transport, availability = self.fixture()
        if mutate:
            mutate(log, snapshot, progress, transport, availability)
        return timeout_audit.audit(
            log,
            snapshot,
            progress,
            transport,
            availability,
            root / "audit.json",
        )

    def update_json(self, path: Path, **values):
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload.update(values)
        path.write_text(json.dumps(payload), encoding="utf-8")

    def test_three_guarded_timeouts_pass_fail_closed(self):
        result = self.run_fixture()
        self.assertEqual(
            result["status"],
            "verified_three_consecutive_guarded_rsync_poll_timeouts",
        )
        self.assertEqual(result["estimated_active_runtime_sequence_sec"], [1818.0, 1820.0, 1817.0])
        self.assertEqual(result["retry_delay_sequence_sec"], [30, 60, 120])
        self.assertEqual(result["root_cause_status"], "not_identified")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_missing_timeout_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "transfer_log_missing_timeout"):
            self.run_fixture(
                lambda log, *_: log.write_text(
                    log.read_text(encoding="utf-8").replace(
                        "rsync(102): error: poll: timeout\n", ""
                    ),
                    encoding="utf-8",
                )
            )

    def test_nonconsecutive_attempts_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "attempt_numbers_not_consecutive"):
            self.run_fixture(
                lambda log, *_: log.write_text(
                    log.read_text(encoding="utf-8").replace("attempt 2 of", "attempt 5 of"),
                    encoding="utf-8",
                )
            )

    def test_runtime_outside_timeout_bound_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "attempt_2_runtime_outside_timeout_bound"):
            self.run_fixture(
                lambda log, *_: log.write_text(
                    log.read_text(encoding="utf-8").replace("22:19:05Z", "22:20:05Z"),
                    encoding="utf-8",
                )
            )

    def test_progress_snapshot_hash_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "progress_snapshot_hash_mismatch"):
            self.run_fixture(
                lambda _log, _snapshot, progress, *_: self.update_json(
                    progress, after_snapshot_sha256="0" * 64
                )
            )

    def test_active_rsync_pid_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "active_direct_rsync_identity_mismatch"):
            self.run_fixture(
                lambda _log, _snapshot, progress, *_: self.update_json(
                    progress, active_direct_rsync_child_pids=[999]
                )
            )

    def test_transport_timeout_pid_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "transport_timeout_identity_mismatch"):
            self.run_fixture(
                lambda _log, _snapshot, _progress, transport, *_: self.update_json(
                    transport, rsync_pid=999
                )
            )

    def test_sleep_event_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "availability_fail_closed_contract_mismatch"):
            self.run_fixture(
                lambda _log, _snapshot, _progress, _transport, availability: self.update_json(
                    availability, recent_ac_sleep_event_count=1
                )
            )

    def test_claimed_transport_root_cause_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "transport_fail_closed_contract_mismatch"):
            self.run_fixture(
                lambda _log, _snapshot, _progress, transport, *_: self.update_json(
                    transport, root_cause_status="identified"
                )
            )

    def test_nonzero_hours_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "progress_final_accepted_hours_not_zero"):
            self.run_fixture(
                lambda _log, _snapshot, progress, *_: self.update_json(
                    progress, final_accepted_hours=1.0
                )
            )


if __name__ == "__main__":
    unittest.main()
