from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


FOLLOWER = Path(__file__).parents[1] / "scripts" / "follow_omac_liveness_watch.py"
WATCH_CONFIG_SHA = "c" * 64


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FollowOmacLivenessWatchTests(unittest.TestCase):
    @staticmethod
    def cleanup_process(process: subprocess.Popen[str]) -> None:
        if process.poll() is None:
            process.kill()
        process.communicate()

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.before = self.root / "before.json"
        self.before.write_text('{"before":true}\n', encoding="utf-8")
        capture = self.root / "omac_job_liveness_20260722T020000Z"
        capture.mkdir()
        self.after = capture / "snapshot.json"
        self.after.write_text(
            json.dumps(
                {
                    "snapshot_version": "remote_job_liveness_snapshot_v1",
                    "status": "captured_read_only_job_liveness",
                    "captured_at": "2026-07-22T02:00:00+00:00",
                    "host": "omacs-test.local",
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self.watch_state = self.root / "watch.json"
        self.follower_state = self.root / "follower.json"
        self.output = self.root / "classification.json"
        self.classifier_pid = self.root / "classifier.pid"
        self.fake_classifier = self.root / "fake-classifier.py"
        self.fake_classifier.write_text(
            """#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--before-snapshot", type=Path, required=True)
parser.add_argument("--after-snapshot", type=Path, required=True)
parser.add_argument("--expected-controller-id", required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
mode = os.environ.get("FAKE_CLASSIFIER_MODE", "success")
if mode == "hang":
    Path(os.environ["FAKE_CLASSIFIER_PID"]).write_text(str(os.getpid()))
    while True:
        time.sleep(1)
if mode == "fail":
    raise SystemExit(9)
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
value = {
    "classification_version": "remote_job_liveness_transition_classification_v1",
    "status": "classified_transition_candidate_strict_audit_required",
    "before_snapshot": str(args.before_snapshot.resolve()),
    "before_snapshot_sha256": sha(args.before_snapshot),
    "after_snapshot": str(args.after_snapshot.resolve()),
    "after_snapshot_sha256": sha(args.after_snapshot),
    "transition_kind": "same_worker_attempt_progress",
    "recommended_auditor": "audit_remote_job_liveness_progress.py",
    "strict_audit_required": True,
    "checkpoint_promotion_authorized": mode == "promotion",
    "candidate_audio_hours": 0.0,
    "counted_hours": 0.0,
    "final_accepted_hours": 1.0 if mode == "nonzero" else 0.0,
}
args.output.write_text(json.dumps(value) + "\\n")
""",
            encoding="utf-8",
        )
        self.fake_classifier.chmod(0o755)
        self.write_watch("capture_succeeded")

    def write_watch(self, status: str, **changes) -> None:
        value = {
            "watch_version": "omac_job_liveness_watch_v1",
            "status": status,
            "configuration_sha256": WATCH_CONFIG_SHA,
            "attempts_completed": 1,
            "updated_at": "2026-07-22T02:00:01+00:00",
            "last_exit_code": None,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        if status == "capture_succeeded":
            value["snapshot"] = {"path": str(self.after), "sha256": sha256(self.after)}
        value.update(changes)
        temporary = self.watch_state.with_suffix(".tmp")
        temporary.write_text(json.dumps(value) + "\n", encoding="utf-8")
        temporary.replace(self.watch_state)

    def environment(self, **changes: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "FAKE_CLASSIFIER_MODE": "success",
                "FAKE_CLASSIFIER_PID": str(self.classifier_pid),
            }
        )
        environment.update(changes)
        return environment

    def command(
        self,
        *,
        poll: float = 0.02,
        max_wait: float = 2,
        classifier_timeout: float = 2,
    ) -> list[str]:
        return [
            sys.executable,
            str(FOLLOWER),
            "--watch-state",
            str(self.watch_state),
            "--expected-watch-configuration-sha256",
            WATCH_CONFIG_SHA,
            "--before-snapshot",
            str(self.before),
            "--expected-before-sha256",
            sha256(self.before),
            "--classifier-command",
            str(self.fake_classifier),
            "--expected-classifier-sha256",
            sha256(self.fake_classifier),
            "--expected-controller-id",
            "controller",
            "--output",
            str(self.output),
            "--follower-state",
            str(self.follower_state),
            "--poll-interval-sec",
            str(poll),
            "--max-wait-sec",
            str(max_wait),
            "--classifier-timeout-sec",
            str(classifier_timeout),
        ]

    def run_follower(self, **environment: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(),
            env=self.environment(**environment),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

    def follower_value(self) -> dict:
        return json.loads(self.follower_state.read_text(encoding="utf-8"))

    def wait_for_follower(self, status: str, timeout: float = 3) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.follower_state.exists():
                value = self.follower_value()
                if value.get("status") == status:
                    return value
            time.sleep(0.02)
        raise AssertionError(f"follower never reached {status}")

    @staticmethod
    def assert_pid_exits(pid: int, timeout: float = 3) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        raise AssertionError(f"child PID {pid} remained live")

    def test_source_is_executable(self):
        self.assertTrue(os.access(FOLLOWER, os.X_OK))

    def test_successful_watch_is_classified_once_and_hash_bound(self):
        result = self.run_follower()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.follower_value()
        self.assertEqual(state["status"], "classification_succeeded")
        self.assertEqual(state["classification"]["sha256"], sha256(self.output))
        self.assertFalse(state["classification"]["checkpoint_promotion_authorized"])
        self.assertEqual(result.stdout.strip(), f"classification={self.output.resolve()}")

    def test_waiting_state_transitions_to_success(self):
        self.write_watch("waiting_to_retry", last_exit_code=75)
        process = subprocess.Popen(
            self.command(),
            env=self.environment(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_follower("waiting_for_watch")
        self.write_watch("capture_succeeded")
        stdout, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 0, stdout + stderr)

    def test_terminal_watch_stops_without_classifier(self):
        self.write_watch("attempts_exhausted", last_exit_code=75)
        result = self.run_follower()
        self.assertEqual(result.returncode, 75)
        self.assertEqual(self.follower_value()["status"], "watch_terminal_without_capture")
        self.assertFalse(self.output.exists())

    def test_watch_configuration_mismatch_is_fatal(self):
        self.write_watch("waiting_to_retry", configuration_sha256="d" * 64)
        result = self.run_follower()
        self.assertEqual(result.returncode, 2)
        self.assertIn("configuration hash mismatch", self.follower_value()["failure"])

    def test_snapshot_hash_mismatch_is_fatal(self):
        self.write_watch("capture_succeeded")
        self.after.write_text("changed\n", encoding="utf-8")
        result = self.run_follower()
        self.assertEqual(result.returncode, 2)
        self.assertIn("snapshot hash mismatch", self.follower_value()["failure"])

    def test_classifier_hash_is_rechecked_after_wait(self):
        self.write_watch("waiting_to_retry", last_exit_code=75)
        command = self.command()
        process = subprocess.Popen(
            command,
            env=self.environment(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_follower("waiting_for_watch")
        self.fake_classifier.write_text(
            self.fake_classifier.read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )
        self.write_watch("capture_succeeded")
        stdout, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 2, stdout + stderr)
        self.assertIn("changed before execution", self.follower_value()["failure"])
        self.assertFalse(self.output.exists())

    def test_promotion_authorization_from_classifier_is_rejected_and_removed(self):
        result = self.run_follower(FAKE_CLASSIFIER_MODE="promotion")
        self.assertEqual(result.returncode, 2)
        self.assertIn("incorrectly authorizes", self.follower_value()["failure"])
        self.assertFalse(self.output.exists())

    def test_nonzero_classifier_hours_are_rejected_and_removed(self):
        result = self.run_follower(FAKE_CLASSIFIER_MODE="nonzero")
        self.assertEqual(result.returncode, 2)
        self.assertIn("must be present and zero", self.follower_value()["failure"])
        self.assertFalse(self.output.exists())

    def test_existing_output_is_preserved_without_classifier_launch(self):
        self.output.write_text("preserve\n", encoding="utf-8")
        result = self.run_follower()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.output.read_text(), "preserve\n")
        self.assertEqual(self.follower_value()["status"], "fatal_follower_failure")

    def test_duplicate_follower_is_locked_and_signal_is_resumable(self):
        self.write_watch("waiting_to_retry", last_exit_code=75)
        first = subprocess.Popen(
            self.command(max_wait=30),
            env=self.environment(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, first)
        self.wait_for_follower("waiting_for_watch")
        second = subprocess.run(
            self.command(max_wait=30),
            env=self.environment(),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(second.returncode, 73)
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=5)
        self.assertEqual(first.returncode, 143)
        self.assertEqual(self.follower_value()["status"], "interrupted")

    def test_classifier_timeout_reaps_child(self):
        result = subprocess.run(
            self.command(classifier_timeout=2),
            env=self.environment(FAKE_CLASSIFIER_MODE="hang"),
            text=True,
            capture_output=True,
            timeout=6,
            check=False,
        )
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertEqual(self.follower_value()["status"], "classifier_timeout")
        self.assert_pid_exits(int(self.classifier_pid.read_text()))

    def test_signal_during_classifier_reaps_child_and_removes_output(self):
        process = subprocess.Popen(
            self.command(classifier_timeout=30),
            env=self.environment(FAKE_CLASSIFIER_MODE="hang"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not self.classifier_pid.exists():
            time.sleep(0.02)
        self.assertTrue(self.classifier_pid.exists())
        child_pid = int(self.classifier_pid.read_text())
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 143)
        self.assert_pid_exits(child_pid)
        self.assertFalse(self.output.exists())

    def test_wait_deadline_exhaustion_is_zero_hour(self):
        self.write_watch("waiting_to_retry", last_exit_code=75)
        result = subprocess.run(
            self.command(poll=0.02, max_wait=0.05),
            env=self.environment(),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(result.returncode, 75)
        state = self.follower_value()
        self.assertEqual(state["status"], "wait_deadline_exhausted")
        self.assertEqual(state["final_accepted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
