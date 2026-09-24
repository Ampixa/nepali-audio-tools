import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "observe_and_capture_omac_manifest_normalized.py"
)
SPEC = importlib.util.spec_from_file_location(
    "observe_and_capture_omac_manifest_normalized", SCRIPT
)
assert SPEC is not None and SPEC.loader is not None
observer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(observer)


class ManifestNormalizedCaptureObserverTest(unittest.TestCase):
    def receipt(self) -> dict:
        return {
            "receipt_version": "omac_manifest_normalized_serialized_rollover_v1",
            "status": (
                "launched_normalized_manifest_same_version_receiver_with_"
                "guarded_downstream_chain"
            ),
            "controller_id": observer.CONTROLLER_ID,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def make_args(self, root: Path, runner: Path) -> argparse.Namespace:
        return argparse.Namespace(
            catalog=root / "catalog",
            state=root / "observer.json",
            runner_command=runner,
            omac_host="omac",
            omac_root="/Users/omac/nepali_tts_10000h",
            ssh_bin="ssh",
            omac_ssh_host_name="",
            omac_ssh_host_key_alias="",
            poll_interval_sec=0.001,
            max_wait_sec=5.0,
            ssh_timeout_sec=1.0,
            runner_timeout_sec=5.0,
        )

    def write_runner_receipt(self, command: list[str]) -> Path:
        capture_id = command[command.index("--capture-id") + 1]
        catalog = Path(command[command.index("--catalog") + 1])
        capture_dir = catalog / f"omac_job_liveness_{capture_id}"
        local_receipt = (
            catalog / f"omac_manifest_normalized_rollover_receipt_{capture_id}.json"
        )
        bundle_dir = catalog / f"omac_manifest_normalized_snapshot_bundle_{capture_id}"
        capture_dir.mkdir(parents=True)
        local_receipt.write_text("{}\n", encoding="utf-8")
        bundle_dir.mkdir(parents=True)
        runner_receipt = bundle_dir / "capture_runner_receipt.json"
        runner_receipt.write_text(
            json.dumps(
                {
                    "runner_version": observer.RUNNER_VERSION,
                    "status": "verified_post_rollover_snapshot_captured_and_audited",
                    "capture_id": capture_id,
                    "downstream_compute_started": False,
                    "checkpoint_promotion_authorized": False,
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        return runner_receipt

    def run_with_pinned_temp_runner(
        self,
        root: Path,
        receipt_probe,
        runner_invoker,
    ) -> tuple[int, argparse.Namespace]:
        runner = root / "runner.py"
        runner.write_text("# pinned test runner\n", encoding="utf-8")
        digest = hashlib.sha256(runner.read_bytes()).hexdigest()
        args = self.make_args(root, runner)
        with mock.patch.object(observer, "RUNNER_SHA256", digest):
            code = observer.run_observer(
                args,
                receipt_probe=receipt_probe,
                runner_invoker=runner_invoker,
            )
        return code, args

    def test_waits_across_absence_and_ssh_error_then_captures_once(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probes = iter(
                [
                    {
                        "kind": "absent",
                        "returncode": observer.RECEIPT_ABSENT_EXIT_CODE,
                        "stdout_tail": "",
                        "stderr_tail": "not found",
                    },
                    {
                        "kind": "ssh_error",
                        "returncode": 255,
                        "stdout_tail": "",
                        "stderr_tail": "connection reset",
                    },
                    {
                        "kind": "present",
                        "returncode": 0,
                        "stdout_tail": "{}",
                        "stderr_tail": "",
                        "receipt": self.receipt(),
                    },
                ]
            )
            invocations = []

            def invoke(command, _timeout, _controller):
                invocations.append(command)
                self.write_runner_receipt(command)
                return {
                    "returncode": 0,
                    "stdout_tail": "verified",
                    "stderr_tail": "",
                    "timed_out": False,
                }

            code, args = self.run_with_pinned_temp_runner(
                root, lambda _args, _path: next(probes), invoke
            )

            self.assertEqual(code, 0)
            self.assertEqual(len(invocations), 1)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "capture_succeeded")
            self.assertEqual(state["polls_completed"], 3)
            self.assertEqual(state["ssh_errors_observed"], 1)
            self.assertEqual(state["final_accepted_hours"], 0.0)

    def test_malformed_receipt_stops_without_running_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            invoked = False

            def invoke(_command, _timeout, _controller):
                nonlocal invoked
                invoked = True
                return {}

            def probe(_args, _path):
                raise ValueError("rollover receipt version mismatch")

            code, args = self.run_with_pinned_temp_runner(root, probe, invoke)

            self.assertEqual(code, 2)
            self.assertFalse(invoked)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "fatal_observer_failure")
            self.assertIn("version mismatch", state["failure"])

    def test_only_the_remote_absent_sentinel_is_treated_as_absence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runner = root / "runner.py"
            runner.write_text("# runner\n", encoding="utf-8")
            args = self.make_args(root, runner)
            remote_receipt = (
                observer.PurePosixPath(args.omac_root)
                / "checkpoints"
                / f"{observer.ROLLOVER_ID}.json"
            )
            results = [
                subprocess.CompletedProcess([], 1, "", "permission denied"),
                subprocess.CompletedProcess(
                    [], observer.RECEIPT_ABSENT_EXIT_CODE, "", ""
                ),
            ]
            with mock.patch.object(observer.subprocess, "run", side_effect=results):
                denied = observer.poll_remote_receipt(args, remote_receipt)
                absent = observer.poll_remote_receipt(args, remote_receipt)

            self.assertEqual(denied["kind"], "ssh_error")
            self.assertEqual(absent["kind"], "absent")

    def test_runner_hash_drift_before_launch_stops_without_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            invoked = False

            def invoke(_command, _timeout, _controller):
                nonlocal invoked
                invoked = True
                return {}

            def probe(args, _path):
                args.runner_command.write_text("# changed\n", encoding="utf-8")
                return {
                    "kind": "present",
                    "returncode": 0,
                    "stdout_tail": "{}",
                    "stderr_tail": "",
                    "receipt": self.receipt(),
                }

            code, args = self.run_with_pinned_temp_runner(root, probe, invoke)

            self.assertEqual(code, 2)
            self.assertFalse(invoked)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "fatal_observer_failure")
            self.assertIn("changed before execution", state["failure"])

    def test_existing_capture_output_stops_without_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixed = datetime(2026, 7, 24, 5, 0, 0, tzinfo=timezone.utc)
            capture_dir = root / "catalog" / "omac_job_liveness_20260724T050000Z"
            capture_dir.mkdir(parents=True)
            marker = capture_dir / "marker"
            marker.write_text("keep\n", encoding="utf-8")
            invoked = False

            def invoke(_command, _timeout, _controller):
                nonlocal invoked
                invoked = True
                return {}

            probe = lambda _args, _path: {
                "kind": "present",
                "returncode": 0,
                "stdout_tail": "{}",
                "stderr_tail": "",
                "receipt": self.receipt(),
            }
            with mock.patch.object(observer, "utc_now", return_value=fixed):
                code, args = self.run_with_pinned_temp_runner(
                    root, probe, invoke
                )

            self.assertEqual(code, 2)
            self.assertFalse(invoked)
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep\n")
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "fatal_observer_failure")
            self.assertIn("already exists", state["failure"])

    def test_failed_runner_is_not_retried_on_resume(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probe = lambda _args, _path: {
                "kind": "present",
                "returncode": 0,
                "stdout_tail": "{}",
                "stderr_tail": "",
                "receipt": self.receipt(),
            }
            invocations = 0

            def invoke(_command, _timeout, _controller):
                nonlocal invocations
                invocations += 1
                return {
                    "returncode": 7,
                    "stdout_tail": "",
                    "stderr_tail": "runner failed",
                    "timed_out": False,
                }

            code, args = self.run_with_pinned_temp_runner(root, probe, invoke)
            self.assertEqual(code, 7)

            runner = args.runner_command
            digest = hashlib.sha256(runner.read_bytes()).hexdigest()
            with mock.patch.object(observer, "RUNNER_SHA256", digest):
                second_code = observer.run_observer(
                    args,
                    receipt_probe=probe,
                    runner_invoker=invoke,
                )

            self.assertEqual(second_code, 7)
            self.assertEqual(invocations, 1)
            state = json.loads(args.state.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "fatal_runner_failure")

    def test_successful_state_is_idempotently_verified_on_resume(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            probe = lambda _args, _path: {
                "kind": "present",
                "returncode": 0,
                "stdout_tail": "{}",
                "stderr_tail": "",
                "receipt": self.receipt(),
            }
            invocations = 0

            def invoke(command, _timeout, _controller):
                nonlocal invocations
                invocations += 1
                self.write_runner_receipt(command)
                return {
                    "returncode": 0,
                    "stdout_tail": "",
                    "stderr_tail": "",
                    "timed_out": False,
                }

            code, args = self.run_with_pinned_temp_runner(root, probe, invoke)
            self.assertEqual(code, 0)
            runner = args.runner_command
            digest = hashlib.sha256(runner.read_bytes()).hexdigest()
            with mock.patch.object(observer, "RUNNER_SHA256", digest):
                second_code = observer.run_observer(
                    args,
                    receipt_probe=probe,
                    runner_invoker=invoke,
                )

            self.assertEqual(second_code, 0)
            self.assertEqual(invocations, 1)


if __name__ == "__main__":
    unittest.main()
