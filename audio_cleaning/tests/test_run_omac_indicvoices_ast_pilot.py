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
    Path(__file__).parents[1] / "scripts" / "run_omac_indicvoices_ast_pilot.sh"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(
    shutil.which("jq") and shutil.which("nice") and shutil.which("shasum"),
    "jq, nice, and shasum are required",
)
class OmacIndicVoicesASTPilotTests(unittest.TestCase):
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
        self.manifest.write_text(
            json.dumps({"id": "one", "audio_path": "audio/one.wav"})
            + "\n"
            + json.dumps({"id": "two", "audio_path": "audio/two.wav"})
            + "\n",
            encoding="utf-8",
        )
        self.upstream_job = self.root / "jobs" / "queryable.json"
        self.upstream_job.write_text(
            json.dumps({"status": "complete", "pid": 99999999}), encoding="utf-8"
        )
        self.ast_pid_file = self.root / "fake_ast.pid"

        self.fake_ast = self.root / "fake_ast.py"
        self.fake_ast.write_text(self.fake_ast_source(), encoding="utf-8")
        self.fake_ast.chmod(0o755)
        self.fake_uv = self.root / "fake_uv.sh"
        self.fake_uv.write_text(
            """#!/bin/sh
set -eu
[ "$1" = "run" ] && shift
while [ "$#" -gt 0 ]; do
  case "$1" in
    --python|--with) shift 2 ;;
    *) exec "$@" ;;
  esac
done
exit 2
""",
            encoding="utf-8",
        )
        self.fake_uv.chmod(0o755)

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
    def fake_ast_source() -> str:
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
parser.add_argument("--model-id", required=True)
parser.add_argument("--model-revision", required=True)
parser.add_argument("--device")
parser.add_argument("--batch-size", type=int)
parser.add_argument("--window-sec", type=float, required=True)
parser.add_argument("--hop-sec", type=float, required=True)
parser.add_argument("--music-threshold", type=float, required=True)
parser.add_argument("--noise-threshold", type=float, required=True)
parser.add_argument("--manifest-limit", type=int, required=True)
parser.add_argument("--checkpoint-every", type=int, required=True)
parser.add_argument("--fail-on-row-error", action="store_true")
args = parser.parse_args()

pid_file = os.environ.get("FAKE_AST_PID_FILE")
if pid_file:
    Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")
time.sleep(float(os.environ.get("FAKE_AST_SLEEP_SEC", "0")))
exit_code = int(os.environ.get("FAKE_AST_EXIT_CODE", "0"))
if exit_code:
    raise SystemExit(exit_code)

rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines() if line]
rows = rows[:args.manifest_limit]
args.ledger.parent.mkdir(parents=True, exist_ok=True)
with args.ledger.open("w", encoding="utf-8") as output:
    for row in rows:
        output.write(json.dumps({"id": row["id"]}) + "\n")

def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

summary = {
    "status": "complete",
    "run_state": "finished",
    "scorer_version": "audio_manifest_ast_v1",
    "manifest": str(args.manifest.resolve()),
    "manifest_sha256": sha256_file(args.manifest),
    "manifest_limit": args.manifest_limit,
    "manifest_rows": len(rows),
    "unique_manifest_ids": len(rows),
    "ledger": str(args.ledger.resolve()),
    "ledger_bytes": args.ledger.stat().st_size,
    "ledger_sha256": sha256_file(args.ledger),
    "rows": len(rows),
    "unique_ledger_ids": len(rows),
    "missing_manifest_ids": 0,
    "unexpected_ledger_ids": 0,
    "duplicate_manifest_ids": 0,
    "duplicate_ledger_ids": 0,
    "coverage_complete": True,
    "model_id": args.model_id,
    "model_revision": args.model_revision,
    "score_activation": "sigmoid_multilabel",
    "window_sec": args.window_sec,
    "hop_sec": args.hop_sec,
    "music_threshold": args.music_threshold,
    "noise_threshold": args.noise_threshold,
    "status_counts": {"ok": len(rows)},
    "scored_hours": 0.006667,
    "counted_hours": float(os.environ.get("FAKE_AST_COUNTED_HOURS", "0")),
}
args.summary.write_text(json.dumps(summary), encoding="utf-8")
'''

    def environment(self, **overrides: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "NEPALI_TTS_ROOT": str(self.root),
                "AST_UPSTREAM_JOB": str(self.upstream_job),
                "AST_SCRIPT": str(self.fake_ast),
                "UV": str(self.fake_uv),
                "PYTHON": sys.executable,
                "NICE_BIN": str(shutil.which("nice")),
                "SYSCTL_BIN": str(self.fake_sysctl),
                "MEMORY_PRESSURE_BIN": str(self.fake_memory_pressure),
                "CAFFEINATE_BIN": str(self.fake_caffeinate),
                "SLEEP_GUARD_SETTLE_SEC": "0.05",
                "FAKE_CAFFEINATE_LOG": str(self.sleep_guard_log),
                "AST_POLL_SEC": "1",
                "AST_HEARTBEAT_SEC": "1",
                "AST_MIN_FREE_KIB": "0",
                "AST_MIN_MEMORY_BYTES": "0",
                "AST_MIN_FREE_MEMORY_PERCENT": "0",
                "AST_MAX_OTHER_PYTHON_RSS_KIB": "999999999",
                "AST_PILOT_LIMIT": "2",
                "AST_EXPECTED_MANIFEST_SHA256": sha256_file(self.manifest),
                "AST_EXPECTED_SCRIPT_SHA256": sha256_file(self.fake_ast),
                "FAKE_AST_PID_FILE": str(self.ast_pid_file),
                "FAKE_AST_SLEEP_SEC": "0",
                "FAKE_AST_EXIT_CODE": "0",
                "FAKE_AST_COUNTED_HOURS": "0",
                "HOST_NAME": "omacs-test.local",
                "JOB_ID": "test_ast_pilot",
            }
        )
        environment.update(overrides)
        return environment

    @property
    def job_path(self) -> Path:
        return self.root / "jobs" / "test_ast_pilot.json"

    def run_runner(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(RUNNER)],
            env=self.environment(**overrides),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def wait_for_active_child(self, process: subprocess.Popen, timeout: float = 8) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and process.poll() is None:
            if self.job_path.exists():
                job = json.loads(self.job_path.read_text(encoding="utf-8"))
                if job.get("active_child_phase") == "ast_pilot" and job.get(
                    "active_child_pid"
                ):
                    return job
            time.sleep(0.05)
        self.fail("runner did not enter the AST pilot child phase")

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

    def test_success_records_routing_evidence_but_zero_accepted_hours(self):
        result = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "complete")
        self.assertEqual(job["outputs"]["rows"], 2)
        self.assertEqual(job["outputs"]["scored_hours"], 0.006667)
        self.assertEqual(job["outputs"]["final_accepted_hours"], 0.0)
        self.assertIsNone(job["active_child_pid"])
        self.assertEqual(job["sleep_guard"]["bound_pid"], job["pid"])
        self.assertEqual(job["sleep_guard"]["binding"], "process_bound_caffeinate")
        self.assertEqual(
            self.sleep_guard_log.read_text(encoding="utf-8").strip(),
            f"-s -w {job['pid']}",
        )
        self.assert_pid_exits(job["sleep_guard"]["pid"])

    def test_pinned_scorer_mismatch_fails_before_child(self):
        result = self.run_runner(AST_EXPECTED_SCRIPT_SHA256="0" * 64)
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("scorer SHA-256", job["message"])
        self.assertFalse(self.ast_pid_file.exists())

    def test_failed_child_is_terminal(self):
        result = self.run_runner(FAKE_AST_EXIT_CODE="7")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("code 7", job["message"])
        self.assertIsNone(job["active_child_pid"])

    def test_nonzero_counted_hours_fail_summary_contract(self):
        result = self.run_runner(FAKE_AST_COUNTED_HOURS="1")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("output failed validation", job["message"])

    def test_heartbeat_advances_and_term_reaps_child(self):
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment(FAKE_AST_SLEEP_SEC="30"),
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
            self.fail("AST pilot heartbeat did not advance")

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 143, stdout + stderr)
        terminal = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertIsNone(terminal["active_child_pid"])
        self.assert_pid_exits(child_pid)


if __name__ == "__main__":
    unittest.main()
