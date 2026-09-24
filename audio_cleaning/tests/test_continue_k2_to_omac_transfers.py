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


CONTROLLER = Path(__file__).parents[1] / "scripts" / "continue_k2_to_omac_transfers.sh"


@unittest.skipUnless(shutil.which("jq"), "jq is required for controller integration tests")
class ContinueK2ToOmacTransfersTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "program"
        (self.root / "jobs").mkdir(parents=True)
        (self.root / "logs").mkdir()
        (self.root / "manifests").mkdir()
        self.v1_manifest = self.root / "manifests" / "v1.txt"
        self.v2_manifest = self.root / "manifests" / "v2.txt"
        self.v1_manifest.write_text("v1\n", encoding="utf-8")
        self.v2_manifest.write_text("v2\n", encoding="utf-8")
        self.v1_job = self.root / "jobs" / "k2_to_omac_v1_initial.json"
        self.v1_job.write_text(
            json.dumps(
                {
                    "job_id": "k2_to_omac_v1_initial",
                    "kind": "rsync_transfer",
                    "status": "complete",
                    "pid": 1,
                    "exit_code": 0,
                    "verification_differences": 0,
                }
            ),
            encoding="utf-8",
        )
        self.fake_transfer = self.root / "fake_transfer.sh"
        self.fake_transfer.write_text(
            """#!/bin/sh
set -eu
job_path="$NEPALI_TTS_ROOT/jobs/$JOB_ID.json"
remote_rsync=${TRANSFER_REMOTE_RSYNC_BIN:?}
count_file=${FAKE_TRANSFER_COUNT_FILE:?}
invocation_count=0
if [ -r "$count_file" ]; then
  invocation_count=$(cat "$count_file")
fi
invocation_count=$((invocation_count + 1))
printf '%s\n' "$invocation_count" >"$count_file"
jq -n --arg job_id "$JOB_ID" --arg remote_rsync "$remote_rsync" --argjson pid "$$" '{
  job_id: $job_id,
  kind: "rsync_transfer",
  status: "running",
  pid: $pid,
  attempts_completed: 0,
  max_attempts: 1,
  remote_rsync_binary: $remote_rsync
}' >"$job_path.tmp"
mv "$job_path.tmp" "$job_path"
sleep "${FAKE_TRANSFER_SLEEP_SEC:-0}"
if [ "$invocation_count" -le "${FAKE_TRANSFER_FAIL_COUNT:-0}" ]; then
  jq '. + {
    status: "failed",
    attempts_completed: 1,
    last_exit_code: 12,
    exit_code: 12,
    verification_differences: -1
  }' "$job_path" >"$job_path.tmp"
  mv "$job_path.tmp" "$job_path"
  exit 12
fi
jq '. + {
  status: "complete",
  attempts_completed: 1,
  exit_code: 0,
  verification_differences: 0
}' "$job_path" >"$job_path.tmp"
mv "$job_path.tmp" "$job_path"
""",
            encoding="utf-8",
        )
        self.fake_transfer.chmod(0o755)
        self.fake_transfer_count = self.root / "fake_transfer.count"

    def environment(self, **overrides):
        environment = os.environ.copy()
        environment.update(
            {
                "NEPALI_TTS_ROOT": str(self.root),
                "TRANSFER_SCRIPT": str(self.fake_transfer),
                "V1_JOB_PATH": str(self.v1_job),
                "V1_MANIFEST": str(self.v1_manifest),
                "V2_MANIFEST": str(self.v2_manifest),
                "TRANSFER_POLL_SEC": "1",
                "TRANSFER_MAX_RESUME_ROUNDS": "2",
                "TRANSFER_REMOTE_RSYNC_BIN": "/usr/bin/rsync",
                "CONTROLLER_ID": "test_controller",
                "FAKE_TRANSFER_SLEEP_SEC": "0",
                "FAKE_TRANSFER_FAIL_COUNT": "0",
                "FAKE_TRANSFER_COUNT_FILE": str(self.fake_transfer_count),
            }
        )
        environment.update(overrides)
        return environment

    @property
    def controller_state(self):
        return self.root / "jobs" / "test_controller.json"

    def wait_for_controller_state(self, process, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and process.poll() is None:
            if self.controller_state.exists():
                try:
                    state = json.loads(self.controller_state.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    time.sleep(0.05)
                    continue
                if predicate(state):
                    return state
            time.sleep(0.05)
        self.fail("controller did not reach the expected state")

    def assert_pid_exits(self, pid, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail(f"PID {pid} remained live")

    def test_dead_running_records_are_reconciled_before_transfer(self):
        stale = self.root / "jobs" / "k2_to_omac_v1_resume_stale.json"
        stale.write_text(
            json.dumps(
                {
                    "job_id": "stale",
                    "kind": "rsync_transfer",
                    "status": "running",
                    "pid": 99999999,
                }
            ),
            encoding="utf-8",
        )

        result = subprocess.run(
            ["sh", str(CONTROLLER)],
            env=self.environment(),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        reconciled = json.loads(stale.read_text(encoding="utf-8"))
        self.assertEqual(reconciled["status"], "interrupted")
        self.assertEqual(reconciled["terminal_state_source"], "controller_dead_pid_reconciliation")
        self.assertEqual(reconciled["reconciliation"]["reconciled_by_controller"], "test_controller")
        state = json.loads(self.controller_state.read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "complete")
        self.assertEqual(state["resume_round"], 0)
        self.assertEqual(state["max_resume_rounds"], 2)
        self.assertFalse((self.root / "jobs" / ".k2_to_omac_controller.lock").exists())

    def test_controller_heartbeat_advances_while_transfer_child_runs(self):
        process = subprocess.Popen(
            ["sh", str(CONTROLLER)],
            env=self.environment(FAKE_TRANSFER_SLEEP_SEC="4"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())

        first_heartbeat = None
        heartbeat_advanced = False
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and process.poll() is None:
            if self.controller_state.exists():
                state = json.loads(self.controller_state.read_text(encoding="utf-8"))
                if state.get("status") == "waiting" and "heartbeat is current" in state.get("message", ""):
                    if first_heartbeat is None:
                        first_heartbeat = state["updated_at"]
                    elif state["updated_at"] != first_heartbeat:
                        heartbeat_advanced = True
                        break
            time.sleep(0.1)

        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0, stdout + stderr)
        self.assertTrue(heartbeat_advanced)
        final_state = json.loads(self.controller_state.read_text(encoding="utf-8"))
        self.assertEqual(final_state["status"], "complete")
        self.assertIsNone(final_state["active_transfer_pid"])
        self.assertEqual(final_state["transfer_remote_rsync_binary"], "/usr/bin/rsync")

    def test_controller_forwards_pinned_remote_rsync_binary(self):
        remote_rsync = "/opt/homebrew/bin/rsync"
        result = subprocess.run(
            ["sh", str(CONTROLLER)],
            env=self.environment(TRANSFER_REMOTE_RSYNC_BIN=remote_rsync),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        jobs = list(self.root.glob("jobs/k2_to_omac_v2_resume_r1_*.json"))
        self.assertEqual(len(jobs), 1)
        job = json.loads(jobs[0].read_text(encoding="utf-8"))
        self.assertEqual(job["remote_rsync_binary"], remote_rsync)
        state = json.loads(self.controller_state.read_text(encoding="utf-8"))
        self.assertEqual(state["transfer_remote_rsync_binary"], remote_rsync)

    def test_term_is_forwarded_and_records_reaped_interrupted_state(self):
        process = subprocess.Popen(
            ["sh", str(CONTROLLER)],
            env=self.environment(FAKE_TRANSFER_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        active = self.wait_for_controller_state(
            process,
            lambda state: state.get("status") == "waiting"
            and int(state.get("active_transfer_pid") or 0) > 0,
        )
        child_pid = active["active_transfer_pid"]

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)

        self.assertEqual(process.returncode, 143, stdout + stderr)
        terminal = json.loads(self.controller_state.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertEqual(terminal["phase"], "v2")
        self.assertEqual(terminal["interrupted_signal"], "TERM")
        self.assertEqual(terminal["exit_code"], 143)
        self.assertEqual(terminal["terminal_state_source"], "controller_signal_trap")
        self.assertIsNone(terminal["active_transfer_pid"])
        self.assertIn("active transfer child was reaped", terminal["message"])
        self.assert_pid_exits(child_pid)
        self.assertFalse((self.root / "jobs" / ".k2_to_omac_controller.lock").exists())

    def test_failed_resume_rolls_over_serially_with_unique_round_ids(self):
        self.v1_job.write_text(
            json.dumps(
                {
                    "job_id": "k2_to_omac_v1_initial",
                    "kind": "rsync_transfer",
                    "status": "failed",
                    "pid": 1,
                    "attempts_completed": 1,
                    "max_attempts": 1,
                    "exit_code": 12,
                    "verification_differences": -1,
                }
            ),
            encoding="utf-8",
        )

        result = subprocess.run(
            ["sh", str(CONTROLLER)],
            env=self.environment(FAKE_TRANSFER_FAIL_COUNT="1"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        v1_round_1 = list(self.root.glob("jobs/k2_to_omac_v1_resume_r1_*.json"))
        v1_round_2 = list(self.root.glob("jobs/k2_to_omac_v1_resume_r2_*.json"))
        v2_round_1 = list(self.root.glob("jobs/k2_to_omac_v2_resume_r1_*.json"))
        self.assertEqual(len(v1_round_1), 1)
        self.assertEqual(len(v1_round_2), 1)
        self.assertEqual(len(v2_round_1), 1)
        self.assertEqual(json.loads(v1_round_1[0].read_text())["status"], "failed")
        self.assertEqual(json.loads(v1_round_2[0].read_text())["status"], "complete")
        self.assertEqual(json.loads(v2_round_1[0].read_text())["status"], "complete")
        self.assertEqual(int(self.fake_transfer_count.read_text()), 3)
        state = json.loads(self.controller_state.read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "complete")
        self.assertEqual(state["resume_round"], 0)

    def test_exhausted_resume_budget_is_terminal_and_skips_v2(self):
        self.v1_job.write_text(
            json.dumps(
                {
                    "job_id": "k2_to_omac_v1_initial",
                    "kind": "rsync_transfer",
                    "status": "failed",
                    "pid": 1,
                    "attempts_completed": 1,
                    "max_attempts": 1,
                    "exit_code": 12,
                    "verification_differences": -1,
                }
            ),
            encoding="utf-8",
        )

        result = subprocess.run(
            ["sh", str(CONTROLLER)],
            env=self.environment(FAKE_TRANSFER_FAIL_COUNT="10"),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(list(self.root.glob("jobs/k2_to_omac_v1_resume_r*.json"))), 2)
        self.assertEqual(len(list(self.root.glob("jobs/k2_to_omac_v2_resume_r*.json"))), 0)
        self.assertEqual(int(self.fake_transfer_count.read_text()), 2)
        state = json.loads(self.controller_state.read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["phase"], "v1")
        self.assertEqual(state["resume_round"], 2)
        self.assertEqual(state["max_resume_rounds"], 2)
        self.assertIn("Maximum resume rounds exhausted", state["message"])
        self.assertFalse((self.root / "jobs" / ".k2_to_omac_controller.lock").exists())

    def test_live_superseded_transfer_blocks_new_launch(self):
        live = self.root / "jobs" / "k2_to_omac_v1_resume_live.json"
        live.write_text(
            json.dumps(
                {
                    "job_id": "live",
                    "kind": "rsync_transfer",
                    "status": "running",
                    "pid": os.getpid(),
                }
            ),
            encoding="utf-8",
        )

        result = subprocess.run(
            ["sh", str(CONTROLLER)],
            env=self.environment(),
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )

        self.assertEqual(result.returncode, 2)
        state = json.loads(self.controller_state.read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "blocked")
        self.assertIn("no new transfer was launched", state["message"])
        self.assertFalse((self.root / "jobs" / ".k2_to_omac_controller.lock").exists())


if __name__ == "__main__":
    unittest.main()
