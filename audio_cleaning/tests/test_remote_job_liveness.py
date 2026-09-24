from __future__ import annotations

import io
import importlib.util
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock


SCRIPTS = Path(__file__).parents[1] / "scripts"


def load_module(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


capture_script = load_module("capture_remote_job_liveness")
audit_script = load_module("audit_remote_job_liveness")


class RemoteJobLivenessTests(unittest.TestCase):
    def record(self, path, job, role, *, live=True, file_age=60, log_age=60, updated_age=60):
        return {
            "path": path,
            "sha256": "a" * 64,
            "file_age_sec": file_age,
            "updated_age_sec": updated_age,
            "pid_live": live,
            "process_role": role if live else None,
            "process": (
                {
                    "pid": job["pid"],
                    "ppid": job.get("expected_ppid", 1),
                    "rss_kib": 100,
                    "elapsed": "01:00",
                    "state": "S",
                    "command": role,
                }
                if live
                else None
            ),
            "log": {"path": path + ".log", "exists": True, "bytes": 10, "age_sec": log_age},
            "job": {key: value for key, value in job.items() if key != "expected_ppid"},
        }

    def write_snapshot(self, root: Path):
        jobs = "/Users/omac/nepali_tts_10000h/jobs"
        current_path = f"{jobs}/k2_to_omac_v1_resume_current.json"
        controller = self.record(
            f"{jobs}/controller.json",
            {
                "controller_id": "controller",
                "kind": "sequential_transfer_controller",
                "status": "launching",
                "phase": "v1",
                "current_job": current_path,
                "pid": 100,
            },
            "transfer_controller",
            updated_age=90000,
        )
        current = self.record(
            current_path,
            {
                "job_id": "k2_to_omac_v1_resume_current",
                "kind": "rsync_transfer",
                "status": "running",
                "pid": 101,
                "expected_ppid": 100,
                "attempts_completed": 46,
                "max_attempts": 64,
                "last_exit_code": 12,
                "next_retry_delay_sec": 120,
            },
            "transfer_worker",
        )
        stale = [
            self.record(
                f"{jobs}/stale-{index}.json",
                {"job_id": f"stale-{index}", "kind": "rsync_transfer", "status": "running", "pid": index},
                "transfer_worker",
                live=False,
                file_age=80000,
                log_age=80000,
                updated_age=80000,
            )
            for index in range(1, 4)
        ]
        failed = self.record(
            f"{jobs}/failed.json",
            {"job_id": "failed", "kind": "rsync_transfer", "status": "failed", "pid": 50},
            "transfer_worker",
            live=False,
        )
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
                f"{jobs}/omac_post_transfer_audits_20260715.json",
                202,
            ),
            (
                "omac_indicvoices_ast_pilot_20260715",
                "upstream",
                "indicvoices_ast_pilot",
                f"{jobs}/omac_queryable_reproduction_audit_20260715.json",
                203,
            ),
            (
                "omac_indicvoices_fingerprint_audit_20260715",
                "upstream",
                "indicvoices_fingerprint_audit",
                f"{jobs}/omac_indicvoices_ast_pilot_20260715.json",
                204,
            ),
        ]
        dependents = []
        for job_id, phase, role, upstream, pid in definitions:
            dependents.append(
                self.record(
                    f"{jobs}/{job_id}.json",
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
            )
        snapshot = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-16T12:00:00+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": controller,
            "transfer_records": [current, *stale, failed],
            "dependent_records": dependents,
            "relevant_processes": [],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        path = root / "snapshot.json"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        return path

    def update_snapshot(self, path: Path, callback):
        value = json.loads(path.read_text(encoding="utf-8"))
        callback(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def run_fixture(self, mutate=None, expected_stale=3):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        snapshot = self.write_snapshot(root)
        if mutate:
            mutate(snapshot)
        return audit_script.audit(snapshot, "controller", expected_stale, 14400, 900, root / "audit.json")

    def test_live_retrying_chain_with_stale_records_passes_zero_hour(self):
        result = self.run_fixture()
        self.assertEqual(result["status"], "verified_live_transfer_with_stale_superseded_records")
        self.assertEqual(result["stale_superseded_running_record_count"], 3)
        self.assertEqual(result["current_transfer_attempts_remaining"], 18)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_dead_current_transfer_is_rejected(self):
        def mutate(path):
            self.update_snapshot(
                path,
                lambda value: value["transfer_records"][0].update(pid_live=False, process_role=None),
            )

        with self.assertRaisesRegex(ValueError, "current_transfer_process_not_live"):
            self.run_fixture(mutate)

    def test_stale_current_activity_is_rejected(self):
        def mutate(path):
            def update(value):
                current = value["transfer_records"][0]
                current["file_age_sec"] = 20000
                current["log"]["age_sec"] = 20000

            self.update_snapshot(path, update)

        with self.assertRaisesRegex(ValueError, "current_transfer_has_no_recent_activity"):
            self.run_fixture(mutate)

    def test_stale_dependent_heartbeat_is_rejected(self):
        def mutate(path):
            self.update_snapshot(
                path,
                lambda value: value["dependent_records"][1].update(updated_age_sec=901),
            )

        with self.assertRaisesRegex(ValueError, "dependent_heartbeat_stale"):
            self.run_fixture(mutate)

    def test_dependency_mismatch_is_rejected(self):
        def mutate(path):
            self.update_snapshot(
                path,
                lambda value: value["dependent_records"][2]["job"].update(upstream_job="wrong.json"),
            )

        with self.assertRaisesRegex(ValueError, "dependent_upstream_mismatch"):
            self.run_fixture(mutate)

    def test_stale_record_count_drift_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "stale_running_transfer_record_count_mismatch"):
            self.run_fixture(expected_stale=2)

    def test_live_superseded_transfer_is_rejected(self):
        def mutate(path):
            def update(value):
                stale = value["transfer_records"][1]
                stale["pid_live"] = True
                stale["process_role"] = "transfer_worker"

            self.update_snapshot(path, update)

        with self.assertRaisesRegex(ValueError, "superseded_transfer_process_still_live"):
            self.run_fixture(mutate, expected_stale=2)

    def test_nonzero_snapshot_hours_are_rejected(self):
        def mutate(path):
            self.update_snapshot(path, lambda value: value.update(counted_hours=1.0))

        with self.assertRaisesRegex(ValueError, "snapshot_counted_hours_nonzero"):
            self.run_fixture(mutate)

    def test_process_table_parser_and_roles(self):
        table = capture_script.parse_process_table(
            " 10 1 2048 01:02 S /bin/sh /x/continue_k2_to_omac_transfers.sh\n"
            " 11 10 4096 00:30 R /usr/bin/rsync -a source dest\n"
        )
        self.assertEqual(table[10]["ppid"], 1)
        self.assertEqual(capture_script.process_role(table[10]["command"]), "transfer_controller")
        self.assertEqual(capture_script.process_role(table[11]["command"]), "rsync_descendant")

    def test_unknown_process_role_is_other(self):
        self.assertEqual(capture_script.process_role("/usr/bin/sleep 300"), "other")

    def test_versioned_transfer_process_roles_are_typed(self):
        controller = (
            "/bin/sh /control/continue_k2_to_omac_transfers_rsync3_v1.sh"
        )
        worker = "/bin/sh /control/transfer_k2_to_omac_rsync3_v1.sh"
        self.assertEqual(capture_script.process_role(controller), "transfer_controller")
        self.assertEqual(capture_script.process_role(worker), "transfer_worker")

    def test_full_ast_quality_process_role_is_typed(self):
        command = "/bin/sh /control/run_omac_indicvoices_ast_full_quality.sh"
        self.assertEqual(
            capture_script.process_role(command), "indicvoices_ast_full_quality"
        )

    def test_stdout_only_capture_emits_json_without_writing_snapshot(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        jobs = root / "jobs"
        jobs.mkdir()
        records = {
            "controller.json": {
                "controller_id": "controller",
                "kind": "sequential_transfer_controller",
                "status": "waiting",
                "pid": 0,
            },
            "transfer.json": {
                "job_id": "transfer",
                "kind": "rsync_transfer",
                "status": "running",
                "pid": 0,
            },
            "dependent.json": {
                "job_id": "dependent",
                "status": "waiting",
                "pid": 0,
            },
        }
        for name, value in records.items():
            (jobs / name).write_text(json.dumps(value), encoding="utf-8")
        output = io.StringIO()
        arguments = [
            str(SCRIPTS / "capture_remote_job_liveness.py"),
            "--jobs-dir",
            str(jobs),
            "--controller-name",
            "controller.json",
            "--transfer-glob",
            "transfer.json",
            "--dependent-name",
            "dependent.json",
            "--stdout-only",
        ]

        with mock.patch("sys.argv", arguments), redirect_stdout(output):
            self.assertEqual(capture_script.main(), 0)

        snapshot = json.loads(output.getvalue())
        self.assertEqual(snapshot["status"], "captured_read_only_job_liveness")
        self.assertEqual(snapshot["jobs_dir"], str(jobs.resolve()))
        self.assertEqual(snapshot["final_accepted_hours"], 0.0)
        self.assertEqual(sorted(path.name for path in jobs.iterdir()), sorted(records))


if __name__ == "__main__":
    unittest.main()
