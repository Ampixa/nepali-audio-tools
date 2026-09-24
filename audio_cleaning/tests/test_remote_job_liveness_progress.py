from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_remote_job_liveness_progress.py"
SPEC = importlib.util.spec_from_file_location("audit_remote_job_liveness_progress", SCRIPT)
assert SPEC and SPEC.loader
progress_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(progress_audit)


class RemoteJobLivenessProgressTests(unittest.TestCase):
    jobs = "/Users/omac/nepali_tts_10000h/jobs"

    def record(self, path, job, role, *, live=True, file_age=60, log_age=60, updated_age=60):
        return {
            "path": path,
            "file_age_sec": file_age,
            "updated_age_sec": updated_age,
            "pid_live": live,
            "process_role": role if live else None,
            "process": (
                {
                    "pid": job["pid"],
                    "ppid": job.get("expected_ppid", 1),
                    "state": "S",
                    "command": role,
                }
                if live
                else None
            ),
            "log": {"exists": True, "age_sec": log_age, "bytes": 10},
            "job": {key: value for key, value in job.items() if key != "expected_ppid"},
        }

    def snapshot(self, captured_at, attempts, rsync_pid):
        current_path = f"{self.jobs}/current.json"
        controller = self.record(
            f"{self.jobs}/controller.json",
            {
                "controller_id": "controller",
                "kind": "sequential_transfer_controller",
                "status": "launching",
                "current_job": current_path,
                "pid": 100,
            },
            "transfer_controller",
            updated_age=90000,
        )
        current = self.record(
            current_path,
            {
                "job_id": "current",
                "kind": "rsync_transfer",
                "status": "running",
                "pid": 101,
                "expected_ppid": 100,
                "attempts_completed": attempts,
                "max_attempts": 64,
            },
            "transfer_worker",
        )
        stale = [
            self.record(
                f"{self.jobs}/stale-{index}.json",
                {"job_id": f"stale-{index}", "status": "running", "pid": index},
                "transfer_worker",
                live=False,
            )
            for index in range(3)
        ]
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
        dependents = [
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
        return {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": captured_at,
            "host": "omacs-MacBook-Pro.local",
            "controller": controller,
            "transfer_records": [current, *stale],
            "dependent_records": dependents,
            "relevant_processes": [
                {
                    "pid": rsync_pid,
                    "ppid": 101,
                    "state": "SN",
                    "role": "rsync_descendant",
                    "command": "/usr/bin/rsync",
                }
            ],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def run_fixture(self, mutate=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        before = self.snapshot("2026-07-16T07:00:00+00:00", 46, 300)
        after = self.snapshot("2026-07-16T09:00:00+00:00", 50, 301)
        if mutate:
            mutate(before, after)
        before_path = root / "before.json"
        after_path = root / "after.json"
        before_path.write_text(json.dumps(before), encoding="utf-8")
        after_path.write_text(json.dumps(after), encoding="utf-8")
        return progress_audit.audit(
            before_path,
            after_path,
            "controller",
            3,
            1,
            14400,
            14400,
            900,
            root / "audit.json",
        )

    def test_retry_progress_with_active_rsync_passes_zero_hour(self):
        result = self.run_fixture()
        self.assertEqual(result["status"], "verified_retry_progress_with_active_rsync")
        self.assertEqual(result["attempt_advance"], 4)
        self.assertEqual(result["attempts_remaining_after"], 14)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_five_job_dependency_chain_is_bound_dynamically(self):
        def mutate(before, after):
            for snapshot in (before, after):
                snapshot["dependent_records"].append(
                    self.record(
                        f"{self.jobs}/omac_indicvoices_ast_full_quality_resume.json",
                        {
                            "job_id": "omac_indicvoices_ast_full_quality_resume",
                            "status": "waiting",
                            "phase": "upstream",
                            "pid": 205,
                            "upstream_job": (
                                f"{self.jobs}/omac_indicvoices_fingerprint_audit_20260715.json"
                            ),
                            "counted_hours": 0.0,
                        },
                        "indicvoices_ast_full_quality",
                        updated_age=120,
                    )
                )

        result = self.run_fixture(mutate)
        self.assertEqual(result["dependent_job_count"], 5)
        self.assertIn(
            "omac_indicvoices_ast_full_quality_resume", result["dependent_job_ids"]
        )

    def test_after_dependency_set_drift_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_dependent_job_set_mismatch"):
            self.run_fixture(lambda before, after: after["dependent_records"].pop())

    def test_before_dependency_chain_branch_is_rejected(self):
        def mutate(before, after):
            for snapshot in (before, after):
                snapshot["dependent_records"][3]["job"]["upstream_job"] = (
                    f"{self.jobs}/omac_queryable_reproduction_audit_20260715.json"
                )

        with self.assertRaisesRegex(ValueError, "before_dependent_chain_branches"):
            self.run_fixture(mutate)

    def test_nonchronological_snapshots_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "snapshots_not_chronological"):
            self.run_fixture(lambda before, after: after.update(captured_at=before["captured_at"]))

    def test_controller_pid_change_is_rejected(self):
        def mutate(before, after):
            after["controller"]["job"]["pid"] = 999
            after["controller"]["process"]["pid"] = 999
            after["transfer_records"][0]["process"]["ppid"] = 999

        with self.assertRaisesRegex(ValueError, "controller_pid_changed"):
            self.run_fixture(mutate)

    def test_current_transfer_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "current_transfer_job_changed"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(job_id="replacement")
            )

    def test_attempts_must_advance(self):
        with self.assertRaisesRegex(ValueError, "current_transfer_attempts_did_not_advance"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(attempts_completed=46)
            )

    def test_exhausted_retry_budget_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "current_transfer_retry_budget_exhausted"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(attempts_completed=64)
            )

    def test_missing_direct_rsync_child_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_snapshot_has_no_live_direct_rsync_child"):
            self.run_fixture(lambda before, after: after.update(relevant_processes=[]))

    def test_stale_record_set_drift_is_rejected(self):
        def mutate(before, after):
            after["transfer_records"][1]["path"] = f"{self.jobs}/different-stale.json"

        with self.assertRaisesRegex(ValueError, "stale_running_transfer_record_set_changed"):
            self.run_fixture(mutate)

    def test_unrelated_process_reusing_stale_pid_remains_stale(self):
        def mutate(before, after):
            after["transfer_records"][1].update(
                pid_live=True,
                process_role="other",
                process={
                    "pid": after["transfer_records"][1]["job"]["pid"],
                    "ppid": 999,
                    "state": "S",
                    "command": "sleep 15",
                },
            )

        result = self.run_fixture(mutate)
        self.assertEqual(result["status"], "verified_retry_progress_with_active_rsync")
        self.assertEqual(result["stale_superseded_running_record_count"], 3)

    def test_dependent_process_regression_is_rejected(self):
        def mutate(before, after):
            after["dependent_records"][2].update(pid_live=False, process_role=None)

        with self.assertRaisesRegex(ValueError, "after_dependent_process_not_live"):
            self.run_fixture(mutate)

    def test_nonzero_hours_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_counted_hours_nonzero"):
            self.run_fixture(lambda before, after: after.update(counted_hours=1.0))


if __name__ == "__main__":
    unittest.main()
