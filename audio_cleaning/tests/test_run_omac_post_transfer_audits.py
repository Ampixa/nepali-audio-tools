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
    Path(__file__).parents[1] / "scripts" / "run_omac_post_transfer_audits.sh"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(
    shutil.which("jq") and shutil.which("nice") and shutil.which("shasum"),
    "jq, nice, and shasum are required",
)
class OmacPostTransferAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "nepali_tts_10000h"
        for directory in ("jobs", "logs", "checkpoints", "manifests"):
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

        self.controller = self.root / "jobs" / "transfer.json"
        self.controller.write_text(
            json.dumps({"status": "complete", "pid": 99999999}), encoding="utf-8"
        )
        self.identity = self.root / "k2_identity"
        self.identity.write_text("test identity\n", encoding="utf-8")
        self.v1_manifest = self.root / "manifests" / "omac_k2_transfer_v1.txt"
        self.v2_manifest = self.root / "manifests" / "omac_k2_transfer_v2.txt"
        self.v1_manifest.write_text("source_a/\n", encoding="utf-8")
        self.v2_manifest.write_text("source_b/\nevidence.json\n", encoding="utf-8")

        self.mirror = self.root / "k2_mirror" / "asr_work"
        self.package = (
            self.mirror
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
        self.manifest.write_text(
            "".join(
                json.dumps({"id": row_id, "audio_path": f"audio/{row_id}.wav"})
                + "\n"
                for row_id in ("one", "two")
            ),
            encoding="utf-8",
        )

        self.artifacts = {
            "POST_TRANSFER_EXPECTED_V6_SEGMENTS_SHA256": self.mirror
            / "queryable_datasets"
            / "unified_queryable_v6.parquet",
            "POST_TRANSFER_EXPECTED_V6_SPEAKERS_SHA256": self.mirror
            / "queryable_datasets"
            / "unified_speaker_index_v6.parquet",
            "POST_TRANSFER_EXPECTED_V5_SEGMENTS_SHA256": self.mirror
            / "queryable_datasets"
            / "unified_queryable_v5.parquet",
            "POST_TRANSFER_EXPECTED_V5_SPEAKERS_SHA256": self.mirror
            / "queryable_datasets"
            / "unified_speaker_index_v5.parquet",
            "POST_TRANSFER_EXPECTED_V3_SEGMENTS_SHA256": self.mirror
            / "nepali_tts_3000h_20260715"
            / "publisher_repro_v3_20260715"
            / "unified_queryable_contract_v3.parquet",
            "POST_TRANSFER_EXPECTED_V3_SPEAKERS_SHA256": self.mirror
            / "nepali_tts_3000h_20260715"
            / "publisher_repro_v3_20260715"
            / "unified_speaker_index_contract_v3.parquet",
        }
        for index, path in enumerate(self.artifacts.values(), 1):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"frozen artifact {index}\n".encode())

        self.scope_pid_file = self.root / "fake_scope.pid"
        self.quality_pid_file = self.root / "fake_quality.pid"
        self.fake_scope = self.root / "fake_scope.py"
        self.fake_scope.write_text(self.fake_scope_source(), encoding="utf-8")
        self.fake_scope.chmod(0o755)
        self.fake_quality = self.root / "fake_quality.py"
        self.fake_quality.write_text(self.fake_quality_source(), encoding="utf-8")
        self.fake_quality.chmod(0o755)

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
    def fake_scope_source() -> str:
        return r'''#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--ssh-host", required=True)
parser.add_argument("--ssh-identity")
parser.add_argument("--source-root", required=True)
parser.add_argument("--manifest", action="append", type=Path, required=True)
parser.add_argument("--exclude-dir", action="append", default=[])
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()

pid_file = os.environ.get("FAKE_SCOPE_PID_FILE")
if pid_file:
    Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")
time.sleep(float(os.environ.get("FAKE_SCOPE_SLEEP_SEC", "0")))
exit_code = int(os.environ.get("FAKE_SCOPE_EXIT_CODE", "0"))
if exit_code:
    raise SystemExit(exit_code)

def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

records = []
for path in args.manifest:
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    records.append({
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "directory_entries": sum(line.endswith("/") for line in lines),
        "file_entries": sum(not line.endswith("/") for line in lines),
    })
summary = {
    "status": "verified",
    "audit_version": "k2_transfer_scope_v2",
    "generated_at": "2026-07-16T00:00:00+00:00",
    "source_host": args.ssh_host,
    "source_root": args.source_root,
    "manifests": records,
    "differences": {
        "duplicate_manifest_entries": [],
        "missing_directories": [],
        "missing_files": [],
        "unexpected_directories": [],
        "unexpected_files": [],
        "stale_excluded_directories": [],
        "special_top_level_entries": [],
        "type_conflicts": [],
    },
    "candidate_hours": 0.0,
    "counted_hours": 0.0,
    "final_accepted_hours": 0.0,
}
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(summary), encoding="utf-8")
'''

    @staticmethod
    def fake_quality_source() -> str:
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
parser.add_argument("--expected-sample-rate", type=int, required=True)
parser.add_argument("--expected-channels", type=int, required=True)
parser.add_argument("--compute-file-sha256", action="store_true")
parser.add_argument("--manifest-limit", type=int, default=0)
parser.add_argument("--checkpoint-every", type=int, required=True)
parser.add_argument("--fail-on-row-error", action="store_true")
args = parser.parse_args()

all_rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines() if line]
target_rows = all_rows[:args.manifest_limit] if args.manifest_limit else all_rows

def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write_outputs(rows, status, run_state, final_accepted_hours=0.0, ledger_rows=None):
    persisted_rows = rows if ledger_rows is None else ledger_rows
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    with args.ledger.open("w", encoding="utf-8") as output:
        for row in persisted_rows:
            output.write(json.dumps({"id": row["id"]}, sort_keys=True) + "\n")
    summary = {
        "status": status,
        "run_state": run_state,
        "ledger_version": "audio_manifest_quality_v1",
        "generated_at": "2026-07-16T00:00:00+00:00",
        "manifest": str(args.manifest.resolve()),
        "manifest_sha256": sha256_file(args.manifest),
        "manifest_limit": args.manifest_limit,
        "manifest_rows": len(target_rows),
        "full_manifest_rows": len(all_rows),
        "unique_manifest_ids": len(target_rows),
        "ledger": str(args.ledger.resolve()),
        "ledger_bytes": args.ledger.stat().st_size,
        "ledger_sha256": sha256_file(args.ledger),
        "rows": len(rows),
        "unique_ledger_ids": len(persisted_rows),
        "missing_manifest_ids": len(target_rows) - len(rows),
        "unexpected_ledger_ids": 0,
        "duplicate_manifest_ids": 0,
        "duplicate_ledger_ids": 0,
        "coverage_complete": len(rows) == len(target_rows),
        "hours": round(len(rows) * 12 / 3600, 6),
        "status_counts": {"ok": len(rows)},
        "risk_rows": 0,
        "risk_counts": {},
        "music_noise_status": "not_computed_by_basic_signal_audit",
        "candidate_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": final_accepted_hours,
        "rows_audited_this_run": len(rows),
        "expected_sample_rate": args.expected_sample_rate,
        "expected_channels": args.expected_channels,
        "compute_file_sha256": args.compute_file_sha256,
        "fail_on_row_error": args.fail_on_row_error,
    }
    temporary = args.summary.with_name(args.summary.name + ".tmp")
    temporary.write_text(json.dumps(summary), encoding="utf-8")
    os.replace(temporary, args.summary)

pid_file = os.environ.get("FAKE_QUALITY_PID_FILE")
if pid_file:
    Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")
if args.manifest_limit:
    exit_code = int(os.environ.get("FAKE_PILOT_EXIT_CODE", "0"))
    if exit_code:
        raise SystemExit(exit_code)
    ledger_rows = all_rows if os.environ.get("FAKE_PILOT_PRELOAD_FULL") == "1" else None
    write_outputs(target_rows, "complete", "finished", ledger_rows=ledger_rows)
    raise SystemExit(0)

progress_rows = int(os.environ.get("FAKE_FULL_PROGRESS_ROWS", "0"))
if progress_rows:
    write_outputs(target_rows[:progress_rows], "partial", "running_checkpoint")
time.sleep(float(os.environ.get("FAKE_FULL_SLEEP_SEC", "0")))
exit_code = int(os.environ.get("FAKE_FULL_EXIT_CODE", "0"))
if exit_code:
    raise SystemExit(exit_code)
nonzero = float(os.environ.get("FAKE_FULL_FINAL_ACCEPTED_HOURS", "0"))
write_outputs(target_rows, "complete", "finished", nonzero)
'''

    def environment(self, **overrides: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "NEPALI_TTS_ROOT": str(self.root),
                "TRANSFER_CONTROLLER": str(self.controller),
                "QUALITY_SCRIPT": str(self.fake_quality),
                "SCOPE_SCRIPT": str(self.fake_scope),
                "PYTHON": sys.executable,
                "NICE_BIN": str(shutil.which("nice")),
                "SYSCTL_BIN": str(self.fake_sysctl),
                "MEMORY_PRESSURE_BIN": str(self.fake_memory_pressure),
                "CAFFEINATE_BIN": str(self.fake_caffeinate),
                "SLEEP_GUARD_SETTLE_SEC": "0.05",
                "FAKE_CAFFEINATE_LOG": str(self.sleep_guard_log),
                "K2_IDENTITY": str(self.identity),
                "POST_TRANSFER_POLL_SEC": "1",
                "POST_TRANSFER_HEARTBEAT_SEC": "1",
                "POST_TRANSFER_MIN_FREE_KIB": "0",
                "POST_TRANSFER_MIN_MEMORY_BYTES": "0",
                "POST_TRANSFER_MIN_FREE_MEMORY_PERCENT": "0",
                "POST_TRANSFER_MAX_OTHER_PYTHON_RSS_KIB": "999999999",
                "POST_TRANSFER_PILOT_LIMIT": "1",
                "POST_TRANSFER_FULL_CHECKPOINT_EVERY": "1",
                "POST_TRANSFER_EXPECTED_ROWS": "2",
                "POST_TRANSFER_EXPECTED_HOURS": "0.006667",
                "POST_TRANSFER_EXPECTED_QUALITY_SCRIPT_SHA256": sha256_file(
                    self.fake_quality
                ),
                "POST_TRANSFER_EXPECTED_SCOPE_SCRIPT_SHA256": sha256_file(
                    self.fake_scope
                ),
                "POST_TRANSFER_EXPECTED_V1_MANIFEST_SHA256": sha256_file(
                    self.v1_manifest
                ),
                "POST_TRANSFER_EXPECTED_V2_MANIFEST_SHA256": sha256_file(
                    self.v2_manifest
                ),
                "POST_TRANSFER_EXPECTED_INDIC_MANIFEST_SHA256": sha256_file(
                    self.manifest
                ),
                "FAKE_SCOPE_PID_FILE": str(self.scope_pid_file),
                "FAKE_SCOPE_SLEEP_SEC": "0",
                "FAKE_SCOPE_EXIT_CODE": "0",
                "FAKE_QUALITY_PID_FILE": str(self.quality_pid_file),
                "FAKE_PILOT_EXIT_CODE": "0",
                "FAKE_PILOT_PRELOAD_FULL": "0",
                "FAKE_FULL_PROGRESS_ROWS": "0",
                "FAKE_FULL_SLEEP_SEC": "0",
                "FAKE_FULL_EXIT_CODE": "0",
                "FAKE_FULL_FINAL_ACCEPTED_HOURS": "0",
                "HOST_NAME": "omacs-test.local",
                "JOB_ID": "test_post_transfer",
            }
        )
        environment.update(
            {name: sha256_file(path) for name, path in self.artifacts.items()}
        )
        environment.update(overrides)
        return environment

    @property
    def job_path(self) -> Path:
        return self.root / "jobs" / "test_post_transfer.json"

    @property
    def quality_summary(self) -> Path:
        return (
            self.root
            / "quality"
            / "indicvoices_strict_basic_signal_v1"
            / "summary.json"
        )

    def run_runner(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(RUNNER)],
            env=self.environment(**overrides),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def wait_for_job(
        self, process: subprocess.Popen[str], predicate, timeout: float = 8
    ) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and process.poll() is None:
            if self.job_path.exists():
                try:
                    job = json.loads(self.job_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    time.sleep(0.05)
                    continue
                if predicate(job):
                    return job
            time.sleep(0.05)
        self.fail("runner did not reach the expected state")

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

    def terminate(self, process: subprocess.Popen[str]) -> tuple[str, str]:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 143, stdout + stderr)
        return stdout, stderr

    def test_success_records_audited_evidence_but_accepts_zero_hours(self) -> None:
        result = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "complete")
        self.assertEqual(job["outputs"]["quality_rows"], 2)
        self.assertEqual(job["outputs"]["audited_basic_signal_hours"], 0.006667)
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

    def test_pilot_accepts_a_valid_shared_ledger_with_later_rows(self) -> None:
        result = self.run_runner(FAKE_PILOT_PRELOAD_FULL="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "complete")
        self.assertEqual(job["outputs"]["final_accepted_hours"], 0.0)

    def test_any_pinned_source_mismatch_fails_before_scope_query(self) -> None:
        mismatch_variables = [
            "POST_TRANSFER_EXPECTED_QUALITY_SCRIPT_SHA256",
            "POST_TRANSFER_EXPECTED_SCOPE_SCRIPT_SHA256",
            "POST_TRANSFER_EXPECTED_V1_MANIFEST_SHA256",
            "POST_TRANSFER_EXPECTED_V2_MANIFEST_SHA256",
            "POST_TRANSFER_EXPECTED_INDIC_MANIFEST_SHA256",
            "POST_TRANSFER_EXPECTED_V6_SEGMENTS_SHA256",
        ]
        for variable in mismatch_variables:
            with self.subTest(variable=variable):
                self.scope_pid_file.unlink(missing_ok=True)
                result = self.run_runner(**{variable: "0" * 64})
                self.assertEqual(result.returncode, 1)
                job = json.loads(self.job_path.read_text(encoding="utf-8"))
                self.assertEqual(job["status"], "failed")
                self.assertIn("SHA-256 mismatch", job["message"])
                self.assertFalse(self.scope_pid_file.exists())

    def test_scope_child_failure_is_terminal_and_skips_quality(self) -> None:
        result = self.run_runner(FAKE_SCOPE_EXIT_CODE="7")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("code 7", job["message"])
        self.assertIsNone(job["active_child_pid"])
        self.assertFalse(self.quality_pid_file.exists())

    def test_full_quality_child_failure_is_terminal(self) -> None:
        result = self.run_runner(FAKE_FULL_EXIT_CODE="9")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("code 9", job["message"])
        self.assertIsNone(job["active_child_pid"])

    def test_nonzero_acceptance_in_full_summary_is_rejected(self) -> None:
        result = self.run_runner(FAKE_FULL_FINAL_ACCEPTED_HOURS="1")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("output failed validation", job["message"])
        self.assertEqual(job["final_accepted_hours"], 0.0)

    def test_valid_progress_survives_a_later_invalid_checkpoint(self) -> None:
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment(FAKE_FULL_PROGRESS_ROWS="1", FAKE_FULL_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        valid = self.wait_for_job(
            process,
            lambda job: job.get("progress_validation_status") == "valid_checkpoint",
        )
        progress = valid["progress"]
        self.assertEqual(progress["kind"], "basic_signal_quality_checkpoint")
        self.assertEqual(progress["rows"], 1)
        self.assertEqual(progress["expected_rows"], 2)
        self.assertEqual(progress["percent"], 50)
        self.assertEqual(progress["candidate_hours"], 0.0)
        self.assertEqual(progress["counted_hours"], 0.0)
        self.assertEqual(progress["final_accepted_hours"], 0.0)
        child_pid = int(valid["active_child_pid"])

        corrupted = json.loads(self.quality_summary.read_text(encoding="utf-8"))
        corrupted["final_accepted_hours"] = 1.0
        self.quality_summary.write_text(json.dumps(corrupted), encoding="utf-8")
        invalid = self.wait_for_job(
            process,
            lambda job: job.get("progress_validation_status")
            == "invalid_checkpoint_ignored",
        )
        self.assertEqual(invalid["progress"], progress)

        self.terminate(process)
        terminal = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertIsNone(terminal["active_child_pid"])
        self.assert_pid_exits(child_pid)

    def test_scope_heartbeat_and_sigterm_reap_the_child(self) -> None:
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment(FAKE_SCOPE_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        active = self.wait_for_job(
            process,
            lambda job: job.get("active_child_phase") == "scope_verification"
            and job.get("active_child_pid"),
        )
        child_pid = int(active["active_child_pid"])
        first_updated_at = active["updated_at"]
        heartbeat = self.wait_for_job(
            process,
            lambda job: job.get("active_child_phase") == "scope_verification"
            and job.get("updated_at") != first_updated_at,
        )
        self.assertIn("heartbeat is current", heartbeat["message"])

        self.terminate(process)
        terminal = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertEqual(terminal["phase"], "interrupted")
        self.assertIsNone(terminal["active_child_pid"])
        self.assert_pid_exits(child_pid)


if __name__ == "__main__":
    unittest.main()
