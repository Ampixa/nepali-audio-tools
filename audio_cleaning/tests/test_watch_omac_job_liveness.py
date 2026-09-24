from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


WATCHER = Path(__file__).parents[1] / "scripts" / "watch_omac_job_liveness.py"


class WatchOmacJobLivenessTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.catalog = self.root / "catalog"
        self.catalog.mkdir()
        self.state = self.root / "watch.json"
        self.counter = self.root / "counter.txt"
        self.child_pid = self.root / "child.pid"
        self.fake_capture = self.root / "fake-capture.py"
        self.fake_capture.write_text(
            """#!/usr/bin/env python3
import json
import os
import signal
import time
from pathlib import Path

counter_path = Path(os.environ["FAKE_COUNTER"])
attempt = int(counter_path.read_text() or "0") + 1 if counter_path.exists() else 1
counter_path.write_text(str(attempt))
mode = os.environ.get("FAKE_MODE", "sequence")
if mode == "hang":
    Path(os.environ["FAKE_CHILD_PID"]).write_text(str(os.getpid()))
    while True:
        time.sleep(1)
sequence = [int(value) for value in os.environ.get("FAKE_SEQUENCE", "0").split(",")]
code = sequence[min(attempt - 1, len(sequence) - 1)]
if code != 0:
    print(f"fake failure {code}", file=__import__("sys").stderr)
    raise SystemExit(code)
catalog = Path(os.environ["OMAC_LIVENESS_CATALOG"])
capture = catalog / f"omac_job_liveness_20260722T{attempt:06d}Z"
capture.mkdir()
snapshot = capture / "snapshot.json"
value = {
    "snapshot_version": "remote_job_liveness_snapshot_v1",
    "status": "captured_read_only_job_liveness",
    "captured_at": "2026-07-22T01:30:00+00:00",
    "host": "omacs-test.local",
    "candidate_audio_hours": 0.0,
    "counted_hours": 0.0,
    "final_accepted_hours": 0.0,
}
if mode == "invalid":
    value["final_accepted_hours"] = 1.0
snapshot.write_text(json.dumps(value))
print(f"snapshot={snapshot}")
""",
            encoding="utf-8",
        )
        self.fake_capture.chmod(0o755)

    def environment(self, **overrides: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "FAKE_COUNTER": str(self.counter),
                "FAKE_CHILD_PID": str(self.child_pid),
                "FAKE_MODE": "sequence",
                "FAKE_SEQUENCE": "0",
            }
        )
        environment.update(overrides)
        return environment

    def command(
        self,
        *,
        max_attempts: int = 3,
        interval_sec: float = 0,
        timeout_sec: float = 3,
    ) -> list[str]:
        return [
            sys.executable,
            str(WATCHER),
            "--capture-command",
            str(self.fake_capture),
            "--catalog",
            str(self.catalog),
            "--state",
            str(self.state),
            "--max-attempts",
            str(max_attempts),
            "--interval-sec",
            str(interval_sec),
            "--capture-timeout-sec",
            str(timeout_sec),
        ]

    def run_watch(self, **environment: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(),
            env=self.environment(**environment),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

    def read_state(self) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8"))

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

    @staticmethod
    def cleanup_process(process: subprocess.Popen[str]) -> None:
        if process.poll() is None:
            process.kill()
        process.communicate()

    def wait_for_state(self, status: str, timeout: float = 3) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.state.exists():
                try:
                    value = self.read_state()
                except json.JSONDecodeError:
                    time.sleep(0.02)
                    continue
                if value.get("status") == status:
                    return value
            time.sleep(0.02)
        raise AssertionError(f"watch state never reached {status}")

    def test_source_is_executable(self):
        self.assertTrue(os.access(WATCHER, os.X_OK))

    def test_first_attempt_success_is_hash_bound_and_zero_hour(self):
        result = self.run_watch()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.read_state()
        self.assertEqual(state["status"], "capture_succeeded")
        self.assertEqual(state["attempts_completed"], 1)
        self.assertEqual(state["candidate_audio_hours"], 0.0)
        self.assertEqual(state["counted_hours"], 0.0)
        self.assertEqual(state["final_accepted_hours"], 0.0)
        snapshot = Path(state["snapshot"]["path"])
        self.assertEqual(result.stdout.strip(), f"snapshot={snapshot}")
        self.assertEqual(len(state["snapshot"]["sha256"]), 64)

    def test_transient_failures_retry_until_success(self):
        result = self.run_watch(FAKE_SEQUENCE="75,75,0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_state()["attempts_completed"], 3)
        self.assertEqual(self.counter.read_text(), "3")

    def test_nontransient_failure_stops_immediately(self):
        result = self.run_watch(FAKE_SEQUENCE="9")
        self.assertEqual(result.returncode, 9)
        state = self.read_state()
        self.assertEqual(state["status"], "fatal_capture_failure")
        self.assertEqual(state["attempts_completed"], 1)
        self.assertTrue(state["operator_intervention_required_now"])

    def test_transient_budget_exhaustion_returns_75(self):
        result = subprocess.run(
            self.command(max_attempts=2),
            env=self.environment(FAKE_SEQUENCE="75"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 75)
        state = self.read_state()
        self.assertEqual(state["status"], "attempts_exhausted")
        self.assertEqual(state["attempts_completed"], 2)

    def test_invalid_success_snapshot_is_fatal(self):
        result = self.run_watch(FAKE_MODE="invalid")
        self.assertEqual(result.returncode, 1)
        state = self.read_state()
        self.assertEqual(state["status"], "fatal_capture_failure")
        self.assertIn("must remain zero", state["validation_error"])

    def test_capture_timeout_is_terminal_and_reaps_child(self):
        result = subprocess.run(
            self.command(timeout_sec=2.0),
            env=self.environment(FAKE_MODE="hang"),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(result.returncode, 124, result.stderr)
        state = self.read_state()
        self.assertEqual(state["status"], "capture_timeout")
        self.assertEqual(state["last_exit_code"], 124)
        child_pid = int(self.child_pid.read_text())
        self.assert_pid_exits(child_pid)

    def test_interrupted_wait_resumes_same_state(self):
        command = self.command(interval_sec=30)
        first = subprocess.Popen(
            command,
            env=self.environment(FAKE_SEQUENCE="75"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, first)
        self.wait_for_state("waiting_to_retry")
        first.send_signal(signal.SIGTERM)
        stdout, stderr = first.communicate(timeout=5)
        self.assertEqual(first.returncode, 143, stdout + stderr)
        self.assertEqual(self.read_state()["status"], "interrupted")

        second = subprocess.run(
            command,
            env=self.environment(FAKE_SEQUENCE="0"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.read_state()["attempts_completed"], 2)

    def test_duplicate_watch_is_rejected_and_signal_reaps_capture(self):
        command = self.command(timeout_sec=30)
        first = subprocess.Popen(
            command,
            env=self.environment(FAKE_MODE="hang"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, first)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not self.child_pid.exists():
            time.sleep(0.02)
        self.assertTrue(self.child_pid.exists())
        child_pid = int(self.child_pid.read_text())

        second = subprocess.run(
            command,
            env=self.environment(FAKE_MODE="hang"),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(second.returncode, 73)
        self.assertIn("already locked", second.stderr)

        first.send_signal(signal.SIGTERM)
        stdout, stderr = first.communicate(timeout=5)
        self.assertEqual(first.returncode, 143, stdout + stderr)
        self.assert_pid_exits(child_pid)
        self.assertEqual(self.read_state()["status"], "interrupted")

    def test_interrupted_final_attempt_resumes_as_exhausted(self):
        command = self.command(max_attempts=1, timeout_sec=30)
        first = subprocess.Popen(
            command,
            env=self.environment(FAKE_MODE="hang"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, first)
        self.wait_for_state("capture_in_progress")
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=5)
        self.assertEqual(first.returncode, 143)

        resumed = subprocess.run(
            command,
            env=self.environment(FAKE_SEQUENCE="0"),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(resumed.returncode, 75)
        self.assertEqual(self.read_state()["status"], "attempts_exhausted")

    def test_configuration_change_preserves_existing_state(self):
        first = self.run_watch(FAKE_SEQUENCE="9")
        self.assertEqual(first.returncode, 9)
        original = self.state.read_bytes()
        changed = subprocess.run(
            self.command(max_attempts=4),
            env=self.environment(FAKE_SEQUENCE="0"),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(changed.returncode, 2)
        self.assertIn("configuration changed", changed.stderr)
        self.assertEqual(self.state.read_bytes(), original)

    def test_capture_command_hash_drift_before_retry_is_fatal(self):
        process = subprocess.Popen(
            self.command(max_attempts=2, interval_sec=0.5),
            env=self.environment(FAKE_SEQUENCE="75,0"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_state("waiting_to_retry")
        self.fake_capture.write_text(
            self.fake_capture.read_text(encoding="utf-8") + "\n# drift\n",
            encoding="utf-8",
        )
        stdout, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 2, stdout + stderr)
        state = self.read_state()
        self.assertEqual(state["status"], "fatal_capture_failure")
        self.assertEqual(state["attempts_completed"], 1)
        self.assertIn("hash changed", state["validation_error"])


if __name__ == "__main__":
    unittest.main()
