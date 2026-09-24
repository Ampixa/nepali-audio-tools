from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


WORKER = Path(__file__).parents[1] / "scripts" / "transfer_k2_to_omac.sh"


@unittest.skipUnless(shutil.which("jq") and shutil.which("nice"), "jq and nice are required")
class TransferK2ToOmacTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "program"
        self.root.mkdir()
        self.manifest = self.root / "manifest.txt"
        self.manifest.write_text("example/path\n", encoding="utf-8")
        self.ssh_key = self.root / "transfer_key"
        self.ssh_key.write_text("test-only\n", encoding="utf-8")
        self.fake_rsync = self.root / "fake_rsync.sh"
        self.fake_rsync.write_text(
            """#!/bin/sh
set -eu
phase=transfer
for argument in "$@"; do
  if [ "$argument" = "--dry-run" ]; then
    phase=verification
  fi
done
if [ -n "${FAKE_RSYNC_STATE_DIR:-}" ]; then
  printf '%s\n' "$$" >"$FAKE_RSYNC_STATE_DIR/$phase.pid"
  printf '%s\n' "$@" >"$FAKE_RSYNC_STATE_DIR/$phase.args"
fi
if [ "$phase" = "verification" ]; then
  sleep "${FAKE_VERIFY_SLEEP_SEC:-0}"
  exit "${FAKE_VERIFY_EXIT_CODE:-0}"
fi
sleep "${FAKE_TRANSFER_SLEEP_SEC:-0}"
exit "${FAKE_TRANSFER_EXIT_CODE:-0}"
""",
            encoding="utf-8",
        )
        self.fake_rsync.chmod(0o755)
        self.state_dir = self.root / "fake_state"
        self.state_dir.mkdir()

    def environment(self, **overrides):
        environment = os.environ.copy()
        environment.update(
            {
                "NEPALI_TTS_ROOT": str(self.root),
                "K2_SSH_KEY": str(self.ssh_key),
                "TRANSFER_MANIFEST": str(self.manifest),
                "TRANSFER_RSYNC_BIN": str(self.fake_rsync),
                "TRANSFER_NICE_BIN": str(shutil.which("nice")),
                "TRANSFER_RETRY_DELAY_SEC": "0",
                "TRANSFER_MAX_RETRY_DELAY_SEC": "0",
                "TRANSFER_MAX_ATTEMPTS": "2",
                "JOB_ID": "test_worker",
                "FAKE_RSYNC_STATE_DIR": str(self.state_dir),
                "FAKE_TRANSFER_SLEEP_SEC": "0",
                "FAKE_TRANSFER_EXIT_CODE": "0",
                "FAKE_VERIFY_SLEEP_SEC": "0",
                "FAKE_VERIFY_EXIT_CODE": "0",
            }
        )
        environment.update(overrides)
        return environment

    @property
    def job_path(self):
        return self.root / "jobs" / "test_worker.json"

    def wait_for_phase(self, process, phase, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and process.poll() is None:
            if self.job_path.exists():
                job = json.loads(self.job_path.read_text(encoding="utf-8"))
                if job.get("active_rsync_phase") == phase and job.get("active_rsync_pid"):
                    return job
            time.sleep(0.05)
        self.fail(f"worker did not enter {phase} phase")

    def assert_pid_exits(self, pid, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail(f"child PID {pid} remained live")

    def test_success_records_complete_verified_terminal_state(self):
        result = subprocess.run(
            ["sh", str(WORKER)],
            env=self.environment(TRANSFER_MAX_ATTEMPTS="1"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "complete")
        self.assertEqual(job["attempts_completed"], 1)
        self.assertEqual(job["verification_differences"], 0)
        self.assertIsNone(job["active_rsync_pid"])
        self.assertIsNone(job["active_rsync_phase"])
        self.assertEqual(job["rsync_binary"], str(self.fake_rsync))
        self.assertEqual(job["remote_rsync_binary"], "/usr/bin/rsync")
        self.assertEqual(
            job["remote_rsync_path"], "/usr/bin/nice -n 19 /usr/bin/rsync"
        )
        effective_manifest = Path(job["effective_transfer_manifest"])
        self.assertEqual(effective_manifest.read_text(encoding="utf-8"), "example/path\n")
        self.assertEqual(
            job["effective_transfer_manifest_sha256"],
            hashlib.sha256(effective_manifest.read_bytes()).hexdigest(),
        )
        self.assertEqual(job["transfer_manifest_total_lines"], 1)
        self.assertEqual(job["transfer_manifest_comment_lines_excluded"], 0)
        self.assertEqual(job["transfer_manifest_blank_lines_excluded"], 0)
        self.assertEqual(job["transfer_manifest_data_lines"], 1)

    def test_comment_normalization_preserves_data_paths_and_is_used_by_both_phases(self):
        self.manifest.write_text(
            "# project comment\n"
            "\n"
            "example/path\n"
            "  \n"
            "second/path\n"
            "#literal/path\n",
            encoding="utf-8",
        )

        result = subprocess.run(
            ["sh", str(WORKER)],
            env=self.environment(TRANSFER_MAX_ATTEMPTS="1"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        effective_manifest = Path(job["effective_transfer_manifest"])
        self.assertEqual(
            effective_manifest.read_text(encoding="utf-8"),
            "example/path\nsecond/path\n#literal/path\n",
        )
        self.assertEqual(job["transfer_manifest_total_lines"], 6)
        self.assertEqual(job["transfer_manifest_comment_lines_excluded"], 1)
        self.assertEqual(job["transfer_manifest_blank_lines_excluded"], 2)
        self.assertEqual(job["transfer_manifest_data_lines"], 3)
        expected_argument = f"--files-from={effective_manifest}"
        for phase in ("transfer", "verification"):
            arguments = (self.state_dir / f"{phase}.args").read_text(
                encoding="utf-8"
            )
            self.assertIn(expected_argument, arguments.splitlines())
            self.assertNotIn(
                f"--files-from={self.manifest}", arguments.splitlines()
            )

    def test_comment_only_manifest_fails_before_job_launch(self):
        self.manifest.write_text("# comment\n\n  \n", encoding="utf-8")

        result = subprocess.run(
            ["sh", str(WORKER)],
            env=self.environment(TRANSFER_MAX_ATTEMPTS="1"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 2)
        self.assertIn("no data paths after comment normalization", result.stderr)
        self.assertFalse(self.job_path.exists())

    def test_pinned_remote_rsync_binary_reaches_transfer_and_verification(self):
        remote_rsync = "/opt/homebrew/bin/rsync"
        result = subprocess.run(
            ["sh", str(WORKER)],
            env=self.environment(
                TRANSFER_MAX_ATTEMPTS="1",
                TRANSFER_REMOTE_RSYNC_BIN=remote_rsync,
            ),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        expected = f"--rsync-path=/usr/bin/nice -n 19 {remote_rsync}"
        transfer_args = (self.state_dir / "transfer.args").read_text(encoding="utf-8")
        verification_args = (self.state_dir / "verification.args").read_text(
            encoding="utf-8"
        )
        self.assertIn(expected, transfer_args.splitlines())
        self.assertIn(expected, verification_args.splitlines())
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["remote_rsync_binary"], remote_rsync)

    def test_remote_rsync_binary_rejects_shell_metacharacters(self):
        result = subprocess.run(
            ["sh", str(WORKER)],
            env=self.environment(TRANSFER_REMOTE_RSYNC_BIN="/usr/bin/rsync;false"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 2)
        self.assertIn("contains unsafe characters", result.stderr)
        self.assertFalse(self.job_path.exists())

    def test_failed_attempts_record_failed_terminal_state(self):
        result = subprocess.run(
            ["sh", str(WORKER)],
            env=self.environment(FAKE_TRANSFER_EXIT_CODE="12"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 12)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["attempts_completed"], 2)
        self.assertEqual(job["last_exit_code"], 12)
        self.assertEqual(job["verification_differences"], -1)
        self.assertIsNone(job["active_rsync_pid"])

    def test_term_during_transfer_records_interrupted_and_reaps_child(self):
        process = subprocess.Popen(
            ["sh", str(WORKER)],
            env=self.environment(FAKE_TRANSFER_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        job = self.wait_for_phase(process, "transfer")
        child_pid = job["active_rsync_pid"]

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)

        self.assertEqual(process.returncode, 143, stdout + stderr)
        terminal = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertEqual(terminal["interrupted_signal"], "TERM")
        self.assertEqual(terminal["terminal_state_source"], "worker_signal_trap")
        self.assertIsNone(terminal["active_rsync_pid"])
        self.assert_pid_exits(child_pid)

    def test_term_during_verification_records_interrupted_and_reaps_child(self):
        process = subprocess.Popen(
            ["sh", str(WORKER)],
            env=self.environment(FAKE_VERIFY_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        job = self.wait_for_phase(process, "verification")
        child_pid = job["active_rsync_pid"]

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)

        self.assertEqual(process.returncode, 143, stdout + stderr)
        terminal = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertEqual(terminal["interrupted_signal"], "TERM")
        self.assertEqual(terminal["active_rsync_phase"], None)
        self.assert_pid_exits(child_pid)


if __name__ == "__main__":
    unittest.main()
