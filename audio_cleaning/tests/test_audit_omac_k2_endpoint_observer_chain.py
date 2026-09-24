from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "audit_omac_k2_endpoint_observer_chain.py"
)
SPEC = importlib.util.spec_from_file_location("observer_chain_auditor", SCRIPT)
assert SPEC and SPEC.loader
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


class EndpointObserverChainAuditorTests(unittest.TestCase):
    IDS = [
        "omac_k2_active_endpoint_capture_20260724T060000Z",
        "omac_k2_active_endpoint_capture_20260724T063000Z",
        "omac_k2_active_endpoint_capture_20260724T070000Z",
    ]
    NOW = datetime(2026, 7, 24, 7, 1, tzinfo=timezone.utc)

    def hash(self, path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def artifact(self, path: Path) -> dict[str, str]:
        return {"path": str(path.resolve()), "sha256": self.hash(path)}

    def write_json(self, path: Path, value: dict) -> None:
        path.write_text(json.dumps(value) + "\n")

    def write_capture(self, root: Path, capture_id: str) -> Path:
        capture_dir = root / capture_id
        capture_dir.mkdir(exist_ok=True)
        omac = capture_dir / "omac_receiver_endpoint.json"
        k2 = capture_dir / "k2_sender_endpoint.json"
        omac.write_text("{}\n")
        k2.write_text("{}\n")
        receipt = capture_dir / "capture_receipt.json"
        self.write_json(
            receipt,
            {
                "artifacts": {
                    "k2_sender_endpoint": self.artifact(k2),
                    "omac_receiver_endpoint": self.artifact(omac),
                },
                "candidate_audio_hours": 0.0,
                "capture_id": capture_id,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        return receipt

    def write_pair_audit(self, root: Path, capture_id: str, receipt: Path) -> Path:
        source = root / "pair_auditor.py"
        source.write_text("# pair\n")
        path = root / f"pair_{capture_id}.json"
        self.write_json(
            path,
            {
                "artifacts": {
                    "auditor_source": self.artifact(source),
                    "current_receipt": self.artifact(receipt),
                },
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "current_capture": {"capture_id": capture_id},
                "final_accepted_hours": 0.0,
                "transfer_completion_verified": False,
            },
        )
        return path

    def write_series_audit(
        self, root: Path, capture_id: str, pair_count: int, pair_audit: Path
    ) -> Path:
        source = root / "series_auditor.py"
        source.write_text("# series\n")
        path = root / f"series_{capture_id}.json"
        self.write_json(
            path,
            {
                "artifacts": {
                    "pair_audit": self.artifact(pair_audit),
                    "series_auditor_source": self.artifact(source),
                },
                "candidate_audio_hours": 0.0,
                "capture_chain": {
                    "capture_count": pair_count + 1,
                    "last_capture_id": capture_id,
                    "pair_audit_count": pair_count,
                },
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "transfer_completion_verified": False,
            },
        )
        return path

    def write_launch(
        self,
        root: Path,
        stage: str,
        state: Path,
        pid: int,
        deadline: str,
        configuration_sha256: str,
    ) -> Path:
        source = root / f"{stage}_observer.py"
        source.write_text(f"# {stage}\n")
        support = root / f"{stage}_support.txt"
        support.write_text("support\n")
        if stage == "endpoint":
            value = {
                "artifacts": {
                    "observer_source": self.artifact(source),
                    "support": self.artifact(support),
                },
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "launch_version": auditor.LAUNCH_CONTRACTS[stage][1],
                "observer": {
                    "configuration_sha256": configuration_sha256,
                    "deadline_at": deadline,
                    "nice": 20,
                    "pid": pid,
                    "state": str(state.resolve()),
                },
                "status": auditor.LAUNCH_CONTRACTS[stage][2],
            }
        else:
            artifact_name = "companion_source"
            value = {
                "artifacts": {
                    artifact_name: self.artifact(source),
                    "support": self.artifact(support),
                },
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "launch": {
                    "configuration_sha256": configuration_sha256,
                    "deadline_at": deadline,
                    "mutable_state": str(state.resolve()),
                    "nice": 20,
                    "pid": pid,
                },
                "receipt_version": auditor.LAUNCH_CONTRACTS[stage][1],
                "status": auditor.LAUNCH_CONTRACTS[stage][2],
            }
            if stage == "pair":
                value["initial_state"] = {
                    "source_observer_captures_completed": 2
                }
            else:
                value["seed"] = {"pair_audit_count": 2}
        path = root / f"{stage}_launch.json"
        self.write_json(path, value)
        return path

    def state_common(
        self, stage: str, deadline: str, configuration_sha256: str
    ) -> dict:
        version_field = "observer_version" if stage == "endpoint" else "companion_version"
        return {
            "candidate_audio_hours": 0.0,
            "configuration_sha256": configuration_sha256,
            "counted_hours": 0.0,
            "deadline_at": deadline,
            "final_accepted_hours": 0.0,
            "operator_intervention_required_now": False,
            "polls_completed": 10,
            "status": auditor.WAITING_STATUSES[stage],
            "updated_at": "2026-07-24T07:00:30+00:00",
            version_field: auditor.VERSIONS[stage],
        }

    def fixtures(self, root: Path) -> dict:
        endpoint_state = root / "endpoint_state.json"
        pair_state = root / "pair_state.json"
        series_state = root / "series_state.json"
        deadlines = {
            "endpoint": "2026-07-25T06:00:00+00:00",
            "pair": "2026-07-25T07:00:00+00:00",
            "series": "2026-07-25T08:00:00+00:00",
        }
        configs = {stage: stage * 64 for stage in auditor.STAGES}
        launches = {
            stage: self.write_launch(
                root,
                stage,
                {
                    "endpoint": endpoint_state,
                    "pair": pair_state,
                    "series": series_state,
                }[stage],
                100 + index,
                deadlines[stage],
                configs[stage],
            )
            for index, stage in enumerate(auditor.STAGES)
        }
        receipt = self.write_capture(root, self.IDS[1])
        pair_audit = self.write_pair_audit(root, self.IDS[1], receipt)
        series_audit = self.write_series_audit(root, self.IDS[1], 3, pair_audit)
        endpoint = self.state_common("endpoint", deadlines["endpoint"], configs["endpoint"])
        endpoint.update(
            {
                "capture_errors_observed": 0,
                "captures_completed": 3,
                "last_capture_id": self.IDS[1],
                "last_capture_receipt": str(receipt.resolve()),
                "last_capture_receipt_sha256": self.hash(receipt),
                "ssh_errors_observed": 0,
            }
        )
        pair = self.state_common("pair", deadlines["pair"], configs["pair"])
        pair.update(
            {
                "audit_errors_observed": 0,
                "audits_completed": 1,
                "configuration": {
                    "endpoint_observer_state": str(endpoint_state.resolve())
                },
                "last_audit": str(pair_audit.resolve()),
                "last_audit_sha256": self.hash(pair_audit),
                "last_audited_capture_id": self.IDS[1],
            }
        )
        series = self.state_common("series", deadlines["series"], configs["series"])
        series.update(
            {
                "configuration": {
                    "audit_companion_state": str(pair_state.resolve())
                },
                "last_pair_audit_count": 3,
                "last_series": str(series_audit.resolve()),
                "last_series_capture_id": self.IDS[1],
                "last_series_sha256": self.hash(series_audit),
                "series_completed": 1,
                "series_errors_observed": 0,
            }
        )
        self.write_json(endpoint_state, endpoint)
        self.write_json(pair_state, pair)
        self.write_json(series_state, series)
        return {
            "endpoint_launch_path": launches["endpoint"],
            "endpoint_state_path": endpoint_state,
            "max_state_age_sec": 120.0,
            "now": self.NOW,
            "pair_launch_path": launches["pair"],
            "pair_state_path": pair_state,
            "process_checker": self.process_checker,
            "series_launch_path": launches["series"],
            "series_state_path": series_state,
        }

    def process_checker(self, pid: int) -> dict:
        stage = auditor.STAGES[pid - 100]
        return {
            "command": f"python {stage}_observer.py",
            "live": True,
            "nice": 20,
            "pid": pid,
            "ppid": 1,
            "rss_kib": 10,
            "state": "S",
        }

    def mutate_state(self, path: Path, mutation) -> None:
        value = json.loads(path.read_text())
        mutation(value)
        self.write_json(path, value)

    def test_synchronized_chain_passes_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            result = auditor.audit_chain(**args)
            self.assertEqual(
                result["status"], "verified_synchronized_live_observer_chain"
            )
            self.assertEqual(result["chain"]["endpoint_capture_count"], 3)
            self.assertEqual(result["chain"]["series_pair_audit_count"], 3)
            self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_pair_lag_by_one_stage_is_explicitly_accepted(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            receipt = self.write_capture(Path(temporary), self.IDS[2])
            self.mutate_state(
                args["endpoint_state_path"],
                lambda value: value.update(
                    captures_completed=4,
                    last_capture_id=self.IDS[2],
                    last_capture_receipt=str(receipt.resolve()),
                    last_capture_receipt_sha256=self.hash(receipt),
                ),
            )
            result = auditor.audit_chain(**args)
            self.assertEqual(
                result["status"], "verified_live_observer_chain_with_pair_lag"
            )

    def test_series_lag_by_one_stage_is_explicitly_accepted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            receipt = self.write_capture(root, self.IDS[2])
            pair_audit = self.write_pair_audit(root, self.IDS[2], receipt)
            self.mutate_state(
                args["endpoint_state_path"],
                lambda value: value.update(
                    captures_completed=4,
                    last_capture_id=self.IDS[2],
                    last_capture_receipt=str(receipt.resolve()),
                    last_capture_receipt_sha256=self.hash(receipt),
                ),
            )
            self.mutate_state(
                args["pair_state_path"],
                lambda value: value.update(
                    audits_completed=2,
                    last_audit=str(pair_audit.resolve()),
                    last_audit_sha256=self.hash(pair_audit),
                    last_audited_capture_id=self.IDS[2],
                ),
            )
            result = auditor.audit_chain(**args)
            self.assertEqual(
                result["status"], "verified_live_observer_chain_with_series_lag"
            )

    def test_counter_gap_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.mutate_state(
                args["endpoint_state_path"],
                lambda value: value.update(captures_completed=5),
            )
            with self.assertRaisesRegex(ValueError, "counter_mismatch"):
                auditor.audit_chain(**args)

    def test_stale_state_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.mutate_state(
                args["pair_state_path"],
                lambda value: value.update(
                    updated_at="2026-07-24T06:00:00+00:00"
                ),
            )
            with self.assertRaisesRegex(ValueError, "state_contract_mismatch"):
                auditor.audit_chain(**args)

    def test_dead_process_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            args["process_checker"] = lambda pid: {"live": False, "pid": pid}
            with self.assertRaisesRegex(ValueError, "process_contract_mismatch"):
                auditor.audit_chain(**args)

    def test_launch_artifact_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            (root / "series_support.txt").write_text("changed\n")
            with self.assertRaisesRegex(ValueError, "artifact_hash_mismatch"):
                auditor.audit_chain(**args)

    def test_cross_stage_path_substitution_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.mutate_state(
                args["series_state_path"],
                lambda value: value["configuration"].update(
                    audit_companion_state="/wrong/state.json"
                ),
            )
            with self.assertRaisesRegex(ValueError, "path_binding_mismatch"):
                auditor.audit_chain(**args)

    def test_nonzero_state_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.mutate_state(
                args["endpoint_state_path"],
                lambda value: value.update(final_accepted_hours=1.0),
            )
            with self.assertRaisesRegex(ValueError, "not_zero"):
                auditor.audit_chain(**args)

    def test_downstream_capture_ahead_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.mutate_state(
                args["series_state_path"],
                lambda value: value.update(last_series_capture_id=self.IDS[2]),
            )
            with self.assertRaisesRegex(ValueError, "ahead_of_upstream"):
                auditor.audit_chain(**args)

    def test_atomic_writer_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "audit.json"
            auditor.write_json_atomic_create(output, {"value": 1})
            with self.assertRaises(FileExistsError):
                auditor.write_json_atomic_create(output, {"value": 2})
            self.assertEqual(json.loads(output.read_text()), {"value": 1})


if __name__ == "__main__":
    unittest.main()
