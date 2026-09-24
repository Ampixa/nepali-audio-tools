from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "observe_and_audit_omac_k2_endpoint_progress.py"
)
SPEC = importlib.util.spec_from_file_location("endpoint_audit_companion", SCRIPT)
assert SPEC and SPEC.loader
companion = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(companion)


class EndpointAuditCompanionTests(unittest.TestCase):
    PRIOR_ID = "omac_k2_active_endpoint_capture_20260724T053000Z"
    SEED_ID = "omac_k2_active_endpoint_capture_20260724T060000Z"
    CURRENT_ID = "omac_k2_active_endpoint_capture_20260724T063000Z"

    def artifact(self, path: Path) -> dict[str, str]:
        return {
            "path": str(path.resolve()),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }

    def write_capture(self, catalog: Path, capture_id: str) -> Path:
        capture = catalog / capture_id
        capture.mkdir()
        (capture / "omac_receiver_endpoint.json").write_text(
            json.dumps({"capture": capture_id, "side": "omac"}) + "\n",
            encoding="utf-8",
        )
        (capture / "k2_sender_endpoint.json").write_text(
            json.dumps({"capture": capture_id, "side": "k2"}) + "\n",
            encoding="utf-8",
        )
        (capture / "capture_receipt.json").write_text(
            json.dumps({"capture_id": capture_id}) + "\n", encoding="utf-8"
        )
        return capture

    def write_audit(
        self,
        path: Path,
        *,
        auditor: Path,
        manifest: Path,
        heartbeat: Path,
        catalog: Path,
        prior_capture_id: str,
        current_capture_id: str,
        malformed: bool = False,
    ) -> None:
        prior = catalog / prior_capture_id
        current = catalog / current_capture_id
        artifacts = {
            "auditor_source": self.artifact(auditor),
            "current_k2_sender_endpoint": self.artifact(
                current / "k2_sender_endpoint.json"
            ),
            "current_omac_receiver_endpoint": self.artifact(
                current / "omac_receiver_endpoint.json"
            ),
            "current_receipt": self.artifact(current / "capture_receipt.json"),
            "manifest": self.artifact(manifest),
            "observer_heartbeat": self.artifact(heartbeat),
            "prior_k2_sender_endpoint": self.artifact(
                prior / "k2_sender_endpoint.json"
            ),
            "prior_omac_receiver_endpoint": self.artifact(
                prior / "omac_receiver_endpoint.json"
            ),
            "prior_receipt": self.artifact(prior / "capture_receipt.json"),
        }
        if malformed:
            artifacts.pop("manifest")
        value = {
            "artifacts": artifacts,
            "audit_version": companion.AUDIT_VERSION,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "current_capture": {
                "capture_id": current_capture_id,
                "receipt_sha256": self.artifact(
                    current / "capture_receipt.json"
                )["sha256"],
            },
            "final_accepted_hours": 0.0,
            "generated_at": "2026-07-24T06:31:00+00:00",
            "prior_capture": {
                "capture_id": prior_capture_id,
                "receipt_sha256": self.artifact(prior / "capture_receipt.json")[
                    "sha256"
                ],
            },
            "status": "validated_same_process_endpoint_change",
            "transfer_completion_verified": False,
        }
        path.write_text(json.dumps(value) + "\n", encoding="utf-8")

    def source_state(
        self,
        catalog: Path,
        capture_id: str,
        *,
        status: str = "waiting_for_capture_interval_or_rollover",
        capture_errors: int = 0,
    ) -> dict:
        receipt = catalog / capture_id / "capture_receipt.json"
        return {
            "candidate_audio_hours": 0.0,
            "capture_errors_observed": capture_errors,
            "captures_completed": 2,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "last_capture_id": capture_id,
            "last_capture_receipt": str(receipt.resolve()),
            "last_capture_receipt_sha256": hashlib.sha256(
                receipt.read_bytes()
            ).hexdigest(),
            "observer_version": companion.SOURCE_OBSERVER_VERSION,
            "operator_intervention_required_now": False,
            "polls_completed": 10,
            "ssh_errors_observed": 0,
            "status": status,
            "updated_at": "2026-07-24T06:30:00+00:00",
        }

    def rollover_state(self) -> dict:
        return {
            "candidate_audio_hours": 0.0,
            "capture_errors_observed": 0,
            "captures_completed": 2,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "observer_version": companion.SOURCE_OBSERVER_VERSION,
            "operator_intervention_required_now": False,
            "polls_completed": 11,
            "ssh_errors_observed": 0,
            "status": companion.ROLLOVER_SOURCE_STATUS,
            "updated_at": "2026-07-24T06:32:00+00:00",
        }

    def fixtures(self, root: Path) -> tuple[argparse.Namespace, str]:
        catalog = root / "catalog"
        catalog.mkdir()
        auditor = root / "auditor.py"
        auditor.write_text("# pinned auditor\n", encoding="utf-8")
        auditor_hash = hashlib.sha256(auditor.read_bytes()).hexdigest()
        manifest = root / "manifest.txt"
        manifest.write_text("member/\n", encoding="utf-8")
        self.write_capture(catalog, self.PRIOR_ID)
        self.write_capture(catalog, self.SEED_ID)
        self.write_capture(catalog, self.CURRENT_ID)
        seed_heartbeat = root / "seed_heartbeat.json"
        seed_heartbeat.write_text("{}\n", encoding="utf-8")
        seed_audit = root / "seed_audit.json"
        self.write_audit(
            seed_audit,
            auditor=auditor,
            manifest=manifest,
            heartbeat=seed_heartbeat,
            catalog=catalog,
            prior_capture_id=self.PRIOR_ID,
            current_capture_id=self.SEED_ID,
        )
        source = root / "source_observer.json"
        source.write_text(
            json.dumps(self.source_state(catalog, self.CURRENT_ID)) + "\n",
            encoding="utf-8",
        )
        args = argparse.Namespace(
            audit_timeout_sec=1.0,
            auditor=auditor,
            catalog=catalog,
            endpoint_observer_state=source,
            manifest=manifest,
            max_wait_sec=5.0,
            poll_interval_sec=0.001,
            seed_audit=seed_audit,
            seed_capture_id=self.SEED_ID,
            source_root="/source",
            state=root / "companion.json",
        )
        return args, auditor_hash

    def fake_success_invoker(
        self, args: argparse.Namespace, *, malformed: bool = False
    ):
        def invoke(command: list[str], _timeout: float) -> dict:
            def argument(name: str) -> str:
                return command[command.index(name) + 1]

            self.write_audit(
                Path(argument("--output")),
                auditor=args.auditor,
                manifest=args.manifest,
                heartbeat=Path(argument("--observer-heartbeat")),
                catalog=args.catalog,
                prior_capture_id=Path(argument("--prior-capture-dir")).name,
                current_capture_id=Path(argument("--current-capture-dir")).name,
                malformed=malformed,
            )
            return {"returncode": 0, "stderr": "", "stdout": ""}

        return invoke

    def run_pinned(
        self,
        args: argparse.Namespace,
        auditor_hash: str,
        invoker,
        sleeper,
    ) -> int:
        with mock.patch.object(companion, "AUDITOR_SHA256", auditor_hash):
            return companion.run_companion(
                args, audit_invoker=invoker, sleeper=sleeper
            )

    def test_new_capture_is_snapshotted_audited_then_stops_at_rollover(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            initial_source = args.endpoint_observer_state.read_bytes()

            def sleep(_seconds: float) -> None:
                args.endpoint_observer_state.write_text(
                    json.dumps(self.rollover_state()) + "\n", encoding="utf-8"
                )

            code = self.run_pinned(
                args, digest, self.fake_success_invoker(args), sleep
            )
            self.assertEqual(code, 0)
            state = json.loads(args.state.read_text())
            self.assertEqual(state["status"], "source_rollover_observed")
            self.assertEqual(state["audits_completed"], 1)
            self.assertEqual(state["audit_errors_observed"], 0)
            self.assertEqual(state["last_audited_capture_id"], self.CURRENT_ID)
            heartbeat = Path(state["last_observer_heartbeat"])
            self.assertEqual(heartbeat.read_bytes(), initial_source)
            self.assertEqual(state["final_accepted_hours"], 0.0)

    def test_same_capture_waits_without_invoking_auditor(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            args.endpoint_observer_state.write_text(
                json.dumps(self.source_state(args.catalog, self.SEED_ID)) + "\n"
            )
            invoked = False

            def invoke(_command, _timeout):
                nonlocal invoked
                invoked = True
                return {}

            def sleep(_seconds: float) -> None:
                args.endpoint_observer_state.write_text(
                    json.dumps(self.rollover_state()) + "\n"
                )

            code = self.run_pinned(args, digest, invoke, sleep)
            self.assertEqual(code, 0)
            self.assertFalse(invoked)
            state = json.loads(args.state.read_text())
            self.assertEqual(state["audits_completed"], 0)

    def test_auditor_failure_is_fatal_and_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            code = self.run_pinned(
                args,
                digest,
                lambda _command, _timeout: {
                    "returncode": 2,
                    "stderr": "bad capture",
                    "stdout": "",
                },
                lambda _seconds: None,
            )
            self.assertEqual(code, 2)
            state = json.loads(args.state.read_text())
            self.assertEqual(state["status"], "fatal_audit_companion_failure")
            self.assertEqual(state["audit_errors_observed"], 1)
            self.assertEqual(state["final_accepted_hours"], 0.0)

    def test_malformed_audit_artifact_set_is_fatal(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            code = self.run_pinned(
                args,
                digest,
                self.fake_success_invoker(args, malformed=True),
                lambda _seconds: None,
            )
            self.assertEqual(code, 2)
            state = json.loads(args.state.read_text())
            self.assertIn("artifact_set_mismatch", state["failure"])

    def test_source_error_counter_is_fatal(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            args.endpoint_observer_state.write_text(
                json.dumps(
                    self.source_state(
                        args.catalog, self.CURRENT_ID, capture_errors=1
                    )
                )
                + "\n"
            )
            code = self.run_pinned(
                args, digest, lambda _command, _timeout: {}, lambda _seconds: None
            )
            self.assertEqual(code, 2)
            state = json.loads(args.state.read_text())
            self.assertIn("error_counter_nonzero", state["failure"])

    def test_unsupported_source_status_is_fatal(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            args.endpoint_observer_state.write_text(
                json.dumps(
                    self.source_state(
                        args.catalog,
                        self.CURRENT_ID,
                        status="fatal_observer_failure",
                    )
                )
                + "\n"
            )
            code = self.run_pinned(
                args, digest, lambda _command, _timeout: {}, lambda _seconds: None
            )
            self.assertEqual(code, 2)
            state = json.loads(args.state.read_text())
            self.assertIn("status_not_auditable", state["failure"])

    def test_auditor_hash_drift_is_rejected_before_state_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, _digest = self.fixtures(Path(temporary))
            with self.assertRaisesRegex(ValueError, "auditor_hash_mismatch"):
                companion.run_companion(args)
            self.assertFalse(args.state.exists())

    def test_tampered_seed_artifact_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            (args.catalog / self.SEED_ID / "k2_sender_endpoint.json").write_text(
                "changed\n"
            )
            with mock.patch.object(companion, "AUDITOR_SHA256", digest):
                with self.assertRaisesRegex(ValueError, "artifact_hash_mismatch"):
                    companion.run_companion(args)

    def test_single_instance_lock_returns_73(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest = self.fixtures(Path(temporary))
            lock_path = Path(f"{args.state}.lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with lock_path.open("a+") as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                with mock.patch.object(companion, "AUDITOR_SHA256", digest):
                    code = companion.run_companion(args)
            self.assertEqual(code, 73)

    def test_atomic_snapshot_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "snapshot.json"
            companion.write_bytes_atomic_create(path, b"one\n")
            with self.assertRaises(FileExistsError):
                companion.write_bytes_atomic_create(path, b"two\n")
            self.assertEqual(path.read_bytes(), b"one\n")

    def test_capture_id_must_have_exact_utc_timestamp(self):
        with self.assertRaisesRegex(ValueError, "timestamp_invalid"):
            companion.capture_suffix(
                "omac_k2_active_endpoint_capture_20260724T0630Z"
            )


if __name__ == "__main__":
    unittest.main()
