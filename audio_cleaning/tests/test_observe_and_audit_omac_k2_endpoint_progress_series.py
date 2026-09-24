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
    / "observe_and_audit_omac_k2_endpoint_progress_series.py"
)
SPEC = importlib.util.spec_from_file_location("series_companion", SCRIPT)
assert SPEC and SPEC.loader
companion = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(companion)


class EndpointProgressSeriesCompanionTests(unittest.TestCase):
    IDS = [
        "omac_k2_active_endpoint_capture_20260724T060000Z",
        "omac_k2_active_endpoint_capture_20260724T063000Z",
        "omac_k2_active_endpoint_capture_20260724T070000Z",
    ]

    def sha256(self, path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def artifact(self, path: Path) -> dict[str, str]:
        return {"path": str(path.resolve()), "sha256": self.sha256(path)}

    def suffix(self, capture_id: str) -> str:
        return capture_id.removeprefix(companion.CAPTURE_PREFIX)

    def write_audit(self, catalog: Path, capture_id: str) -> Path:
        path = catalog / f"{companion.AUDIT_PREFIX}{self.suffix(capture_id)}.json"
        path.write_text(json.dumps({"capture_id": capture_id}) + "\n")
        return path

    def write_series(
        self,
        path: Path,
        *,
        auditor: Path,
        audits: list[Path],
        captures: list[str],
        malformed: bool = False,
    ) -> None:
        pairs = [
            {
                "audit_path": str(audit.resolve()),
                "audit_sha256": self.sha256(audit),
                "current_capture_id": capture_id,
            }
            for audit, capture_id in zip(audits, captures[1:])
        ]
        artifacts = {"series_auditor_source": self.artifact(auditor)}
        artifacts.update(
            {
                f"pair_audit_{index:03d}": self.artifact(audit)
                for index, audit in enumerate(audits, 1)
            }
        )
        value = {
            "artifacts": artifacts,
            "audit_version": companion.SERIES_VERSION,
            "candidate_audio_hours": 0.0,
            "capture_chain": {
                "capture_count": len(captures),
                "last_capture_id": captures[-1],
                "pair_audit_count": len(audits),
                "source_observer_capture_counters_contiguous_from_one": True,
            },
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "operator_intervention_required_now": False,
            "pair_audits": pairs,
            "status": companion.SERIES_STATUS,
            "transfer_completion_verified": False,
        }
        if malformed:
            value["capture_chain"]["pair_audit_count"] = 99
        path.write_text(json.dumps(value) + "\n")

    def source_state(
        self,
        audit: Path,
        capture_id: str,
        *,
        status: str = companion.SOURCE_WAITING_STATUS,
        errors: int = 0,
    ) -> dict:
        return {
            "audit_errors_observed": errors,
            "audits_completed": 3,
            "candidate_audio_hours": 0.0,
            "companion_version": companion.SOURCE_COMPANION_VERSION,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "last_audit": str(audit.resolve()),
            "last_audit_sha256": self.sha256(audit),
            "last_audited_capture_id": capture_id,
            "operator_intervention_required_now": False,
            "polls_completed": 10,
            "status": status,
            "updated_at": "2026-07-24T07:01:00+00:00",
        }

    def rollover_state(self) -> dict:
        return {
            "audit_errors_observed": 0,
            "audits_completed": 3,
            "candidate_audio_hours": 0.0,
            "companion_version": companion.SOURCE_COMPANION_VERSION,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "operator_intervention_required_now": False,
            "polls_completed": 11,
            "status": companion.SOURCE_ROLLOVER_STATUS,
            "updated_at": "2026-07-24T07:02:00+00:00",
        }

    def fixtures(self, root: Path) -> tuple[argparse.Namespace, str, Path]:
        catalog = root / "catalog"
        catalog.mkdir()
        auditor = root / "series_auditor.py"
        auditor.write_text("# pinned series auditor\n")
        digest = self.sha256(auditor)
        seed_audit = self.write_audit(catalog, self.IDS[1])
        seed_series = catalog / f"{companion.SERIES_PREFIX}{self.suffix(self.IDS[1])}.json"
        self.write_series(
            seed_series,
            auditor=auditor,
            audits=[seed_audit],
            captures=self.IDS[:2],
        )
        current_audit = self.write_audit(catalog, self.IDS[2])
        source = root / "audit_companion.json"
        source.write_text(
            json.dumps(self.source_state(current_audit, self.IDS[2])) + "\n"
        )
        args = argparse.Namespace(
            audit_companion_state=source,
            catalog=catalog,
            max_wait_sec=5.0,
            poll_interval_sec=0.001,
            seed_series=seed_series,
            series_auditor=auditor,
            series_timeout_sec=1.0,
            state=root / "series_companion.json",
        )
        return args, digest, current_audit

    def fake_success_invoker(
        self, args: argparse.Namespace, *, malformed: bool = False
    ):
        def invoke(command: list[str], _timeout: float) -> dict:
            audits = [
                Path(command[index + 1])
                for index, item in enumerate(command)
                if item == "--audit"
            ]
            output = Path(command[command.index("--output") + 1])
            self.write_series(
                output,
                auditor=args.series_auditor,
                audits=audits,
                captures=self.IDS,
                malformed=malformed,
            )
            return {"returncode": 0, "stderr": "", "stdout": ""}

        return invoke

    def run_pinned(self, args, digest, invoker, sleeper) -> int:
        with mock.patch.object(companion, "SERIES_AUDITOR_SHA256", digest):
            return companion.run_companion(
                args, series_invoker=invoker, sleeper=sleeper
            )

    def test_new_pair_extends_series_then_stops_at_rollover(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest, _audit = self.fixtures(Path(temporary))

            def sleep(_seconds: float) -> None:
                args.audit_companion_state.write_text(
                    json.dumps(self.rollover_state()) + "\n"
                )

            code = self.run_pinned(
                args, digest, self.fake_success_invoker(args), sleep
            )
            self.assertEqual(code, 0)
            state = json.loads(args.state.read_text())
            self.assertEqual(state["status"], "source_rollover_observed")
            self.assertEqual(state["series_completed"], 1)
            self.assertEqual(state["series_errors_observed"], 0)
            self.assertEqual(state["last_pair_audit_count"], 2)
            self.assertEqual(state["last_series_capture_id"], self.IDS[2])
            self.assertEqual(state["final_accepted_hours"], 0.0)

    def test_same_capture_waits_without_invoking_series_auditor(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest, _audit = self.fixtures(Path(temporary))
            seed_audit = args.catalog / (
                f"{companion.AUDIT_PREFIX}{self.suffix(self.IDS[1])}.json"
            )
            args.audit_companion_state.write_text(
                json.dumps(self.source_state(seed_audit, self.IDS[1])) + "\n"
            )
            invoked = False

            def invoke(_command, _timeout):
                nonlocal invoked
                invoked = True
                return {}

            def sleep(_seconds):
                args.audit_companion_state.write_text(
                    json.dumps(self.rollover_state()) + "\n"
                )

            self.assertEqual(self.run_pinned(args, digest, invoke, sleep), 0)
            self.assertFalse(invoked)

    def test_series_auditor_failure_is_fatal_and_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest, _audit = self.fixtures(Path(temporary))
            code = self.run_pinned(
                args,
                digest,
                lambda _command, _timeout: {
                    "returncode": 2,
                    "stderr": "failed",
                    "stdout": "",
                },
                lambda _seconds: None,
            )
            self.assertEqual(code, 2)
            state = json.loads(args.state.read_text())
            self.assertEqual(state["series_errors_observed"], 1)
            self.assertEqual(state["final_accepted_hours"], 0.0)

    def test_malformed_extended_series_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest, _audit = self.fixtures(Path(temporary))
            code = self.run_pinned(
                args,
                digest,
                self.fake_success_invoker(args, malformed=True),
                lambda _seconds: None,
            )
            self.assertEqual(code, 2)
            self.assertIn(
                "series_chain_contract_mismatch",
                json.loads(args.state.read_text())["failure"],
            )

    def test_source_error_counter_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest, audit = self.fixtures(Path(temporary))
            args.audit_companion_state.write_text(
                json.dumps(self.source_state(audit, self.IDS[2], errors=1)) + "\n"
            )
            code = self.run_pinned(
                args, digest, self.fake_success_invoker(args), lambda _seconds: None
            )
            self.assertEqual(code, 2)

    def test_seed_series_artifact_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest, _audit = self.fixtures(Path(temporary))
            seed_audit = args.catalog / (
                f"{companion.AUDIT_PREFIX}{self.suffix(self.IDS[1])}.json"
            )
            seed_audit.write_text("changed\n")
            with mock.patch.object(companion, "SERIES_AUDITOR_SHA256", digest):
                with self.assertRaisesRegex(ValueError, "binding_mismatch"):
                    companion.run_companion(args)

    def test_series_auditor_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, _digest, _audit = self.fixtures(Path(temporary))
            with self.assertRaisesRegex(ValueError, "auditor_hash_mismatch"):
                companion.run_companion(args)

    def test_single_instance_lock_returns_73(self):
        with tempfile.TemporaryDirectory() as temporary:
            args, digest, _audit = self.fixtures(Path(temporary))
            lock_path = Path(f"{args.state}.lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with lock_path.open("a+") as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                with mock.patch.object(companion, "SERIES_AUDITOR_SHA256", digest):
                    self.assertEqual(companion.run_companion(args), 73)

    def test_capture_id_must_have_exact_utc_timestamp(self):
        with self.assertRaisesRegex(ValueError, "timestamp_invalid"):
            companion.capture_suffix(
                "omac_k2_active_endpoint_capture_20260724T0700Z"
            )


if __name__ == "__main__":
    unittest.main()
