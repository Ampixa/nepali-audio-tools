from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


RUNNER = (
    Path(__file__).parents[1]
    / "scripts"
    / "run_omac_indicvoices_fingerprint_audit.sh"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(
    shutil.which("jq") and shutil.which("nice") and shutil.which("shasum"),
    "jq, nice, and shasum are required",
)
class OmacIndicVoicesFingerprintAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "nepali_tts_10000h"
        for directory in ("jobs", "logs", "checkpoints"):
            (self.root / directory).mkdir(parents=True)

        self.sleep_guard_log = self.root / "fake_caffeinate.log"
        self.fake_caffeinate = self.root / "fake_caffeinate.sh"
        self.fake_caffeinate.write_text(
            """#!/bin/sh
set -eu
[ "$#" -eq 3 ]
[ "$1" = "-s" ]
[ "$2" = "-w" ]
printf '%s\n' "$*" >"$FAKE_CAFFEINATE_LOG"
while kill -0 "$3" 2>/dev/null; do sleep 0.05; done
""",
            encoding="utf-8",
        )
        self.fake_caffeinate.chmod(0o755)

        self.package = (
            self.root
            / "k2_mirror"
            / "asr_work"
            / "ai4bharat_indicvoices_r_nepali_20260613"
            / "prefinal_package_strict_20260614"
        )
        self.manifest = (
            self.package
            / "ai4bharat_indicvoices_r_strict"
            / "manifests"
            / "manifest_prefinal.jsonl"
        )
        self.manifest.parent.mkdir(parents=True)
        self.manifest_rows = [
            {"id": "one", "audio_path": "audio/one.wav"},
            {"id": "two", "audio_path": "audio/two.wav"},
        ]
        self.manifest.write_text(
            "".join(json.dumps(row) + "\n" for row in self.manifest_rows),
            encoding="utf-8",
        )

        self.upstream_job = self.root / "jobs" / "ast_pilot.json"
        self.upstream_job.write_text(
            json.dumps({"status": "complete", "pid": 99999999}), encoding="utf-8"
        )
        self.full_pid_file = self.root / "fake_fingerprint_full.pid"

        self.fake_fingerprint = self.root / "fake_fingerprint.py"
        self.fake_fingerprint.write_text(self.fake_fingerprint_source(), encoding="utf-8")
        self.fake_fingerprint.chmod(0o755)

        self.fake_sysctl = self.root / "fake_sysctl.sh"
        self.fake_sysctl.write_text(
            """#!/bin/sh
case "$*" in
  "-n hw.memsize") printf '%s\n' 68719476736 ;;
  "-n vm.swapusage") printf '%s\n' 'total = 0M used = 0M free = 0M' ;;
  *) exit 2 ;;
esac
""",
            encoding="utf-8",
        )
        self.fake_sysctl.chmod(0o755)
        self.fake_memory_pressure = self.root / "fake_memory_pressure.sh"
        self.fake_memory_pressure.write_text(
            "#!/bin/sh\nprintf '%s\n' 'System-wide memory free percentage: 80%'\n",
            encoding="utf-8",
        )
        self.fake_memory_pressure.chmod(0o755)

    @staticmethod
    def fake_fingerprint_source() -> str:
        return r'''#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--manifest", type=Path, required=True)
parser.add_argument("--audio-root")
parser.add_argument("--ledger", type=Path, required=True)
parser.add_argument("--summary", type=Path, required=True)
parser.add_argument("--manifest-limit", type=int, default=0)
parser.add_argument("--checkpoint-every", type=int, required=True)
args = parser.parse_args()

rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines() if line]
if args.manifest_limit:
    rows = rows[:args.manifest_limit]

def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write_outputs(selected, status, run_state):
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    with args.ledger.open("w", encoding="utf-8") as output:
        for row in selected:
            output.write(json.dumps({"id": row["id"]}, sort_keys=True) + "\n")
    summary = {
        "status": status,
        "run_state": run_state,
        "ledger_version": "wav_pcm_fingerprint_ledger_v1",
        "generated_at": "2026-07-16T00:00:00+00:00",
        "manifest": str(args.manifest.resolve()),
        "manifest_sha256": sha256_file(args.manifest),
        "manifest_limit": args.manifest_limit,
        "manifest_rows": len(rows),
        "unique_manifest_ids": len(rows),
        "ledger": str(args.ledger.resolve()),
        "ledger_bytes": args.ledger.stat().st_size,
        "ledger_sha256": sha256_file(args.ledger),
        "rows": len(selected),
        "unique_ledger_ids": len(selected),
        "missing_manifest_ids": len(rows) - len(selected),
        "unexpected_ledger_ids": 0,
        "duplicate_manifest_ids": 0,
        "duplicate_ledger_ids": 0,
        "coverage_complete": len(selected) == len(rows),
        "status_counts": {"ok": len(selected)},
        "fingerprinted_rows": len(selected),
        "unique_audio_fingerprints": len(selected),
        "exact_pcm_duplicate_groups": 0,
        "exact_pcm_duplicate_rows": 0,
        "exact_pcm_duplicate_surplus_rows": 0,
        "format_counts": {"2ch_48000hz_2bytes": len(selected)},
        "fingerprinted_hours": round(len(selected) * 12 / 3600, 6),
        "rows_fingerprinted_this_run": len(selected),
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
    }
    temporary = args.summary.with_name(args.summary.name + ".tmp")
    temporary.write_text(json.dumps(summary), encoding="utf-8")
    os.replace(temporary, args.summary)

if args.manifest_limit:
    write_outputs(rows, "complete", "finished")
    raise SystemExit(0)

pid_file = os.environ.get("FAKE_FULL_PID_FILE")
if pid_file:
    Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")
progress_rows = int(os.environ.get("FAKE_FULL_PROGRESS_ROWS", "0"))
if progress_rows:
    write_outputs(rows[:progress_rows], "partial", "running_checkpoint")
time.sleep(float(os.environ.get("FAKE_FULL_SLEEP_SEC", "0")))
exit_code = int(os.environ.get("FAKE_FULL_EXIT_CODE", "0"))
if exit_code:
    raise SystemExit(exit_code)
write_outputs(rows, "complete", "finished")
'''

    def environment(self, **overrides: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "NEPALI_TTS_ROOT": str(self.root),
                "FINGERPRINT_UPSTREAM_JOB": str(self.upstream_job),
                "FINGERPRINT_SCRIPT": str(self.fake_fingerprint),
                "PYTHON": sys.executable,
                "NICE_BIN": str(shutil.which("nice")),
                "SYSCTL_BIN": str(self.fake_sysctl),
                "MEMORY_PRESSURE_BIN": str(self.fake_memory_pressure),
                "CAFFEINATE_BIN": str(self.fake_caffeinate),
                "SLEEP_GUARD_SETTLE_SEC": "0.05",
                "FAKE_CAFFEINATE_LOG": str(self.sleep_guard_log),
                "FINGERPRINT_POLL_SEC": "1",
                "FINGERPRINT_HEARTBEAT_SEC": "1",
                "FINGERPRINT_MIN_FREE_KIB": "0",
                "FINGERPRINT_MIN_MEMORY_BYTES": "0",
                "FINGERPRINT_MIN_FREE_MEMORY_PERCENT": "0",
                "FINGERPRINT_MAX_OTHER_PYTHON_RSS_KIB": "999999999",
                "FINGERPRINT_PILOT_LIMIT": "1",
                "FINGERPRINT_EXPECTED_ROWS": "2",
                "FINGERPRINT_EXPECTED_HOURS": "0.006667",
                "FINGERPRINT_EXPECTED_MANIFEST_SHA256": sha256_file(self.manifest),
                "FINGERPRINT_EXPECTED_SCRIPT_SHA256": sha256_file(
                    self.fake_fingerprint
                ),
                "FAKE_FULL_PID_FILE": str(self.full_pid_file),
                "FAKE_FULL_PROGRESS_ROWS": "0",
                "FAKE_FULL_SLEEP_SEC": "0",
                "FAKE_FULL_EXIT_CODE": "0",
                "HOST_NAME": "omacs-test.local",
                "JOB_ID": "test_fingerprint_audit",
            }
        )
        environment.update(overrides)
        return environment

    @property
    def job_path(self) -> Path:
        return self.root / "jobs" / "test_fingerprint_audit.json"

    @property
    def full_ledger(self) -> Path:
        return self.root / "dedupe" / "indicvoices_strict_pcm_v1" / "full" / "ledger.jsonl"

    @property
    def full_summary(self) -> Path:
        return self.root / "dedupe" / "indicvoices_strict_pcm_v1" / "full" / "summary.json"

    def run_runner(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(RUNNER)],
            env=self.environment(**overrides),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def wait_for_progress_status(
        self, process: subprocess.Popen, expected_status: str, timeout: float = 8
    ) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and process.poll() is None:
            if self.job_path.exists():
                job = json.loads(self.job_path.read_text(encoding="utf-8"))
                if job.get("progress_validation_status") == expected_status:
                    return job
            time.sleep(0.05)
        self.fail(f"runner did not report progress status {expected_status}")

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

    def terminate(self, process: subprocess.Popen) -> tuple[str, str]:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 143, stdout + stderr)
        return stdout, stderr

    def test_success_persists_fingerprints_but_accepts_zero_hours(self):
        result = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "complete")
        self.assertEqual(job["outputs"]["rows"], 2)
        self.assertEqual(job["outputs"]["fingerprinted_hours"], 0.006667)
        self.assertEqual(job["outputs"]["final_accepted_hours"], 0.0)
        self.assertIsNone(job["active_child_pid"])
        self.assertEqual(job["sleep_guard"]["bound_pid"], job["pid"])
        self.assertEqual(job["sleep_guard"]["binding"], "process_bound_caffeinate")
        self.assertEqual(
            self.sleep_guard_log.read_text(encoding="utf-8").strip(),
            f"-s -w {job['pid']}",
        )
        self.assert_pid_exits(job["sleep_guard"]["pid"])

    def test_pinned_source_mismatch_fails_before_child(self):
        result = self.run_runner(FINGERPRINT_EXPECTED_SCRIPT_SHA256="0" * 64)
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("script SHA-256", job["message"])
        self.assertFalse(self.full_pid_file.exists())

    def test_failed_full_child_is_terminal(self):
        result = self.run_runner(FAKE_FULL_EXIT_CODE="7")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("code 7", job["message"])
        self.assertIsNone(job["active_child_pid"])

    def test_valid_progress_is_preserved_when_later_summary_is_invalid(self):
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment(FAKE_FULL_PROGRESS_ROWS="1", FAKE_FULL_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        job = self.wait_for_progress_status(process, "valid_checkpoint")
        progress = job["progress"]
        self.assertEqual(progress["kind"], "pcm_fingerprint_checkpoint")
        self.assertEqual(progress["rows"], 1)
        self.assertEqual(progress["expected_rows"], 2)
        self.assertEqual(progress["percent"], 50)
        self.assertEqual(progress["fingerprinted_hours"], 0.003333)
        self.assertEqual(progress["candidate_hours"], 0.0)
        self.assertEqual(progress["counted_hours"], 0.0)
        self.assertEqual(progress["final_accepted_hours"], 0.0)
        child_pid = int(job["active_child_pid"])

        corrupted = json.loads(self.full_summary.read_text(encoding="utf-8"))
        corrupted["counted_hours"] = 1.0
        self.full_summary.write_text(json.dumps(corrupted), encoding="utf-8")
        ignored = self.wait_for_progress_status(process, "invalid_checkpoint_ignored")
        self.assertEqual(ignored["progress"], progress)

        self.terminate(process)
        self.assert_pid_exits(child_pid)

    def test_malformed_or_stale_checkpoints_are_ignored(self):
        self.full_ledger.parent.mkdir(parents=True)
        self.full_ledger.write_text("", encoding="utf-8")
        valid_looking = {
            "status": "partial",
            "run_state": "running_checkpoint",
            "ledger_version": "wav_pcm_fingerprint_ledger_v1",
            "generated_at": "2026-07-16T00:00:00+00:00",
            "manifest": str(self.manifest.resolve()),
            "manifest_sha256": sha256_file(self.manifest),
            "manifest_limit": 0,
            "manifest_rows": 2,
            "unique_manifest_ids": 2,
            "ledger": str(self.full_ledger.resolve()),
            "ledger_bytes": 0,
            "ledger_sha256": sha256_file(self.full_ledger),
            "rows": 0,
            "unique_ledger_ids": 0,
            "missing_manifest_ids": 2,
            "unexpected_ledger_ids": 0,
            "duplicate_manifest_ids": 0,
            "duplicate_ledger_ids": 0,
            "coverage_complete": False,
            "status_counts": {},
            "fingerprinted_rows": 0,
            "unique_audio_fingerprints": 0,
            "exact_pcm_duplicate_groups": 0,
            "exact_pcm_duplicate_rows": 0,
            "exact_pcm_duplicate_surplus_rows": 0,
            "format_counts": {"2ch_48000hz_2bytes": 0},
            "fingerprinted_hours": 0.0,
            "rows_fingerprinted_this_run": 0,
            "candidate_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        cases = {
            "malformed": "{not-json",
            "wrong_manifest": json.dumps(
                {**valid_looking, "manifest_sha256": "0" * 64}
            ),
            "wrong_ledger": json.dumps(
                {**valid_looking, "ledger_sha256": "f" * 64}
            ),
            "nonzero_hours": json.dumps(
                {**valid_looking, "final_accepted_hours": 1.0}
            ),
        }
        for name, content in cases.items():
            with self.subTest(name=name):
                self.full_summary.write_text(content, encoding="utf-8")
                process = subprocess.Popen(
                    ["sh", str(RUNNER)],
                    env=self.environment(FAKE_FULL_SLEEP_SEC="30"),
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                try:
                    job = self.wait_for_progress_status(
                        process, "invalid_checkpoint_ignored"
                    )
                    self.assertNotIn("progress", job)
                    self.assertEqual(job["final_accepted_hours"], 0.0)
                finally:
                    self.terminate(process)


if __name__ == "__main__":
    unittest.main()
