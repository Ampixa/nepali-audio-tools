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
    / "observe_omac_k2_active_endpoint_progress.py"
)
SPEC = importlib.util.spec_from_file_location("endpoint_observer", SCRIPT)
assert SPEC and SPEC.loader
endpoint_observer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(endpoint_observer)


class ActiveEndpointProgressObserverTests(unittest.TestCase):
    def make_args(self, root: Path, capturer: Path) -> argparse.Namespace:
        return argparse.Namespace(
            catalog=root / "catalog",
            state=root / "observer.json",
            capturer=capturer,
            omac_host="omac",
            k2_host="k2",
            ssh_bin="ssh",
            ssh_timeout_sec=1.0,
            remote_rollover_receipt=(
                "/Users/omac/nepali_tts_10000h/checkpoints/"
                f"{endpoint_observer.ROLLOVER_ID}.json"
            ),
            poll_interval_sec=0.001,
            initial_delay_sec=0.0,
            capture_interval_sec=1.0,
            capture_retry_sec=0.001,
            capture_timeout_sec=1.0,
            max_wait_sec=5.0,
            max_cross_host_skew_sec=15.0,
            max_capture_attempts=2,
            capture_probe_retry_delay_sec=0.0,
            omac_transfer_pid=20,
            omac_receiver_parent_pid=30,
            omac_ssh_client_pid=31,
            omac_receiver_child_pid=32,
            k2_sender_parent_pid=39,
            k2_sender_pid=40,
            destination_root="/destination",
            source_root="/source",
        )

    def rollover_receipt(self) -> dict:
        return {
            "receipt_version": "omac_manifest_normalized_serialized_rollover_v1",
            "status": (
                "launched_normalized_manifest_same_version_receiver_with_"
                "guarded_downstream_chain"
            ),
            "controller_id": endpoint_observer.ROLLOVER_CONTROLLER_ID,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def absent_probe(self) -> dict:
        return {
            "kind": "absent",
            "returncode": endpoint_observer.RECEIPT_ABSENT_EXIT_CODE,
            "stdout_tail": "",
            "stderr_tail": "",
        }

    def present_probe(self) -> dict:
        return {
            "kind": "present",
            "returncode": 0,
            "stdout_tail": "{}",
            "stderr_tail": "",
            "receipt": self.rollover_receipt(),
        }

    def write_capture(self, command: list[str]) -> None:
        output_dir = Path(command[command.index("--output-dir") + 1])
        capture_id = command[command.index("--capture-id") + 1]
        output_dir.mkdir(parents=True)
        omac = output_dir / "omac_receiver_endpoint.json"
        k2 = output_dir / "k2_sender_endpoint.json"
        omac.write_text("{}\n", encoding="utf-8")
        k2.write_text("{}\n", encoding="utf-8")
        receipt = {
            "artifacts": {
                "omac_receiver_endpoint": {
                    "path": str(omac.resolve()),
                    "sha256": hashlib.sha256(omac.read_bytes()).hexdigest(),
                },
                "k2_sender_endpoint": {
                    "path": str(k2.resolve()),
                    "sha256": hashlib.sha256(k2.read_bytes()).hexdigest(),
                },
            },
            "candidate_audio_hours": 0.0,
            "capture_attempt": 1,
            "capture_id": capture_id,
            "capture_version": endpoint_observer.CAPTURE_VERSION,
            "captured_at": "2026-07-24T06:00:00+00:00",
            "counted_hours": 0.0,
            "endpoint_binding": {
                "destination_audio_hex_prefix": "ad0",
                "source_audio_hex_prefix": "ad0",
            },
            "final_accepted_hours": 0.0,
            "status": "captured_live_cross_endpoint_binding",
            "transfer_completion_verified": False,
        }
        (output_dir / "capture_receipt.json").write_text(
            json.dumps(receipt) + "\n", encoding="utf-8"
        )

    def run_with_pinned_capturer(
        self, root: Path, receipt_probe, capture_invoker
    ) -> tuple[int, argparse.Namespace]:
        capturer = root / "capturer.py"
        capturer.write_text("# pinned capturer\n", encoding="utf-8")
        digest = hashlib.sha256(capturer.read_bytes()).hexdigest()
        args = self.make_args(root, capturer)
        with mock.patch.object(endpoint_observer, "CAPTURER_SHA256", digest):
            code = endpoint_observer.run_observer(
                args,
                receipt_probe=receipt_probe,
                capture_invoker=capture_invoker,
                sleeper=lambda _seconds: None,
            )
        return code, args

    def test_captures_once_then_stops_at_rollover(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probes = iter([self.absent_probe(), self.present_probe()])
            invocations = []

            def invoke(command, _timeout):
                invocations.append(command)
                self.write_capture(command)
                return {"returncode": 0, "stdout_tail": "", "stderr_tail": ""}

            code, args = self.run_with_pinned_capturer(
                root, lambda _args, _path: next(probes), invoke
            )
            self.assertEqual(code, 0)
            self.assertEqual(len(invocations), 1)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "rollover_receipt_observed")
            self.assertEqual(state["captures_completed"], 1)
            self.assertEqual(state["last_source_audio_hex_prefix"], "ad0")
            self.assertEqual(state["final_accepted_hours"], 0.0)

    def test_rollover_before_interval_skips_capture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            invoked = False

            def invoke(_command, _timeout):
                nonlocal invoked
                invoked = True
                return {}

            code, args = self.run_with_pinned_capturer(
                root, lambda _args, _path: self.present_probe(), invoke
            )
            self.assertEqual(code, 0)
            self.assertFalse(invoked)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["captures_completed"], 0)

    def test_capture_error_is_recorded_without_counting_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probes = iter([self.absent_probe(), self.present_probe()])

            def invoke(_command, _timeout):
                return {
                    "returncode": 7,
                    "stdout_tail": "",
                    "stderr_tail": "between files",
                }

            code, args = self.run_with_pinned_capturer(
                root, lambda _args, _path: next(probes), invoke
            )
            self.assertEqual(code, 0)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["capture_errors_observed"], 1)
            self.assertEqual(state["captures_completed"], 0)
            self.assertEqual(state["final_accepted_hours"], 0.0)

    def test_malformed_rollover_receipt_is_fatal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def probe(_args, _path):
                raise ValueError("rollover_receipt_contract_mismatch")

            code, args = self.run_with_pinned_capturer(
                root, probe, lambda _command, _timeout: {}
            )
            self.assertEqual(code, 2)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "fatal_observer_failure")

    def test_capturer_hash_drift_is_recorded_as_capture_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probes = iter([self.absent_probe(), self.present_probe()])

            def probe(args, _path):
                result = next(probes)
                if result["kind"] == "absent":
                    args.capturer.write_text("# changed\n", encoding="utf-8")
                return result

            code, args = self.run_with_pinned_capturer(
                root, probe, lambda _command, _timeout: {}
            )
            self.assertEqual(code, 0)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["capture_errors_observed"], 1)
            self.assertIn("changed", state["last_capture_error"])

    def test_capture_receipt_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "capture"
            command = [
                "python",
                "capturer",
                "--output-dir",
                str(output_dir),
                "--capture-id",
                "capture",
            ]
            self.write_capture(command)
            receipt_path = output_dir / "capture_receipt.json"
            (output_dir / "k2_sender_endpoint.json").write_text(
                "changed\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "artifact_hash_mismatch"):
                endpoint_observer.validate_capture_receipt(
                    receipt_path, "capture", output_dir
                )

    def test_capture_command_carries_exact_process_identities(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            capturer = root / "capturer.py"
            capturer.write_text("# capturer\n", encoding="utf-8")
            args = self.make_args(root, capturer)
            command = endpoint_observer.build_capture_command(
                args, "capture", root / "catalog" / "capture"
            )
            self.assertEqual(
                command[command.index("--omac-receiver-parent-pid") + 1], "30"
            )
            self.assertEqual(command[command.index("--k2-sender-pid") + 1], "40")
            self.assertNotIn(".ssh", " ".join(command))


if __name__ == "__main__":
    unittest.main()
