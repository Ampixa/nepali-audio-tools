from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
SCRIPT = SCRIPTS / "classify_remote_job_liveness_transition.py"
SPEC = importlib.util.spec_from_file_location("liveness_transition_classifier", SCRIPT)
assert SPEC and SPEC.loader
classifier = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = classifier
SPEC.loader.exec_module(classifier)


class RemoteJobLivenessTransitionClassifierTests(unittest.TestCase):
    jobs = "/Users/omac/nepali_tts_10000h/jobs"

    @staticmethod
    def record(path, job, role, *, live=True):
        return {
            "path": path,
            "file_age_sec": 30,
            "updated_age_sec": 30,
            "pid_live": live,
            "process_role": role if live else None,
            "process": (
                {
                    "pid": job["pid"],
                    "ppid": job.get("expected_ppid", 1),
                    "state": "SN",
                    "command": role,
                }
                if live
                else None
            ),
            "log": {"exists": True, "age_sec": 30, "bytes": 1},
            "job": {key: value for key, value in job.items() if key != "expected_ppid"},
        }

    def transfer(self, job_id, pid, *, status="running", attempts=4, phase="v2"):
        return {
            "job_id": job_id,
            "kind": "rsync_transfer",
            "status": status,
            "pid": pid,
            "expected_ppid": 100,
            "attempts_completed": attempts,
            "max_attempts": 64,
            "source_host": "k2@192.168.10.30",
            "source_root": "/Volumes/T9/asr_work",
            "destination": "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
            "transfer_manifest_sha256": ("a" if phase == "v1" else "b") * 64,
        }

    def controller(self, current_path, *, phase="v2", status="launching", live=True):
        return self.record(
            f"{self.jobs}/controller.json",
            {
                "controller_id": "controller",
                "kind": "sequential_transfer_controller",
                "status": status,
                "phase": phase,
                "current_job": current_path,
                "pid": 100,
            },
            "transfer_controller",
            live=live,
        )

    def dependents(self):
        return [
            {
                "path": f"{self.jobs}/{job_id}.json",
                "pid_live": True,
                "process_role": "dependent",
                "job": {
                    "job_id": job_id,
                    "status": "waiting",
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                },
            }
            for job_id in sorted(classifier.EXPECTED_DEPENDENT_IDS)
        ]

    @staticmethod
    def rsync(pid, worker_pid, *, elapsed="00:10", command="rsync command"):
        return {
            "pid": pid,
            "ppid": worker_pid,
            "state": "SN",
            "role": "rsync_descendant",
            "elapsed": elapsed,
            "command": command,
        }

    def snapshots(self):
        path = f"{self.jobs}/v2-a.json"
        job = self.transfer("v2-a", 101)
        before = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-22T01:00:00+00:00",
            "host": "omacs-test.local",
            "controller": self.controller(path),
            "transfer_records": [self.record(path, job, "transfer_worker")],
            "dependent_records": self.dependents(),
            "relevant_processes": [self.rsync(301, 101)],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        after = json.loads(json.dumps(before))
        after["captured_at"] = "2026-07-22T02:00:00+00:00"
        after["relevant_processes"][0]["elapsed"] = "01:10"
        return before, after

    def run_fixture(self, mutate=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        before, after = self.snapshots()
        if mutate:
            mutate(before, after)
        before_path = root / "before.json"
        after_path = root / "after.json"
        output = root / "classification.json"
        before_path.write_text(json.dumps(before), encoding="utf-8")
        after_path.write_text(json.dumps(after), encoding="utf-8")
        result = classifier.classify(before_path, after_path, "controller", output)
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), result)
        self.assertFalse(any(root.glob(".classification.json.*.tmp")))
        return result

    def test_source_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_same_attempt_continuity_routes_to_continuity_auditor(self):
        result = self.run_fixture()
        self.assertEqual(result["transition_kind"], "same_worker_same_attempt_continuity")
        self.assertEqual(result["recommended_auditor"], "audit_remote_job_liveness_continuity.py")
        self.assertFalse(result["checkpoint_promotion_authorized"])

    def test_attempt_advance_routes_to_progress_auditor(self):
        result = self.run_fixture(
            lambda before, after: after["transfer_records"][0]["job"].update(
                attempts_completed=5
            )
        )
        self.assertEqual(result["transition_kind"], "same_worker_attempt_progress")
        self.assertEqual(result["recommended_auditor"], "audit_remote_job_liveness_progress.py")

    def test_no_direct_rsync_routes_to_point_liveness(self):
        result = self.run_fixture(
            lambda before, after: (
                before.update(relevant_processes=[]),
                after.update(relevant_processes=[]),
            )
        )
        self.assertEqual(result["transition_kind"], "same_worker_point_liveness")
        self.assertEqual(result["recommended_auditor"], "audit_remote_job_liveness.py")

    def test_same_phase_exhausted_failure_routes_to_rollover(self):
        def mutate(before, after):
            old_path = before["controller"]["job"]["current_job"]
            old = after["transfer_records"][0]
            old["job"].update(status="failed", attempts_completed=64, exit_code=255)
            old.update(pid_live=False, process_role=None, process=None)
            new_path = f"{self.jobs}/v2-b.json"
            new_job = self.transfer("v2-b", 102, attempts=2)
            after["transfer_records"].append(self.record(new_path, new_job, "transfer_worker"))
            after["controller"]["job"]["current_job"] = new_path
            after["relevant_processes"] = [self.rsync(302, 102)]
            self.assertNotEqual(old_path, new_path)

        result = self.run_fixture(mutate)
        self.assertEqual(result["transition_kind"], "same_phase_retry_rollover")
        self.assertEqual(result["recommended_auditor"], "audit_remote_job_liveness_rollover.py")

    def test_completed_predecessor_and_new_phase_route_to_phase_auditor(self):
        def mutate(before, after):
            old = after["transfer_records"][0]
            old["job"].update(
                status="complete",
                attempts_completed=13,
                exit_code=0,
                verification_differences=0,
            )
            old.update(pid_live=False, process_role=None, process=None)
            new_path = f"{self.jobs}/v2-b.json"
            new_job = self.transfer("v2-b", 102, attempts=2, phase="v2")
            after["transfer_records"].append(self.record(new_path, new_job, "transfer_worker"))
            after["controller"]["job"].update(current_job=new_path, phase="v2")
            before["controller"]["job"]["phase"] = "v1"
            before["transfer_records"][0]["job"]["transfer_manifest_sha256"] = "a" * 64
            after["transfer_records"][0]["job"]["transfer_manifest_sha256"] = "a" * 64
            after["relevant_processes"] = [self.rsync(302, 102)]

        result = self.run_fixture(mutate)
        self.assertEqual(result["transition_kind"], "phase_transition")
        self.assertEqual(
            result["recommended_auditor"], "audit_remote_job_liveness_phase_transition.py"
        )

    def test_terminal_zero_difference_shape_routes_to_completion_auditor(self):
        def mutate(before, after):
            finished = after["transfer_records"][0]
            finished["job"].update(
                status="complete",
                attempts_completed=6,
                exit_code=0,
                verification_differences=0,
            )
            finished.update(pid_live=False, process_role=None, process=None)
            after["controller"] = self.controller(
                "", phase="complete", status="complete", live=False
            )
            after["relevant_processes"] = []

        result = self.run_fixture(mutate)
        self.assertEqual(result["transition_kind"], "terminal_transfer_completion")
        self.assertEqual(result["recommended_auditor"], "audit_remote_job_liveness_completion.py")

    def test_nonzero_snapshot_hours_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "must remain zero"):
            self.run_fixture(lambda before, after: after.update(counted_hours=1.0))

    def test_nonzero_dependent_hours_are_rejected_when_present(self):
        with self.assertRaisesRegex(ValueError, "must remain zero"):
            self.run_fixture(
                lambda before, after: after["dependent_records"][0]["job"].update(
                    counted_hours=1.0
                )
            )

    def test_historical_dependent_without_hour_fields_is_supported(self):
        def mutate(before, after):
            for snapshot in (before, after):
                job = snapshot["dependent_records"][0]["job"]
                for field in classifier.ZERO_HOUR_FIELDS:
                    job.pop(field)

        result = self.run_fixture(mutate)
        self.assertEqual(result["transition_kind"], "same_worker_same_attempt_continuity")

    def test_explicit_five_job_dependent_set_is_preserved(self):
        def mutate(before, after):
            extra = json.loads(json.dumps(before["dependent_records"][0]))
            extra["path"] = f"{self.jobs}/full-quality.json"
            extra["job"]["job_id"] = "full-quality"
            before["dependent_records"].append(extra)
            after["dependent_records"].append(json.loads(json.dumps(extra)))

        result = self.run_fixture(mutate)
        self.assertEqual(len(result["dependent_job_ids"]), 5)
        self.assertIn("full-quality", result["dependent_job_ids"])

    def test_dependent_set_drift_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after dependent job set mismatch"):
            self.run_fixture(lambda before, after: after["dependent_records"].pop())

    def test_parallel_live_worker_is_rejected(self):
        def mutate(before, after):
            path = f"{self.jobs}/parallel.json"
            after["transfer_records"].append(
                self.record(path, self.transfer("parallel", 999), "transfer_worker")
            )

        with self.assertRaisesRegex(ValueError, "ambiguous live transfer workers"):
            self.run_fixture(mutate)

    def test_attempt_regression_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "attempt count regressed"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(
                    attempts_completed=3
                )
            )

    def test_unexhausted_same_phase_failure_is_rejected(self):
        def mutate(before, after):
            old = after["transfer_records"][0]
            old["job"].update(status="failed", attempts_completed=63, exit_code=255)
            old.update(pid_live=False, process_role=None, process=None)
            new_path = f"{self.jobs}/v2-b.json"
            after["transfer_records"].append(
                self.record(new_path, self.transfer("v2-b", 102), "transfer_worker")
            )
            after["controller"]["job"]["current_job"] = new_path
            after["relevant_processes"] = [self.rsync(302, 102)]

        with self.assertRaisesRegex(ValueError, "not an exhausted failure"):
            self.run_fixture(mutate)

    def test_predecessor_scope_change_is_rejected(self):
        def mutate(before, after):
            old = after["transfer_records"][0]
            old["job"].update(
                status="complete",
                attempts_completed=13,
                exit_code=0,
                verification_differences=0,
                source_root="/different",
            )
            old.update(pid_live=False, process_role=None, process=None)
            new_path = f"{self.jobs}/v2-b.json"
            after["transfer_records"].append(
                self.record(
                    new_path,
                    self.transfer("v2-b", 102, attempts=2, phase="v2"),
                    "transfer_worker",
                )
            )
            after["controller"]["job"].update(current_job=new_path, phase="v2")
            before["controller"]["job"]["phase"] = "v1"
            after["relevant_processes"] = [self.rsync(302, 102)]

        with self.assertRaisesRegex(ValueError, "identity changed: source_root"):
            self.run_fixture(mutate)

    def test_nonchronological_snapshots_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "not chronological"):
            self.run_fixture(
                lambda before, after: after.update(
                    captured_at=before["captured_at"]
                )
            )

    def test_duplicate_transfer_path_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "path is missing or duplicated"):
            self.run_fixture(
                lambda before, after: after["transfer_records"].append(
                    dict(after["transfer_records"][0])
                )
            )


if __name__ == "__main__":
    unittest.main()
