from __future__ import annotations

import argparse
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
    / "observe_and_audit_omac_k2_endpoint_observer_chain.py"
)
SPEC = importlib.util.spec_from_file_location("observer_chain_companion", SCRIPT)
assert SPEC and SPEC.loader
companion = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(companion)


class EndpointObserverChainCompanionTests(unittest.TestCase):
    IDS = (
        "omac_k2_active_endpoint_capture_20260724T060000Z",
        "omac_k2_active_endpoint_capture_20260724T063000Z",
        "omac_k2_active_endpoint_capture_20260724T070000Z",
    )

    def hash(self, path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def write_json(self, path: Path, value: dict) -> None:
        path.write_text(json.dumps(value) + "\n", encoding="utf-8")

    def state_common(self, stage: str) -> dict:
        version_field = "observer_version" if stage == "endpoint" else "companion_version"
        return {
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "status": companion.WAITING_STATUSES[stage],
            version_field: companion.VERSIONS[stage],
        }

    def fixtures(self, root: Path) -> argparse.Namespace:
        catalog = root / "catalog"
        catalog.mkdir()
        endpoint_state = root / "endpoint.json"
        pair_state = root / "pair.json"
        series_state = root / "series.json"
        endpoint = self.state_common("endpoint")
        endpoint.update(captures_completed=3, last_capture_id=self.IDS[1])
        pair = self.state_common("pair")
        pair.update(audits_completed=1, last_audited_capture_id=self.IDS[1])
        series = self.state_common("series")
        series.update(
            series_completed=1,
            last_pair_audit_count=3,
            last_series_capture_id=self.IDS[1],
        )
        self.write_json(endpoint_state, endpoint)
        self.write_json(pair_state, pair)
        self.write_json(series_state, series)
        paths = {}
        for name in ("auditor", "endpoint_launch", "pair_launch", "series_launch"):
            path = root / f"{name}.py"
            path.write_text(f"# {name}\n", encoding="utf-8")
            paths[name] = path
        return argparse.Namespace(
            auditor=paths["auditor"],
            auditor_timeout_sec=10.0,
            catalog=catalog,
            endpoint_launch=paths["endpoint_launch"],
            endpoint_state=endpoint_state,
            max_state_age_sec=180.0,
            max_wait_sec=3600.0,
            pair_launch=paths["pair_launch"],
            pair_state=pair_state,
            poll_interval_sec=1.0,
            series_launch=paths["series_launch"],
            series_state=series_state,
            state=root / "companion_state.json",
        )

    def position(self, endpoint: str, pair: str, series: str) -> dict:
        return {
            "endpoint_capture_id": endpoint,
            "pair_capture_id": pair,
            "series_capture_id": series,
        }

    def make_audit(
        self,
        output: Path,
        args: argparse.Namespace,
        position: dict,
    ) -> None:
        self.write_json(
            output,
            {
                "artifacts": {
                    "auditor_source": {
                        "path": str(args.auditor.resolve()),
                        "sha256": self.hash(args.auditor),
                    }
                },
                "audit_version": companion.AUDIT_VERSION,
                "candidate_audio_hours": 0.0,
                "chain": {
                    field: position[field]
                    for field in (
                        "endpoint_capture_count",
                        "endpoint_capture_id",
                        "pair_audits_completed",
                        "pair_capture_id",
                        "series_completed",
                        "series_pair_audit_count",
                        "series_capture_id",
                    )
                },
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "operator_intervention_required_now": False,
                "state_snapshots": {
                    "endpoint": {"path": str(args.endpoint_state.resolve())},
                    "pair": {"path": str(args.pair_state.resolve())},
                    "series": {"path": str(args.series_state.resolve())},
                },
                "status": position["expected_status"],
                "transfer_completion_verified": False,
            },
        )

    def fake_invoker(self, args: argparse.Namespace):
        def invoke(command: list[str], timeout: float) -> dict:
            self.assertEqual(timeout, args.auditor_timeout_sec)
            output = Path(command[command.index("--output") + 1])
            self.make_audit(output, args, companion.observe_position(args))
            return {"returncode": 0, "stderr": "", "stdout": "ok"}

        return invoke

    def interrupt(self, _: float) -> None:
        raise KeyboardInterrupt

    def mutate(self, path: Path, **changes) -> None:
        value = json.loads(path.read_text(encoding="utf-8"))
        value.update(changes)
        self.write_json(path, value)

    def test_classifies_synchronized_position(self):
        status = companion.classify_position(
            self.position(self.IDS[1], self.IDS[1], self.IDS[1])
        )
        self.assertEqual(status, "verified_synchronized_live_observer_chain")

    def test_classifies_pair_lag_position(self):
        status = companion.classify_position(
            self.position(self.IDS[2], self.IDS[1], self.IDS[1])
        )
        self.assertEqual(status, "verified_live_observer_chain_with_pair_lag")

    def test_classifies_series_lag_position(self):
        status = companion.classify_position(
            self.position(self.IDS[2], self.IDS[2], self.IDS[1])
        )
        self.assertEqual(status, "verified_live_observer_chain_with_series_lag")

    def test_rejects_gap_exceeding_one_stage(self):
        with self.assertRaisesRegex(ValueError, "gap_exceeds_one_stage"):
            companion.classify_position(
                self.position(self.IDS[2], self.IDS[1], self.IDS[0])
            )

    def test_observe_position_detects_rollover(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.mutate(
                args.endpoint_state,
                status=companion.ROLLOVER_STATUSES["endpoint"],
            )
            observed = companion.observe_position(args)
            self.assertTrue(observed["rollover"])
            self.assertEqual(observed["rollover_stages"], ["endpoint"])

    def test_initial_position_is_audited_and_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            auditor_hash = self.hash(args.auditor)
            with mock.patch.object(companion, "CHAIN_AUDITOR_SHA256", auditor_hash):
                result = companion.run_companion(
                    args,
                    auditor_invoker=self.fake_invoker(args),
                    sleeper=self.interrupt,
                )
            self.assertEqual(result, 130)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["audits_completed"], 1)
            self.assertEqual(state["transition_counts"]["synchronized"], 1)
            self.assertEqual(state["audit_errors_observed"], 0)
            self.assertEqual(state["final_accepted_hours"], 0.0)
            self.assertTrue(Path(state["last_audit"]).is_file())

    def test_existing_immutable_audit_is_recovered_without_reinvocation(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            position = companion.observe_position(args)
            suffix = companion.capture_suffix(position["endpoint_capture_id"])
            output = (
                args.catalog
                / f"omac_k2_endpoint_observer_chain_automatic_{suffix}_synchronized.json"
            )
            self.make_audit(output, args, position)

            def unexpected_invocation(command: list[str], timeout: float) -> dict:
                raise AssertionError((command, timeout))

            with mock.patch.object(
                companion, "CHAIN_AUDITOR_SHA256", self.hash(args.auditor)
            ):
                result = companion.run_companion(
                    args,
                    auditor_invoker=unexpected_invocation,
                    sleeper=self.interrupt,
                )
            self.assertEqual(result, 130)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["audits_completed"], 1)
            self.assertEqual(state["last_audit_sha256"], self.hash(output))

    def test_rollover_exits_without_invoking_auditor(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.mutate(
                args.endpoint_state,
                status=companion.ROLLOVER_STATUSES["endpoint"],
            )

            def unexpected_invocation(command: list[str], timeout: float) -> dict:
                raise AssertionError((command, timeout))

            with mock.patch.object(
                companion, "CHAIN_AUDITOR_SHA256", self.hash(args.auditor)
            ):
                result = companion.run_companion(
                    args, auditor_invoker=unexpected_invocation
                )
            self.assertEqual(result, 0)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "source_rollover_observed")
            self.assertEqual(state["audits_completed"], 0)

    def test_changed_configuration_is_rejected_on_resume(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            auditor_hash = self.hash(args.auditor)
            with mock.patch.object(companion, "CHAIN_AUDITOR_SHA256", auditor_hash):
                companion.run_companion(
                    args,
                    auditor_invoker=self.fake_invoker(args),
                    sleeper=self.interrupt,
                )
                args.poll_interval_sec = 2.0
                with self.assertRaisesRegex(ValueError, "state_contract_mismatch"):
                    companion.run_companion(
                        args,
                        auditor_invoker=self.fake_invoker(args),
                        sleeper=self.interrupt,
                    )

    def test_auditor_hash_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            with self.assertRaisesRegex(ValueError, "auditor_hash_mismatch"):
                companion.run_companion(args)

    def test_tampered_audit_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            position = companion.observe_position(args)
            output = args.catalog / "audit.json"
            self.make_audit(output, args, position)
            self.mutate(output, final_accepted_hours=1.0)
            with self.assertRaisesRegex(ValueError, "final_accepted_hours_not_zero"):
                companion.validate_audit(
                    output, args, position, self.hash(args.auditor)
                )


if __name__ == "__main__":
    unittest.main()
