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
    / "run_omac_queryable_reproduction_audit.sh"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(
    shutil.which("jq") and shutil.which("nice") and shutil.which("shasum"),
    "jq, nice, and shasum are required",
)
class OmacQueryableReproductionAuditTests(unittest.TestCase):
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

        publisher_dir = (
            self.root
            / "k2_mirror"
            / "asr_work"
            / "nepali_tts_3000h_20260715"
            / "publisher_repro_v3_20260715"
        )
        publisher_dir.mkdir(parents=True)
        self.segments = publisher_dir / "unified_queryable_contract_v3.parquet"
        self.speakers = publisher_dir / "unified_speaker_index_contract_v3.parquet"
        self.segments.write_bytes(b"fake-segments\n")
        self.speakers.write_bytes(b"fake-speakers\n")

        self.upstream_job = self.root / "jobs" / "post_transfer.json"
        self.upstream_job.write_text(
            json.dumps({"status": "complete", "pid": 99999999}), encoding="utf-8"
        )
        self.source_policy = self.root / "queryable_source_policy_v1.json"
        self.source_policy.write_text(
            json.dumps({"version": "queryable_source_policy_v1", "sources": {}}),
            encoding="utf-8",
        )
        self.fake_publisher = self.root / "fake_publisher.py"
        self.fake_publisher.write_text("CONTRACT_VERSION = 'queryable_v2'\n", encoding="utf-8")
        self.audit_pid_file = self.root / "fake_queryable_audit.pid"

        self.fake_auditor = self.root / "fake_queryable_auditor.py"
        self.fake_auditor.write_text(self.fake_auditor_source(), encoding="utf-8")
        self.fake_auditor.chmod(0o755)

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
    def fake_auditor_source() -> str:
        return r'''#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--segments", type=Path, required=True)
parser.add_argument("--segments-sha256", required=True)
parser.add_argument("--speakers", type=Path, required=True)
parser.add_argument("--speakers-sha256", required=True)
parser.add_argument("--source-policy", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()

pid_file = os.environ.get("FAKE_QUERYABLE_PID_FILE")
if pid_file:
    Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")
time.sleep(float(os.environ.get("FAKE_QUERYABLE_SLEEP_SEC", "0")))
exit_code = int(os.environ.get("FAKE_QUERYABLE_EXIT_CODE", "0"))
if exit_code:
    raise SystemExit(exit_code)

def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

rows = int(os.environ.get("FAKE_QUERYABLE_ROWS", "2"))
hours = float(os.environ.get("FAKE_QUERYABLE_HOURS", "1.25"))
final_rows = int(os.environ.get("FAKE_QUERYABLE_FINAL_ROWS", "0"))
final_hours = float(os.environ.get("FAKE_QUERYABLE_FINAL_HOURS", "0"))
issue_count = int(os.environ.get("FAKE_QUERYABLE_ISSUE_COUNT", "0"))
policy = json.loads(args.source_policy.read_text(encoding="utf-8"))
report = {
    "auditor_version": "queryable_corpus_contract_auditor_v1",
    "publisher_contract_version": "queryable_v2",
    "final_quality_policy_version": "tts_final_quality_v1",
    "final_quality_policy": {
        "required_cleanliness": "clean",
        "minimum_snr_proxy_db": 10.0,
        "maximum_music_score_exclusive": 0.5,
        "maximum_noise_score_exclusive": 0.5,
        "maximum_clipping_fraction_inclusive": 0.001,
        "maximum_silence_fraction_inclusive": 0.60,
    },
    "segments": str(args.segments.resolve()),
    "segments_sha256": sha256_file(args.segments),
    "speakers": str(args.speakers.resolve()),
    "speakers_sha256": sha256_file(args.speakers),
    "source_policy": str(args.source_policy.resolve()),
    "source_policy_version": policy["version"],
    "source_policy_sha256": sha256_file(args.source_policy),
    "status": "passed" if issue_count == 0 else "failed",
    "ready_for_counting": issue_count == 0,
    "rows": rows,
    "unique_segment_ids": rows,
    "hours": hours,
    "contract_complete_rows": 0,
    "final_accepted_rows": final_rows,
    "final_accepted_hours": final_hours,
    "unique_final_audio_fingerprints": 0,
    "issue_count": issue_count,
    "issue_counts": {} if issue_count == 0 else {"fake": issue_count},
    "issue_samples": {} if issue_count == 0 else {"fake": []},
    "scorecard": {
        "speakers_ge_10h": 0,
        "speakers_ge_20h": 0,
        "speakers_ge_50h": 0,
        "female_speakers_ge_10h": 0,
        "female_speakers_ge_20h": 0,
        "female_speakers_ge_50h": 0,
    },
}
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(report), encoding="utf-8")
'''

    def environment(self, **overrides: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "NEPALI_TTS_ROOT": str(self.root),
                "UPSTREAM_JOB": str(self.upstream_job),
                "AUDITOR": str(self.fake_auditor),
                "QUERYABLE_PUBLISHER_SCRIPT": str(self.fake_publisher),
                "SOURCE_POLICY": str(self.source_policy),
                "PYTHON": sys.executable,
                "NICE_BIN": str(shutil.which("nice")),
                "SYSCTL_BIN": str(self.fake_sysctl),
                "MEMORY_PRESSURE_BIN": str(self.fake_memory_pressure),
                "CAFFEINATE_BIN": str(self.fake_caffeinate),
                "SLEEP_GUARD_SETTLE_SEC": "0.05",
                "FAKE_CAFFEINATE_LOG": str(self.sleep_guard_log),
                "QUERYABLE_AUDIT_POLL_SEC": "1",
                "QUERYABLE_AUDIT_HEARTBEAT_SEC": "1",
                "QUERYABLE_AUDIT_MIN_FREE_KIB": "0",
                "QUERYABLE_AUDIT_MIN_MEMORY_BYTES": "0",
                "QUERYABLE_AUDIT_MIN_FREE_MEMORY_PERCENT": "0",
                "QUERYABLE_AUDIT_MAX_OTHER_PYTHON_RSS_KIB": "999999999",
                "QUERYABLE_EXPECTED_ROWS": "2",
                "QUERYABLE_EXPECTED_HOURS": "1.25",
                "QUERYABLE_EXPECTED_SEGMENTS_SHA256": sha256_file(self.segments),
                "QUERYABLE_EXPECTED_SPEAKERS_SHA256": sha256_file(self.speakers),
                "QUERYABLE_EXPECTED_AUDITOR_SHA256": sha256_file(self.fake_auditor),
                "QUERYABLE_EXPECTED_PUBLISHER_SHA256": sha256_file(self.fake_publisher),
                "QUERYABLE_EXPECTED_SOURCE_POLICY_SHA256": sha256_file(
                    self.source_policy
                ),
                "FAKE_QUERYABLE_PID_FILE": str(self.audit_pid_file),
                "FAKE_QUERYABLE_SLEEP_SEC": "0",
                "FAKE_QUERYABLE_EXIT_CODE": "0",
                "FAKE_QUERYABLE_ROWS": "2",
                "FAKE_QUERYABLE_HOURS": "1.25",
                "FAKE_QUERYABLE_FINAL_ROWS": "0",
                "FAKE_QUERYABLE_FINAL_HOURS": "0",
                "FAKE_QUERYABLE_ISSUE_COUNT": "0",
                "HOST_NAME": "omacs-test.local",
                "JOB_ID": "test_queryable_reproduction",
            }
        )
        environment.update(overrides)
        return environment

    @property
    def job_path(self) -> Path:
        return self.root / "jobs" / "test_queryable_reproduction.json"

    def run_runner(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(RUNNER)],
            env=self.environment(**overrides),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def wait_for_active_child(
        self, process: subprocess.Popen, timeout: float = 8
    ) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and process.poll() is None:
            if self.job_path.exists():
                job = json.loads(self.job_path.read_text(encoding="utf-8"))
                if job.get("active_child_phase") == "contract_audit" and job.get(
                    "active_child_pid"
                ):
                    return job
            time.sleep(0.05)
        self.fail("runner did not enter the queryable contract child phase")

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

    def test_success_records_exact_reproduction_but_zero_accepted_hours(self):
        result = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "complete")
        self.assertEqual(job["outputs"]["rows"], 2)
        self.assertEqual(job["outputs"]["hours"], 1.25)
        self.assertEqual(job["outputs"]["contract_complete_rows"], 0)
        self.assertEqual(job["outputs"]["final_accepted_rows"], 0)
        self.assertEqual(job["outputs"]["candidate_hours"], 0.0)
        self.assertEqual(job["outputs"]["counted_hours"], 0.0)
        self.assertEqual(job["outputs"]["final_accepted_hours"], 0.0)
        self.assertIsNone(job["active_child_pid"])
        self.assertEqual(job["sleep_guard"]["bound_pid"], job["pid"])
        self.assertEqual(job["sleep_guard"]["binding"], "process_bound_caffeinate")
        self.assertEqual(
            self.sleep_guard_log.read_text(encoding="utf-8").strip(),
            f"-s -w {job['pid']}",
        )
        self.assert_pid_exits(job["sleep_guard"]["pid"])
        self.assertFalse(
            (self.root / "jobs" / ".omac_queryable_reproduction_audit.lock").exists()
        )

    def test_missing_sleep_guard_fails_closed(self):
        missing = self.root / "missing-caffeinate"
        result = self.run_runner(CAFFEINATE_BIN=str(missing))
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("caffeinate is required", job["message"])
        self.assertFalse(
            (self.root / "jobs" / ".omac_queryable_reproduction_audit.lock").exists()
        )

    def test_sleep_guard_startup_failure_fails_closed(self):
        result = self.run_runner(CAFFEINATE_BIN=str(shutil.which("false")))
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("sleep guard exited during startup", job["message"])
        self.assertFalse(
            (self.root / "jobs" / ".omac_queryable_reproduction_audit.lock").exists()
        )

    def test_pinned_source_mismatch_fails_before_child(self):
        overrides = (
            "QUERYABLE_EXPECTED_AUDITOR_SHA256",
            "QUERYABLE_EXPECTED_PUBLISHER_SHA256",
            "QUERYABLE_EXPECTED_SOURCE_POLICY_SHA256",
        )
        for variable in overrides:
            with self.subTest(variable=variable):
                self.audit_pid_file.unlink(missing_ok=True)
                result = self.run_runner(**{variable: "0" * 64})
                self.assertEqual(result.returncode, 1)
                job = json.loads(self.job_path.read_text(encoding="utf-8"))
                self.assertEqual(job["status"], "failed")
                self.assertIn("SHA-256", job["message"])
                self.assertFalse(self.audit_pid_file.exists())

    def test_failed_child_is_terminal(self):
        result = self.run_runner(FAKE_QUERYABLE_EXIT_CODE="7")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("code 7", job["message"])
        self.assertIsNone(job["active_child_pid"])

    def test_nonzero_final_hours_fail_output_contract(self):
        result = self.run_runner(
            FAKE_QUERYABLE_FINAL_ROWS="1", FAKE_QUERYABLE_FINAL_HOURS="0.5"
        )
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("output failed validation", job["message"])

    def test_heartbeat_advances_and_term_reaps_child(self):
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment(FAKE_QUERYABLE_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        first = self.wait_for_active_child(process)
        first_heartbeat = first["updated_at"]
        child_pid = int(first["active_child_pid"])

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and process.poll() is None:
            job = json.loads(self.job_path.read_text(encoding="utf-8"))
            if job.get("updated_at") != first_heartbeat:
                break
            time.sleep(0.05)
        else:
            self.fail("queryable audit heartbeat did not advance")

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 143, stdout + stderr)
        terminal = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertIsNone(terminal["active_child_pid"])
        self.assert_pid_exits(child_pid)


if __name__ == "__main__":
    unittest.main()
