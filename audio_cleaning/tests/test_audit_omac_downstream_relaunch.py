from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_omac_downstream_relaunch.py"
SPEC = importlib.util.spec_from_file_location("audit_omac_downstream_relaunch", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class AuditOmacDownstreamRelaunchTests(unittest.TestCase):
    controller_id = "controller-resume"
    ids = {
        "post": "post-resume",
        "query": "query-resume",
        "ast": "ast-resume",
        "fingerprint": "fingerprint-resume",
        "full": "full-resume",
    }

    def record(self, job, role, ppid=1):
        return {
            "path": f"/jobs/{job['job_id']}.json",
            "file_age_sec": 20,
            "updated_age_sec": 20,
            "pid_live": True,
            "process_role": role,
            "process": {"pid": job["pid"], "ppid": ppid, "command": role},
            "log": {"exists": True, "age_sec": 20},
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
            "current_job": "/jobs/transfer.json",
        }
        transfer = self.record(
            {
                "job_id": "transfer",
                "status": "running",
                "pid": 101,
                "active_rsync_pid": 102,
            },
            "transfer_worker",
            ppid=100,
        )
        definitions = (
            ("post", "transfer", "post_transfer_audit", None),
            ("query", "upstream", "queryable_reproduction_audit", "post"),
            ("ast", "upstream", "indicvoices_ast_pilot", "query"),
            (
                "fingerprint",
                "upstream",
                "indicvoices_fingerprint_audit",
                "ast",
            ),
            ("full", "upstream", "indicvoices_ast_full_quality", "fingerprint"),
        )
        dependents = []
        relevant = [
            {
                "pid": 102,
                "ppid": 101,
                "role": "rsync_descendant",
                "command": "/usr/bin/rsync",
            }
        ]
        for index, (key, phase, role, upstream_key) in enumerate(definitions, 1):
            pid = 200 + index
            guard_pid = 300 + index
            job = {
                "job_id": self.ids[key],
                "status": "waiting",
                "phase": phase,
                "pid": pid,
                "active_child_pid": None,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "sleep_guard": {
                    "pid": guard_pid,
                    "bound_pid": pid,
                    "binding": "process_bound_caffeinate",
                    "command": f"/usr/bin/caffeinate -s -w {pid}",
                },
            }
            if upstream_key is None:
                job["transfer_controller"] = f"/jobs/{self.controller_id}.json"
            else:
                job["upstream_job"] = f"/jobs/{self.ids[upstream_key]}.json"
            if key == "full":
                job["ast_pilot_job"] = f"/jobs/{self.ids['ast']}.json"
                job["basic_quality_job"] = f"/jobs/{self.ids['post']}.json"
            dependents.append(self.record(job, role))
            relevant.append(
                {
                    "pid": guard_pid,
                    "ppid": pid,
                    "role": "other",
                    "command": f"/usr/bin/caffeinate -s -w {pid}",
                }
            )
        return {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-22T19:34:50+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": {
                "job": controller_job,
                "pid_live": True,
                "process_role": "transfer_controller",
                "updated_age_sec": 20,
            },
            "transfer_records": [transfer],
            "dependent_records": dependents,
            "relevant_processes": relevant,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def run_audit(self, mutate=None):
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
            self.ids["post"],
            self.ids["query"],
            self.ids["ast"],
            self.ids["fingerprint"],
            self.ids["full"],
            180,
            root / "audit.json",
        )

    def test_guarded_serialized_waiting_chain_passes_zero_hour(self):
        result = self.run_audit()
        self.assertEqual(result["status"], "verified_omac_downstream_relaunch_waiting")
        self.assertEqual(result["live_waiting_runner_count"], 5)
        self.assertEqual(result["live_process_bound_sleep_guard_count"], 5)
        self.assertFalse(result["downstream_compute_started"])
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_dead_runner_is_rejected(self):
        def mutate(snapshot):
            snapshot["dependent_records"][2].update(pid_live=False, process_role=None)

        with self.assertRaisesRegex(ValueError, "dependent_process_not_live_or_typed"):
            self.run_audit(mutate)

    def test_missing_guard_process_is_rejected(self):
        def mutate(snapshot):
            snapshot["relevant_processes"] = [
                process for process in snapshot["relevant_processes"] if process["pid"] != 303
            ]

        with self.assertRaisesRegex(ValueError, "dependent_sleep_guard_process_missing"):
            self.run_audit(mutate)

    def test_upstream_substitution_is_rejected(self):
        def mutate(snapshot):
            snapshot["dependent_records"][3]["job"]["upstream_job"] = "/jobs/wrong.json"

        with self.assertRaisesRegex(ValueError, "dependent_upstream_mismatch"):
            self.run_audit(mutate)

    def test_compute_started_while_waiting_is_rejected(self):
        def mutate(snapshot):
            snapshot["dependent_records"][0]["job"]["active_child_pid"] = 999

        with self.assertRaisesRegex(ValueError, "dependent_started_compute_while_waiting"):
            self.run_audit(mutate)

    def test_full_quality_cross_link_mismatch_is_rejected(self):
        def mutate(snapshot):
            snapshot["dependent_records"][4]["job"]["basic_quality_job"] = "/jobs/wrong.json"

        with self.assertRaisesRegex(ValueError, "full_ast_quality_basic_cross_link_mismatch"):
            self.run_audit(mutate)


if __name__ == "__main__":
    unittest.main()
