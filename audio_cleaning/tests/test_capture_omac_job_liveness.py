from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


RUNNER = Path(__file__).parents[1] / "scripts" / "capture_omac_job_liveness.sh"
CAPTURE_ID = "20260722T010500Z"
DEPENDENT_IDS = (
    "omac_post_transfer_audits_20260715",
    "omac_queryable_reproduction_audit_20260715",
    "omac_indicvoices_ast_pilot_20260715",
    "omac_indicvoices_fingerprint_audit_20260715",
)


@unittest.skipUnless(shutil.which("jq"), "jq is required")
class CaptureOmacJobLivenessTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.catalog = self.root / "catalog"
        self.catalog.mkdir()
        self.snapshot = self.root / "remote-snapshot.json"
        self.snapshot.write_text(json.dumps(self.snapshot_value()), encoding="utf-8")
        self.ssh_log = self.root / "ssh-args.txt"
        self.fake_ssh = self.root / "fake-ssh.sh"
        self.fake_ssh.write_text(
            """#!/bin/sh
set -eu
printf '%s\n' "$*" >"$FAKE_SSH_LOG"
[ -z "${FAKE_SSH_PID_FILE:-}" ] || printf '%s\n' "$$" >"$FAKE_SSH_PID_FILE"
case "$FAKE_SSH_MODE" in
  success) cat "$FAKE_SNAPSHOT" ;;
  invalid) printf '%s\n' 'not-json' ;;
  failure) echo 'Connection timed out during banner exchange' >&2; exit 255 ;;
  hang) while :; do sleep 1; done ;;
  *) exit 2 ;;
esac
""",
            encoding="utf-8",
        )
        self.fake_ssh.chmod(0o755)

    @staticmethod
    def snapshot_value() -> dict:
        return {
            "snapshot_version": "remote_job_liveness_snapshot_v1",
            "status": "captured_read_only_job_liveness",
            "captured_at": "2026-07-22T01:05:00+00:00",
            "host": "omacs-test.local",
            "controller": {"job": {"controller_id": "controller"}},
            "transfer_records": [{"job": {"job_id": "transfer"}}],
            "dependent_records": [
                {"job": {"job_id": job_id}} for job_id in DEPENDENT_IDS
            ],
            "relevant_processes": [],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def environment(self, mode: str = "success", **overrides: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "OMAC_LIVENESS_CATALOG": str(self.catalog),
                "OMAC_CAPTURE_ID": CAPTURE_ID,
                "OMAC_HOST": "omac-test",
                "SSH_BIN": str(self.fake_ssh),
                "JQ_BIN": str(shutil.which("jq")),
                "FAKE_SSH_MODE": mode,
                "FAKE_SSH_LOG": str(self.ssh_log),
                "FAKE_SNAPSHOT": str(self.snapshot),
            }
        )
        environment.update(overrides)
        return environment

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

    def run_capture(self, mode: str = "success", **overrides: str):
        return subprocess.run(
            ["sh", str(RUNNER)],
            env=self.environment(mode, **overrides),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

    def assert_catalog_has_no_staging(self) -> None:
        self.assertFalse(
            any(path.name.startswith(".omac_job_liveness_") for path in self.catalog.iterdir())
        )

    def test_observer_source_is_executable(self):
        self.assertTrue(os.access(RUNNER, os.X_OK))

    def test_success_atomically_publishes_valid_snapshot(self):
        result = self.run_capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        final = self.catalog / f"omac_job_liveness_{CAPTURE_ID}" / "snapshot.json"
        self.assertEqual(json.loads(final.read_text(encoding="utf-8")), self.snapshot_value())
        self.assertEqual(result.stdout.strip(), f"snapshot={final}")
        arguments = self.ssh_log.read_text(encoding="utf-8")
        self.assertIn("BatchMode=yes", arguments)
        self.assertIn("StrictHostKeyChecking=yes", arguments)
        self.assertIn("ConnectTimeout=12", arguments)
        self.assertIn("/usr/bin/python3 -", arguments)
        self.assertIn("--stdout-only", arguments)
        self.assertNotIn("--output", arguments)
        self.assert_catalog_has_no_staging()

    def test_explicit_endpoint_override_preserves_host_key_identity(self):
        result = self.run_capture(
            OMAC_SSH_HOST_NAME="192.168.10.22",
            OMAC_SSH_HOST_KEY_ALIAS="192.168.10.41",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = self.ssh_log.read_text(encoding="utf-8")
        self.assertIn("HostName=192.168.10.22", arguments)
        self.assertIn("HostKeyAlias=192.168.10.41", arguments)
        self.assertIn("omac-test", arguments)

    def test_custom_dependent_chain_is_passed_and_validated(self):
        dependent_ids = (
            "post_resume",
            "query_resume",
            "ast_resume",
            "fingerprint_resume",
            "full_resume",
        )
        value = self.snapshot_value()
        value["dependent_records"] = [
            {"job": {"job_id": job_id}} for job_id in dependent_ids
        ]
        self.snapshot.write_text(json.dumps(value), encoding="utf-8")
        names = " ".join(f"{job_id}.json" for job_id in dependent_ids)

        result = self.run_capture(OMAC_DEPENDENT_NAMES=names)

        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = self.ssh_log.read_text(encoding="utf-8")
        for job_id in dependent_ids:
            self.assertIn(f"--dependent-name {job_id}.json", arguments)

    def test_unsafe_dependent_name_is_rejected_before_ssh(self):
        result = self.run_capture(OMAC_DEPENDENT_NAMES="safe.json bad;name.json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unsafe characters", result.stderr)
        self.assertFalse(self.ssh_log.exists())

    def test_ssh_outage_leaves_no_capture_artifact(self):
        result = self.run_capture("failure")
        self.assertEqual(result.returncode, 75)
        self.assertIn("unreachable", result.stderr)
        self.assertEqual(list(self.catalog.iterdir()), [])

    def test_malformed_remote_output_is_rejected_and_removed(self):
        result = self.run_capture("invalid")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.catalog.iterdir()), [])

    def test_wrong_snapshot_contract_is_rejected_and_removed(self):
        value = self.snapshot_value()
        value["counted_hours"] = 1.0
        self.snapshot.write_text(json.dumps(value), encoding="utf-8")
        result = self.run_capture()
        self.assertEqual(result.returncode, 1)
        self.assertIn("failed snapshot validation", result.stderr)
        self.assertEqual(list(self.catalog.iterdir()), [])

    def test_existing_destination_is_never_overwritten_or_probed(self):
        final = self.catalog / f"omac_job_liveness_{CAPTURE_ID}"
        final.mkdir()
        marker = final / "marker"
        marker.write_text("preserve\n", encoding="utf-8")
        result = self.run_capture()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve\n")
        self.assertFalse(self.ssh_log.exists())
        self.assert_catalog_has_no_staging()

    def test_term_reaps_ssh_and_removes_staging(self):
        ssh_pid_file = self.root / "ssh.pid"
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment("hang", FAKE_SSH_PID_FILE=str(ssh_pid_file)),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not ssh_pid_file.exists():
            time.sleep(0.05)
        self.assertTrue(ssh_pid_file.exists())
        ssh_pid = int(ssh_pid_file.read_text(encoding="utf-8"))

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 143, stdout + stderr)
        self.assert_pid_exits(ssh_pid)
        self.assertEqual(list(self.catalog.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
