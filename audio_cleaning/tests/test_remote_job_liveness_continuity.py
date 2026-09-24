from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "audit_remote_job_liveness_continuity.py"
SPEC = importlib.util.spec_from_file_location("audit_remote_job_liveness_continuity", SCRIPT)
assert SPEC and SPEC.loader
continuity_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(continuity_audit)


class RemoteJobLivenessContinuityTests(unittest.TestCase):
    jobs = "/Users/omac/nepali_tts_10000h/jobs"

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
                    "state": "S",
                    "command": role,
                }
                if live
                else None
            ),
            "log": {"exists": True, "age_sec": 60, "bytes": 10},
            "job": {key: value for key, value in job.items() if key != "expected_ppid"},
        }

    def snapshot(self, captured_at, elapsed):
        current_path = f"{self.jobs}/current.json"
        controller = self.record(
            f"{self.jobs}/controller.json",
            {
                "controller_id": "controller",
                "kind": "sequential_transfer_controller",
                "status": "launching",
                "phase": "v1",
                "current_job": current_path,
                "pid": 100,
            },
            "transfer_controller",
        )
        current = self.record(
            current_path,
            {
                "job_id": "current",
                "kind": "rsync_transfer",
                "status": "running",
                "pid": 101,
                "expected_ppid": 100,
                "attempts_completed": 53,
                "max_attempts": 64,
                "source_host": "k2@192.168.10.30",
                "source_root": "/Volumes/T9/asr_work",
                "destination": "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
                "transfer_manifest": "/Users/omac/nepali_tts_10000h/manifests/v1.txt",
                "transfer_manifest_sha256": "a" * 64,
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
                    "pid": 300,
                    "ppid": 101,
                    "elapsed": elapsed,
                    "state": "SN",
                    "role": "rsync_descendant",
                    "command": "/usr/bin/rsync --files-from=v1.txt",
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
        before = self.snapshot("2026-07-16T10:00:00+00:00", "10:00")
        after = self.snapshot("2026-07-16T10:30:00+00:00", "40:00")
        if mutate:
            mutate(before, after)
        before_path = root / "before.json"
        after_path = root / "after.json"
        before_path.write_text(json.dumps(before), encoding="utf-8")
        after_path.write_text(json.dumps(after), encoding="utf-8")
        return continuity_audit.audit(
            before_path,
            after_path,
            "controller",
            3,
            14400,
            14400,
            900,
            root / "audit.json",
        )

    def test_same_attempt_rsync_continuity_passes_zero_hour(self):
        result = self.run_fixture()
        self.assertEqual(result["status"], "verified_same_attempt_rsync_continuity")
        self.assertEqual(result["attempt_advance"], 0)
        self.assertEqual(result["direct_rsync_elapsed_advance_sec"], 1800)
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

    def test_attempt_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "current_transfer_attempts_changed"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(
                    attempts_completed=54
                )
            )

    def test_rsync_pid_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "direct_rsync_pid_changed"):
            self.run_fixture(
                lambda before, after: after["relevant_processes"][0].update(pid=301)
            )

    def test_rsync_elapsed_must_advance(self):
        with self.assertRaisesRegex(ValueError, "direct_rsync_elapsed_did_not_advance"):
            self.run_fixture(
                lambda before, after: after["relevant_processes"][0].update(elapsed="10:00")
            )

    def test_invalid_rsync_elapsed_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_rsync_elapsed_invalid"):
            self.run_fixture(
                lambda before, after: after["relevant_processes"][0].update(elapsed="invalid")
            )

    def test_missing_direct_rsync_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_snapshot_direct_rsync_child_count_mismatch"):
            self.run_fixture(lambda before, after: after.update(relevant_processes=[]))

    def test_duplicate_direct_rsync_is_rejected(self):
        def mutate(before, after):
            after["relevant_processes"].append(dict(after["relevant_processes"][0], pid=301))

        with self.assertRaisesRegex(ValueError, "after_snapshot_direct_rsync_child_count_mismatch"):
            self.run_fixture(mutate)

    def test_rsync_command_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "direct_rsync_command_changed"):
            self.run_fixture(
                lambda before, after: after["relevant_processes"][0].update(command="/usr/bin/rsync v2")
            )

    def test_transfer_scope_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "current_transfer_source_root_changed"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][0]["job"].update(
                    source_root="/different"
                )
            )

    def test_controller_pid_change_is_rejected(self):
        def mutate(before, after):
            after["controller"]["job"]["pid"] = 999
            after["controller"]["process"]["pid"] = 999
            after["transfer_records"][0]["process"]["ppid"] = 999

        with self.assertRaisesRegex(ValueError, "controller_pid_changed"):
            self.run_fixture(mutate)

    def test_stale_record_set_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "stale_running_transfer_record_set_changed"):
            self.run_fixture(
                lambda before, after: after["transfer_records"][1].update(
                    path=f"{self.jobs}/different-stale.json"
                )
            )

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
        self.assertEqual(result["status"], "verified_same_attempt_rsync_continuity")
        self.assertEqual(result["stale_superseded_running_record_count"], 3)

    def test_dependent_pid_change_is_rejected(self):
        def mutate(before, after):
            after["dependent_records"][0]["job"]["pid"] = 999
            after["dependent_records"][0]["process"]["pid"] = 999

        with self.assertRaisesRegex(ValueError, "dependent_pid_changed"):
            self.run_fixture(mutate)

    def test_stale_dependent_heartbeat_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_dependent_heartbeat_stale"):
            self.run_fixture(
                lambda before, after: after["dependent_records"][2].update(updated_age_sec=901)
            )

    def test_nonzero_hours_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_final_accepted_hours_nonzero"):
            self.run_fixture(lambda before, after: after.update(final_accepted_hours=1.0))


if __name__ == "__main__":
    unittest.main()
