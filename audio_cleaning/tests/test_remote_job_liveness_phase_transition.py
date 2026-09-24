from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "audit_remote_job_liveness_phase_transition.py"
SPEC = importlib.util.spec_from_file_location("audit_remote_job_liveness_phase_transition", SCRIPT)
assert SPEC and SPEC.loader
phase_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(phase_audit)


class RemoteJobLivenessPhaseTransitionTests(unittest.TestCase):
    jobs = "/Users/omac/nepali_tts_10000h/jobs"
    v1_sha = "a" * 64
    v2_sha = "b" * 64

    def record(self, path, job, role, *, live=True, updated_age=60):
        return {
            "path": path,
            "file_age_sec": 60,
            "updated_age_sec": updated_age,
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
            "log": {"exists": True, "age_sec": 60, "bytes": 10},
            "job": {key: value for key, value in job.items() if key != "expected_ppid"},
        }

    def transfer_job(self, job_id, pid, status, attempts, manifest, manifest_sha):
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
            "transfer_manifest": f"/Users/omac/nepali_tts_10000h/manifests/{manifest}",
            "transfer_manifest_sha256": manifest_sha,
            "started_at": "2026-07-16T06:00:00+00:00",
        }

    def controller(self, phase, current_path):
        return self.record(
            f"{self.jobs}/controller.json",
            {
                "controller_id": "controller",
                "kind": "sequential_transfer_controller",
                "status": "launching",
                "phase": phase,
                "current_job": current_path,
                "pid": 100,
            },
            "transfer_controller",
            updated_age=90000,
        )

    def stale_records(self):
        return [
            self.record(
                f"{self.jobs}/stale-{index}.json",
                {"job_id": f"stale-{index}", "status": "running", "pid": index},
                "transfer_worker",
                live=False,
            )
            for index in range(3)
        ]

    def dependents(self):
        definitions = [
            ("omac_post_transfer_audits_20260715", "transfer", "post_transfer_audit", None, 201),
            (
                "omac_queryable_reproduction_audit_20260715",
                "upstream",
                "queryable_reproduction_audit",
                f"{self.jobs}/omac_post_transfer_audits_20260715.json",
                202,
            ),
            (
                "omac_indicvoices_ast_pilot_20260715",
                "upstream",
                "indicvoices_ast_pilot",
                f"{self.jobs}/omac_queryable_reproduction_audit_20260715.json",
                203,
            ),
            (
                "omac_indicvoices_fingerprint_audit_20260715",
                "upstream",
                "indicvoices_fingerprint_audit",
                f"{self.jobs}/omac_indicvoices_ast_pilot_20260715.json",
                204,
            ),
        ]
        return [
            self.record(
                f"{self.jobs}/{job_id}.json",
                {
                    "job_id": job_id,
                    "status": "waiting",
                    "phase": phase,
                    "pid": pid,
                    "upstream_job": upstream,
                    "counted_hours": 0.0,
                },
                role,
                updated_age=120,
            )
            for job_id, phase, role, upstream, pid in definitions
        ]

    def snapshots(self):
        previous_path = f"{self.jobs}/v1.json"
        replacement_path = f"{self.jobs}/v2.json"
        before_previous = self.record(
            previous_path,
            self.transfer_job("v1", 101, "running", 4, "v1.txt", self.v1_sha),
            "transfer_worker",
        )
        complete_job = self.transfer_job("v1", 101, "complete", 5, "v1.txt", self.v1_sha)
        complete_job.update(
            exit_code=0,
            verification_differences=0,
            finished_at="2026-07-16T10:30:00+00:00",
        )
        after_previous = self.record(previous_path, complete_job, "transfer_worker", live=False)
        replacement_job = self.transfer_job("v2", 102, "running", 2, "v2.txt", self.v2_sha)
        replacement_job["started_at"] = "2026-07-16T10:31:00+00:00"
        after_replacement = self.record(replacement_path, replacement_job, "transfer_worker")
        before = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-16T10:00:00+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": self.controller("v1", previous_path),
            "transfer_records": [before_previous, *self.stale_records()],
            "dependent_records": self.dependents(),
            "relevant_processes": [],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        after = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-16T11:00:00+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": self.controller("v2", replacement_path),
            "transfer_records": [after_previous, after_replacement, *self.stale_records()],
            "dependent_records": self.dependents(),
            "relevant_processes": [
                {
                    "pid": 301,
                    "ppid": 102,
                    "state": "SN",
                    "role": "rsync_descendant",
                    "command": "/usr/bin/rsync",
                }
            ],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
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
        before_path.write_text(json.dumps(before), encoding="utf-8")
        after_path.write_text(json.dumps(after), encoding="utf-8")
        return phase_audit.audit(
            before_path,
            after_path,
            "controller",
            "v1",
            "v2",
            self.v1_sha,
            self.v2_sha,
            3,
            14400,
            14400,
            900,
            root / "audit.json",
        )

    def test_verified_v1_to_v2_transition_passes_zero_hour(self):
        result = self.run_fixture()
        self.assertEqual(result["status"], "verified_serialized_transfer_phase_transition")
        self.assertEqual(result["before_phase"], "v1")
        self.assertEqual(result["after_phase"], "v2")
        self.assertEqual(result["previous_transfer_verification_differences"], 0)
        self.assertFalse(result["full_transfer_completion_verified"])
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_controller_must_advance_to_expected_phase(self):
        with self.assertRaisesRegex(ValueError, "after_controller_phase_mismatch"):
            self.run_fixture(
                lambda before, after: after["controller"]["job"].update(phase="v1")
            )

    def test_previous_tranche_must_be_complete(self):
        with self.assertRaisesRegex(ValueError, "after_previous_transfer_not_verified_complete"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(status="failed")
            )

    def test_previous_tranche_exit_code_must_be_zero(self):
        with self.assertRaisesRegex(ValueError, "previous_transfer_exit_code_not_zero"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(exit_code=12)
            )

    def test_previous_tranche_verification_must_have_zero_differences(self):
        with self.assertRaisesRegex(ValueError, "previous_transfer_verification_not_zero_difference"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(
                    verification_differences=1
                )
            )

    def test_before_manifest_hash_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "before_transfer_manifest_sha256_mismatch"):
            self.run_fixture(
                lambda before, after: before["transfer_records"][0]["job"].update(
                    transfer_manifest_sha256="c" * 64
                )
            )

    def test_replacement_manifest_hash_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "replacement_transfer_manifest_sha256_mismatch"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][1]["job"].update(
                    transfer_manifest_sha256="c" * 64
                )
            )

    def test_source_scope_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "phase_transition_scope_changed:source_root"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][1]["job"].update(
                    source_root="/different"
                )
            )

    def test_same_current_job_is_not_a_phase_transition(self):
        def mutate(before, after):
            after["controller"]["job"]["current_job"] = before["controller"]["job"]["current_job"]

        with self.assertRaisesRegex(ValueError, "current_transfer_did_not_change"):
            self.run_fixture(mutate)

    def test_dead_replacement_worker_is_rejected(self):
        def mutate(before, after):
            after["transfer_records"][1].update(pid_live=False, process_role=None, process=None)

        with self.assertRaisesRegex(ValueError, "replacement_transfer_process_not_live"):
            self.run_fixture(mutate)

    def test_live_superseded_worker_is_rejected(self):
        def mutate(before, after):
            after["transfer_records"][2].update(pid_live=True, process_role="transfer_worker")

        with self.assertRaisesRegex(ValueError, "after_superseded_transfer_process_still_live"):
            self.run_fixture(mutate)

    def test_missing_direct_rsync_child_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_snapshot_has_no_live_direct_rsync_child"):
            self.run_fixture(lambda before, after: after.update(relevant_processes=[]))

    def test_dependent_pid_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "dependent_pid_changed"):
            self.run_fixture(
                lambda before, after: after["dependent_records"][0]["job"].update(pid=999)
            )

    def test_nonzero_hours_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_counted_hours_nonzero"):
            self.run_fixture(lambda before, after: after.update(counted_hours=1.0))


if __name__ == "__main__":
    unittest.main()
