from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "audit_remote_job_liveness_completion.py"
SPEC = importlib.util.spec_from_file_location(
    "audit_remote_job_liveness_completion", SCRIPT
)
assert SPEC and SPEC.loader
completion_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(completion_audit)


class RemoteJobLivenessCompletionTests(unittest.TestCase):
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

    def transfer_job(self, job_id, pid, status, manifest, manifest_sha):
        return {
            "job_id": job_id,
            "kind": "rsync_transfer",
            "status": status,
            "pid": pid,
            "expected_ppid": 100,
            "attempts_completed": 5,
            "max_attempts": 64,
            "source_host": "k2@192.168.10.30",
            "source_root": "/Volumes/T9/asr_work",
            "destination": "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
            "transfer_manifest": f"/Users/omac/nepali_tts_10000h/manifests/{manifest}",
            "transfer_manifest_sha256": manifest_sha,
            "started_at": "2026-07-16T06:00:00+00:00",
        }

    def controller(self, status, phase, current_job, *, live):
        return self.record(
            f"{self.jobs}/controller.json",
            {
                "controller_id": "controller",
                "kind": "sequential_transfer_controller",
                "status": status,
                "phase": phase,
                "current_job": current_job,
                "active_transfer_pid": 102 if current_job else None,
                "pid": 100,
                "started_at": "2026-07-16T05:00:00+00:00",
            },
            "transfer_controller",
            live=live,
            updated_age=90000,
        )

    def stale_records(self):
        return [
            self.record(
                f"{self.jobs}/stale-{index}.json",
                {
                    "job_id": f"stale-{index}",
                    "kind": "rsync_transfer",
                    "status": "running",
                    "pid": index,
                },
                "transfer_worker",
                live=False,
            )
            for index in range(3)
        ]

    def dependents(self):
        definitions = [
            (
                "omac_post_transfer_audits_20260715",
                "transfer",
                "post_transfer_audit",
                None,
                201,
            ),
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
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                },
                role,
                updated_age=120,
            )
            for job_id, phase, role, upstream, pid in definitions
        ]

    def snapshots(self):
        v1_path = f"{self.jobs}/v1.json"
        v2_path = f"{self.jobs}/v2.json"
        v1_job = self.transfer_job("v1", 101, "complete", "v1.txt", self.v1_sha)
        v1_job.update(
            exit_code=0,
            verification_differences=0,
            finished_at="2026-07-16T09:00:00+00:00",
        )
        v2_before_job = self.transfer_job(
            "v2", 102, "running", "v2.txt", self.v2_sha
        )
        v2_after_job = dict(v2_before_job)
        v2_after_job.update(
            status="complete",
            attempts_completed=6,
            exit_code=0,
            verification_differences=0,
            finished_at="2026-07-16T10:30:00+00:00",
        )
        before = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-16T10:00:00+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": self.controller("waiting", "v2", v2_path, live=True),
            "transfer_records": [
                self.record(v1_path, v1_job, "transfer_worker", live=False),
                self.record(v2_path, v2_before_job, "transfer_worker"),
                *self.stale_records(),
            ],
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
        after = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-16T11:00:00+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": self.controller("complete", "complete", "", live=False),
            "transfer_records": [
                self.record(v1_path, v1_job, "transfer_worker", live=False),
                self.record(v2_path, v2_after_job, "transfer_worker", live=False),
                *self.stale_records(),
            ],
            "dependent_records": self.dependents(),
            "relevant_processes": [],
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
        output_path = root / "audit.json"
        before_path.write_text(json.dumps(before), encoding="utf-8")
        after_path.write_text(json.dumps(after), encoding="utf-8")
        result = completion_audit.audit(
            before_path,
            after_path,
            "controller",
            "v2",
            self.v1_sha,
            self.v2_sha,
            3,
            14400,
            3600,
            900,
            output_path,
        )
        self.assertEqual(json.loads(output_path.read_text(encoding="utf-8")), result)
        return result

    def test_verified_terminal_completion_passes_zero_hour(self):
        result = self.run_fixture()
        self.assertEqual(result["status"], "verified_serialized_transfer_completion")
        self.assertTrue(result["full_transfer_completion_verified"])
        self.assertEqual(result["first_transfer_verification_differences"], 0)
        self.assertEqual(result["final_transfer_verification_differences"], 0)
        self.assertEqual(result["live_transfer_worker_count_after"], 0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_controller_must_reach_terminal_complete_state(self):
        with self.assertRaisesRegex(ValueError, "after_controller_status_not_complete"):
            self.run_fixture(
                lambda before, after: after["controller"]["job"].update(
                    status="waiting"
                )
            )

    def test_final_transfer_requires_zero_verification_differences(self):
        with self.assertRaisesRegex(
            ValueError, "after_final_transfer_verification_not_zero_difference"
        ):
            self.run_fixture(
                lambda before, after: after["transfer_records"][1]["job"].update(
                    verification_differences=1
                )
            )

    def test_surviving_final_worker_is_rejected(self):
        def mutate(before, after):
            record = after["transfer_records"][1]
            record.update(
                pid_live=True,
                process_role="transfer_worker",
                process={
                    "pid": 102,
                    "ppid": 100,
                    "state": "SN",
                    "command": "transfer_worker",
                },
            )

        with self.assertRaisesRegex(ValueError, "after_final_transfer_process_still_live"):
            self.run_fixture(mutate)

    def test_surviving_final_rsync_child_is_rejected(self):
        with self.assertRaisesRegex(
            ValueError, "after_snapshot_has_surviving_final_rsync_child"
        ):
            self.run_fixture(
                lambda before, after: after.update(
                    relevant_processes=[
                        {
                            "pid": 301,
                            "ppid": 102,
                            "state": "SN",
                            "role": "rsync_descendant",
                        }
                    ]
                )
            )

    def test_first_tranche_proof_must_be_unique(self):
        def mutate(before, after):
            before["transfer_records"].append(dict(before["transfer_records"][0]))

        with self.assertRaisesRegex(
            ValueError, "before_first_verified_manifest_record_missing_or_duplicated"
        ):
            self.run_fixture(mutate)

    def test_scope_change_between_tranches_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "transfer_scope_changed:source_root"):
            self.run_fixture(
                lambda before, after: before["transfer_records"][0]["job"].update(
                    source_root="/different"
                )
            )

    def test_stale_record_set_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "stale_running_transfer_record_set_changed"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][2]["job"].update(
                    status="interrupted"
                )
            )

    def test_dependent_pid_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "dependent_pid_changed"):
            self.run_fixture(
                lambda before, after: after["dependent_records"][0]["job"].update(
                    pid=999
                )
            )

    def test_stale_final_activity_is_rejected(self):
        def mutate(before, after):
            record = before["transfer_records"][1]
            record["file_age_sec"] = 4000
            record["log"]["age_sec"] = 4000

        with self.assertRaisesRegex(ValueError, "before_final_transfer_has_no_recent_activity"):
            self.run_fixture(mutate)

    def test_final_attempt_count_cannot_regress(self):
        with self.assertRaisesRegex(ValueError, "final_transfer_attempt_count_invalid"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][1]["job"].update(
                    attempts_completed=4
                )
            )

    def test_dependent_chain_cannot_start_out_of_order(self):
        def mutate(before, after):
            query = after["dependent_records"][1]
            query["job"]["status"] = "running"

        with self.assertRaisesRegex(ValueError, "after_dependent_started_out_of_order"):
            self.run_fixture(mutate)

    def test_terminal_dependent_failure_requires_intervention(self):
        def mutate(before, after):
            post = after["dependent_records"][0]
            post["job"]["status"] = "failed"
            post.update(pid_live=False, process_role=None, process=None)

        result = self.run_fixture(mutate)
        self.assertTrue(result["full_transfer_completion_verified"])
        self.assertTrue(result["operator_intervention_required_now"])
        self.assertEqual(
            result["safe_next_action"],
            "inspect_existing_serialized_downstream_failure",
        )

    def test_nonzero_snapshot_hours_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_counted_hours_nonzero"):
            self.run_fixture(lambda before, after: after.update(counted_hours=1.0))


if __name__ == "__main__":
    unittest.main()
