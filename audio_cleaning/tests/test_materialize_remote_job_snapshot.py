from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO_ROOT
    / "audio_cleaning"
    / "scripts"
    / "materialize_remote_job_snapshot.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "materialize_remote_job_snapshot", SCRIPT
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


materializer = load_module()


class MaterializeRemoteJobSnapshotTests(unittest.TestCase):
    jobs = "/Users/omac/nepali_tts_10000h/jobs"

    def record(self, job_id: str, job: dict) -> dict:
        return {
            "path": f"{self.jobs}/{job_id}.json",
            "sha256": "a" * 64,
            "job": job,
        }

    def snapshot_value(self) -> dict:
        controller_id = "controller"
        transfer_id = "transfer"
        controller = self.record(
            controller_id,
            {
                "controller_id": controller_id,
                "current_job": f"{self.jobs}/{transfer_id}.json",
                "status": "waiting",
            },
        )
        transfer = self.record(
            transfer_id,
            {"job_id": transfer_id, "status": "running"},
        )
        dependents = []
        for index in range(5):
            candidate_field = (
                "candidate_hours" if index == 0 else "candidate_audio_hours"
            )
            dependents.append(
                self.record(
                    f"dependent_{index}",
                    {
                        "job_id": f"dependent_{index}",
                        "status": "waiting",
                        candidate_field: 0.0,
                        "counted_hours": 0.0,
                        "final_accepted_hours": 0.0,
                    },
                )
            )
        return {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-24T04:30:00+00:00",
            "controller": controller,
            "transfer_records": [transfer],
            "dependent_records": dependents,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def write_snapshot(self, root: Path, value: dict | None = None) -> Path:
        path = root / "snapshot.json"
        path.write_text(json.dumps(value or self.snapshot_value()), encoding="utf-8")
        return path

    def test_materializes_controller_current_transfer_and_dependents(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot = self.write_snapshot(root)
            output = root / "records"
            result = materializer.materialize(snapshot, output)
            self.assertEqual(result["status"], "materialized_current_remote_job_records")
            self.assertEqual(result["materialized_record_count"], 7)
            self.assertEqual(result["new_record_count"], 7)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            for record in materializer.current_records(self.snapshot_value()):
                filename, job = record
                self.assertEqual(json.loads((output / filename).read_text()), job)
            self.assertEqual(
                json.loads((output / "materialization_receipt.json").read_text()),
                result,
            )

    def test_exact_existing_records_are_reused(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot = self.write_snapshot(root)
            output = root / "records"
            output.mkdir()
            controller = self.snapshot_value()["controller"]
            (output / "controller.json").write_text(json.dumps(controller["job"]))
            result = materializer.materialize(snapshot, output)
            self.assertEqual(result["reused_exact_record_count"], 1)
            self.assertEqual(result["new_record_count"], 6)

    def test_existing_mismatched_record_is_rejected_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot = self.write_snapshot(root)
            output = root / "records"
            output.mkdir()
            (output / "controller.json").write_text('{"wrong": true}')
            with self.assertRaisesRegex(ValueError, "does not match snapshot"):
                materializer.materialize(snapshot, output)
            self.assertEqual([path.name for path in output.iterdir()], ["controller.json"])

    def test_current_transfer_path_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            value = self.snapshot_value()
            value["controller"]["job"]["current_job"] = f"{self.jobs}/missing.json"
            snapshot = self.write_snapshot(root, value)
            with self.assertRaisesRegex(ValueError, "missing or duplicated"):
                materializer.materialize(snapshot, root / "records")

    def test_duplicate_or_nonzero_dependent_is_rejected(self) -> None:
        value = self.snapshot_value()
        value["dependent_records"][1]["path"] = value["dependent_records"][0]["path"]
        value["dependent_records"][1]["job"]["job_id"] = "dependent_0"
        with self.assertRaisesRegex(ValueError, "duplicate materialized filename"):
            materializer.current_records(value)

        value = self.snapshot_value()
        value["dependent_records"][0]["job"]["final_accepted_hours"] = 1.0
        with self.assertRaisesRegex(ValueError, "must remain numeric zero"):
            materializer.current_records(value)


if __name__ == "__main__":
    unittest.main()
