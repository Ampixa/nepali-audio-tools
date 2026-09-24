from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "audio_cleaning" / "scripts"
CONTRACT = (
    REPO_ROOT
    / "audio_cleaning"
    / "sources"
    / "omac_manifest_normalized_dependent_chain_v1.json"
)


def load_module():
    path = SCRIPTS / "audit_remote_named_job_liveness.py"
    spec = importlib.util.spec_from_file_location(
        "audit_remote_named_job_liveness", path
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_module()


class RemoteNamedJobLivenessTests(unittest.TestCase):
    def record(
        self,
        path: str,
        job: dict,
        role: str,
        *,
        ppid: int = 1,
    ) -> dict:
        return {
            "path": path,
            "sha256": "a" * 64,
            "file_age_sec": 60,
            "updated_age_sec": 60,
            "pid_live": True,
            "process_role": role,
            "process": {
                "pid": job["pid"],
                "ppid": ppid,
                "rss_kib": 100,
                "elapsed": "01:00",
                "state": "S",
                "command": role,
            },
            "log": {
                "path": path + ".log",
                "exists": True,
                "bytes": 10,
                "age_sec": 60,
            },
            "job": job,
        }

    def write_snapshot(self, root: Path) -> Path:
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        jobs = "/Users/omac/nepali_tts_10000h/jobs"
        controller_id = contract["controller_id"]
        controller_pid = 100
        transfer_path = f"{jobs}/normalized_transfer.json"
        controller = self.record(
            f"{jobs}/{controller_id}.json",
            {
                "controller_id": controller_id,
                "kind": "sequential_transfer_controller",
                "status": "waiting",
                "phase": "v2",
                "current_job": transfer_path,
                "pid": controller_pid,
            },
            "transfer_controller",
        )
        transfer = self.record(
            transfer_path,
            {
                "job_id": "normalized_transfer",
                "kind": "rsync_transfer",
                "status": "running",
                "pid": 101,
                "attempts_completed": 0,
                "max_attempts": 64,
            },
            "transfer_worker",
            ppid=controller_pid,
        )
        dependents = []
        for index, row in enumerate(contract["dependents"], start=201):
            upstream_id = row["upstream_job_id"]
            dependents.append(
                self.record(
                    f"{jobs}/{row['job_id']}.json",
                    {
                        "job_id": row["job_id"],
                        "status": "waiting",
                        "phase": row["phase"],
                        "pid": index,
                        "upstream_job": (
                            None
                            if upstream_id is None
                            else f"{jobs}/{upstream_id}.json"
                        ),
                        "candidate_audio_hours": 0.0,
                        "counted_hours": 0.0,
                        "final_accepted_hours": 0.0,
                    },
                    row["process_role"],
                )
            )
        snapshot = {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-24T03:00:00+00:00",
            "host": "omacs-MacBook-Pro.local",
            "controller": controller,
            "transfer_records": [transfer],
            "dependent_records": dependents,
            "relevant_processes": [],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        path = root / "snapshot.json"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        return path

    def test_normalized_named_chain_passes_zero_hour(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot = self.write_snapshot(root)
            output = root / "audit.json"
            result = auditor.audit(
                snapshot,
                CONTRACT,
                "k2_to_omac_controller_manifest_normalized_20260724T020820Z",
                0,
                14400,
                900,
                output,
            )
            self.assertEqual(
                result["status"],
                "verified_live_transfer_with_stale_superseded_records",
            )
            self.assertEqual(result["dependent_job_count"], 5)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertEqual(
                result["named_chain_auditor"]["dependent_contract_sha256"],
                auditor.sha256_file(CONTRACT),
            )
            self.assertEqual(json.loads(output.read_text()), result)

    def test_unexpected_dependent_id_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            snapshot = self.write_snapshot(root)
            value = json.loads(snapshot.read_text())
            value["dependent_records"][0]["job"]["job_id"] = "wrong_job"
            snapshot.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "dependent_job_set_mismatch"):
                auditor.audit(
                    snapshot,
                    CONTRACT,
                    "k2_to_omac_controller_manifest_normalized_20260724T020820Z",
                    0,
                    14400,
                    900,
                    root / "audit.json",
                )

    def test_branched_contract_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "contract.json"
            value = json.loads(CONTRACT.read_text())
            value["dependents"][2]["upstream_job_id"] = value["dependents"][0][
                "job_id"
            ]
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "linear chain"):
                auditor.load_dependent_contract(path)

    def test_base_auditor_hash_is_pinned(self) -> None:
        _, path = auditor.load_base_auditor()
        self.assertEqual(auditor.sha256_file(path), auditor.BASE_AUDITOR_SHA256)


if __name__ == "__main__":
    unittest.main()
