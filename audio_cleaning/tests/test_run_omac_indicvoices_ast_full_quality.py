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
    / "run_omac_indicvoices_ast_full_quality.sh"
)
BRIDGE = (
    Path(__file__).parents[1] / "scripts" / "build_audio_quality_contract_ledger.py"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(
    shutil.which("jq") and shutil.which("nice") and shutil.which("shasum"),
    "jq, nice, and shasum are required",
)
class OmacIndicVoicesFullASTQualityTests(unittest.TestCase):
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
        self.manifest_rows = [self.manifest_row("one"), self.manifest_row("two")]
        self.write_jsonl(self.manifest, self.manifest_rows)

        self.basic_ledger = (
            self.root / "quality" / "indicvoices_strict_basic_signal_v1" / "ledger.jsonl"
        )
        self.basic_ledger.parent.mkdir(parents=True)
        self.write_jsonl(
            self.basic_ledger,
            [self.basic_row("one"), self.basic_row("two")],
        )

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

        self.ast_pilot_job = self.root / "jobs" / "ast_pilot.json"
        self.basic_job = self.root / "jobs" / "basic.json"
        self.fingerprint_job = self.root / "jobs" / "fingerprint.json"
        self.write_jobs()
        self.ast_pid_file = self.root / "fake_ast.pid"

    @staticmethod
    def manifest_row(row_id: str) -> dict:
        audio_sha256 = hashlib.sha256(row_id.encode()).hexdigest()
        return {
            "id": row_id,
            "audio_path": f"audio/{row_id}.wav",
            "audio_filepath": f"audio/{row_id}.wav",
            "duration": 12.0,
            "snr": 20.0,
            "sample_rate": 48000,
            "channels": 2,
            "sha256": audio_sha256,
            "audio_bytes": 1_616_108,
        }

    @staticmethod
    def basic_row(row_id: str) -> dict:
        audio_sha256 = hashlib.sha256(row_id.encode()).hexdigest()
        return {
            "id": row_id,
            "manifest_line": 1 if row_id == "one" else 2,
            "status": "ok",
            "quality_ledger_version": "audio_manifest_quality_v1",
            "audio_path": f"audio/{row_id}.wav",
            "resolved_audio_path": f"/mirror/audio/{row_id}.wav",
            "manifest_duration_sec": 12.0,
            "manifest_audio_sha256": audio_sha256,
            "manifest_audio_bytes": 1_616_108,
            "expected_sample_rate": 48000,
            "expected_channels": 2,
            "compute_file_sha256": True,
            "header_duration_sec": 12.0,
            "sample_rate": 48000,
            "channels": 2,
            "subtype": "PCM_16",
            "rms_dbfs": -20.0,
            "peak_dbfs": -1.0,
            "clipping_ratio": 0.0,
            "near_silence_ratio": 0.1,
            "total_samples": 1_152_000,
            "audio_file_sha256": audio_sha256,
            "audio_file_bytes": 1_616_108,
            "risk_flags": [],
            "audited_at": "2026-07-16T00:00:00+00:00",
        }

    @staticmethod
    def fake_ast_source() -> str:
        return r'''#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import sys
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
parser.add_argument("--checkpoint-every", type=int, required=True)
parser.add_argument("--fail-on-row-error", action="store_true")
args = parser.parse_args()

pid_file = os.environ.get("FAKE_AST_PID_FILE")
if pid_file:
    Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")

rows = [json.loads(line) for line in args.manifest.read_text(encoding="utf-8").splitlines() if line]

def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write_outputs(selected, status, run_state):
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    with args.ledger.open("w", encoding="utf-8") as output:
      for manifest_line, manifest in enumerate(selected, 1):
        row = {
            "id": manifest["id"],
            "manifest_line": manifest_line,
            "status": "ok",
            "scorer_version": "audio_manifest_ast_v1",
            "model_id": args.model_id,
            "model_revision": args.model_revision,
            "score_activation": "sigmoid_multilabel",
            "window_sec": args.window_sec,
            "hop_sec": args.hop_sec,
            "music_threshold": args.music_threshold,
            "noise_threshold": args.noise_threshold,
            "audio_path": manifest["audio_path"],
            "resolved_audio_path": "/mirror/" + manifest["audio_path"],
            "header_duration_sec": manifest["duration"],
            "source_sample_rate": manifest["sample_rate"],
            "source_channels": manifest["channels"],
            "ast_windows": 2,
            "music_score": 0.1,
            "music_score_mean": 0.05,
            "speech_score": 0.9,
            "speech_score_mean": 0.8,
            "noise_score": 0.1,
            "noise_score_mean": 0.05,
            "music_heavy": False,
            "noise_heavy": False,
            "manifest_limit": 0,
        }
        output.write(json.dumps(row, sort_keys=True) + "\n")
    summary = {
        "status": status,
        "run_state": run_state,
        "scorer_version": "audio_manifest_ast_v1",
        "generated_at": "2026-07-16T00:00:00+00:00",
        "manifest": str(args.manifest.resolve()),
        "manifest_sha256": sha256_file(args.manifest),
        "ledger": str(args.ledger.resolve()),
        "ledger_bytes": args.ledger.stat().st_size,
        "ledger_sha256": sha256_file(args.ledger),
        "coverage_complete": len(selected) == len(rows),
        "manifest_limit": 0,
        "manifest_rows": len(rows),
        "rows": len(selected),
        "unique_manifest_ids": len(rows),
        "unique_ledger_ids": len(selected),
        "missing_manifest_ids": len(rows) - len(selected),
        "unexpected_ledger_ids": 0,
        "duplicate_manifest_ids": 0,
        "duplicate_ledger_ids": 0,
        "model_id": args.model_id,
        "model_revision": args.model_revision,
        "score_activation": "sigmoid_multilabel",
        "window_sec": args.window_sec,
        "hop_sec": args.hop_sec,
        "music_threshold": args.music_threshold,
        "noise_threshold": args.noise_threshold,
        "status_counts": {"ok": len(selected)},
        "scored_hours": round(sum(row["duration"] for row in selected) / 3600, 6),
        "rows_added_this_run": len(selected),
        "counted_hours": 0.0,
    }
    temporary = args.summary.with_name(args.summary.name + ".tmp")
    temporary.write_text(json.dumps(summary), encoding="utf-8")
    os.replace(temporary, args.summary)

progress_rows = int(os.environ.get("FAKE_AST_PROGRESS_ROWS", "0"))
if progress_rows:
    write_outputs(rows[:progress_rows], "partial", "running_checkpoint")
    if os.environ.get("FAKE_AST_APPEND_AFTER_PROGRESS") == "1":
        with args.ledger.open("a", encoding="utf-8") as output:
            output.write(json.dumps({"id": "uncheckpointed"}) + "\n")
time.sleep(float(os.environ.get("FAKE_AST_SLEEP_SEC", "0")))
exit_code = int(os.environ.get("FAKE_AST_EXIT_CODE", "0"))
if exit_code:
    raise SystemExit(exit_code)
write_outputs(rows, "complete", "finished")
'''

    @staticmethod
    def write_jsonl(path: Path, rows: list[dict]) -> None:
        path.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )

    def write_jobs(self, fingerprint_status: str = "complete") -> None:
        self.ast_pilot_job.write_text(
            json.dumps(
                {
                    "status": "complete",
                    "kind": "indicvoices_pinned_ast_pilot",
                    "model_id": "MIT/ast-finetuned-audioset-10-10-0.4593",
                    "model_revision": "f826b80d28226b62986cc218e5cec390b1096902",
                    "counted_hours": 0.0,
                    "outputs": {"rows": 1, "final_accepted_hours": 0.0},
                }
            ),
            encoding="utf-8",
        )
        self.basic_job.write_text(
            json.dumps(
                {
                    "status": "complete",
                    "kind": "post_transfer_integrity_and_quality",
                    "outputs": {
                        "quality_rows": 2,
                        "quality_ledger_sha256": sha256_file(self.basic_ledger),
                        "music_noise_status": "not_computed",
                    },
                }
            ),
            encoding="utf-8",
        )
        self.fingerprint_job.write_text(
            json.dumps(
                {
                    "status": fingerprint_status,
                    "kind": "indicvoices_exact_pcm_fingerprint_audit",
                    "counted_hours": 0.0,
                    "pid": 99999999,
                }
            ),
            encoding="utf-8",
        )

    def environment(self, **overrides: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "NEPALI_TTS_ROOT": str(self.root),
                "AST_FULL_UPSTREAM_JOB": str(self.fingerprint_job),
                "AST_PILOT_JOB": str(self.ast_pilot_job),
                "BASIC_QUALITY_JOB": str(self.basic_job),
                "AST_SCRIPT": str(self.fake_ast),
                "QUALITY_BRIDGE_SCRIPT": str(BRIDGE),
                "UV": str(self.fake_uv),
                "PYTHON": sys.executable,
                "NICE_BIN": str(shutil.which("nice")),
                "SYSCTL_BIN": str(self.fake_sysctl),
                "MEMORY_PRESSURE_BIN": str(self.fake_memory_pressure),
                "CAFFEINATE_BIN": str(self.fake_caffeinate),
                "SLEEP_GUARD_SETTLE_SEC": "0.05",
                "FAKE_CAFFEINATE_LOG": str(self.sleep_guard_log),
                "AST_FULL_POLL_SEC": "1",
                "AST_FULL_HEARTBEAT_SEC": "1",
                "AST_FULL_MIN_FREE_KIB": "0",
                "AST_FULL_MIN_MEMORY_BYTES": "0",
                "AST_FULL_MIN_FREE_MEMORY_PERCENT": "0",
                "AST_FULL_MAX_OTHER_PYTHON_RSS_KIB": "999999999",
                "AST_FULL_EXPECTED_ROWS": "2",
                "AST_FULL_EXPECTED_HOURS": "0.006667",
                "AST_FULL_EXPECTED_MANIFEST_SHA256": sha256_file(self.manifest),
                "AST_FULL_EXPECTED_AST_SCRIPT_SHA256": sha256_file(self.fake_ast),
                "AST_FULL_EXPECTED_BRIDGE_SCRIPT_SHA256": sha256_file(BRIDGE),
                "FAKE_AST_PID_FILE": str(self.ast_pid_file),
                "FAKE_AST_SLEEP_SEC": "0",
                "FAKE_AST_EXIT_CODE": "0",
                "HOST_NAME": "omacs-test.local",
                "JOB_ID": "test_ast_full_quality",
            }
        )
        environment.update(overrides)
        return environment

    @property
    def job_path(self) -> Path:
        return self.root / "jobs" / "test_ast_full_quality.json"

    def run_runner(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(RUNNER)],
            env=self.environment(**overrides),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def wait_for_active_ast(self, process: subprocess.Popen, timeout: float = 8) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and process.poll() is None:
            if self.job_path.exists():
                job = json.loads(self.job_path.read_text(encoding="utf-8"))
                if job.get("active_child_phase") == "ast_full" and job.get("active_child_pid"):
                    return job
            time.sleep(0.05)
        self.fail("runner did not enter the full AST child phase")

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

    def test_success_builds_full_quality_evidence_but_zero_accepted_hours(self):
        result = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stderr)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "complete")
        self.assertEqual(job["outputs"]["rows"], 2)
        self.assertEqual(job["outputs"]["quality_pass_rows"], 2)
        self.assertEqual(job["outputs"]["candidate_audio_hours"], 0.0)
        self.assertEqual(job["outputs"]["final_accepted_hours"], 0.0)
        self.assertIsNone(job["active_child_pid"])
        self.assertEqual(job["sleep_guard"]["bound_pid"], job["pid"])
        self.assertEqual(job["sleep_guard"]["binding"], "process_bound_caffeinate")
        self.assertEqual(
            self.sleep_guard_log.read_text(encoding="utf-8").strip(),
            f"-s -w {job['pid']}",
        )
        self.assert_pid_exits(job["sleep_guard"]["pid"])
        contract_summary = json.loads(
            (self.root / "quality" / "indicvoices_strict_quality_contract_v1" / "summary.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertTrue(contract_summary["full_quality_evidence_ready"])
        self.assertEqual(contract_summary["final_accepted_hours"], 0.0)
        self.assertFalse((self.root / "jobs" / ".omac_indicvoices_ast_full_quality.lock").exists())

    def test_pinned_ast_source_mismatch_fails_before_model_child(self):
        result = self.run_runner(AST_FULL_EXPECTED_AST_SCRIPT_SHA256="0" * 64)
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("AST scorer SHA-256", job["message"])
        self.assertFalse(self.ast_pid_file.exists())

    def test_failed_ast_child_is_terminal_and_does_not_run_bridge(self):
        result = self.run_runner(FAKE_AST_EXIT_CODE="7")
        self.assertEqual(result.returncode, 1)
        job = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("code 7", job["message"])
        self.assertIsNone(job["active_child_pid"])
        self.assertFalse(
            (self.root / "quality" / "indicvoices_strict_quality_contract_v1" / "ledger.jsonl").exists()
        )

    def test_heartbeat_exposes_only_zero_hour_validated_ast_progress(self):
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment(
                FAKE_AST_PROGRESS_ROWS="1",
                FAKE_AST_APPEND_AFTER_PROGRESS="1",
                FAKE_AST_SLEEP_SEC="30",
            ),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        job = self.wait_for_progress_status(process, "valid_checkpoint")
        progress = job["progress"]
        self.assertEqual(progress["kind"], "ast_checkpoint")
        self.assertEqual(progress["status"], "partial")
        self.assertEqual(progress["run_state"], "running_checkpoint")
        self.assertEqual(progress["rows"], 1)
        self.assertEqual(progress["expected_rows"], 2)
        self.assertEqual(progress["percent"], 50)
        self.assertEqual(progress["scored_hours"], 0.003333)
        self.assertEqual(progress["counted_hours"], 0.0)
        self.assertEqual(progress["final_accepted_hours"], 0.0)
        self.assertEqual(job["counted_hours"], 0.0)
        self.assertEqual(job["final_accepted_hours"], 0.0)

        summary_path = self.root / "quality" / "indicvoices_strict_ast_full_v1" / "summary.json"
        corrupted = json.loads(summary_path.read_text(encoding="utf-8"))
        corrupted["counted_hours"] = 1.0
        summary_path.write_text(json.dumps(corrupted), encoding="utf-8")
        ignored = self.wait_for_progress_status(
            process, "invalid_checkpoint_ignored"
        )
        self.assertEqual(ignored["progress"], progress)
        self.assertEqual(
            ignored["ignored_checkpoint_sha256"], sha256_file(summary_path)
        )

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 143, stdout + stderr)

    def test_malformed_or_stale_ast_checkpoints_are_ignored(self):
        ast_dir = self.root / "quality" / "indicvoices_strict_ast_full_v1"
        ast_dir.mkdir(parents=True)
        ledger = ast_dir / "ledger.jsonl"
        summary = ast_dir / "summary.json"
        ledger.write_text("", encoding="utf-8")
        valid_looking = {
            "status": "partial",
            "run_state": "running_checkpoint",
            "scorer_version": "audio_manifest_ast_v1",
            "generated_at": "2026-07-15T00:00:00+00:00",
            "manifest": str(self.manifest.resolve()),
            "manifest_sha256": sha256_file(self.manifest),
            "ledger": str(ledger.resolve()),
            "ledger_bytes": ledger.stat().st_size,
            "ledger_sha256": sha256_file(ledger),
            "coverage_complete": False,
            "manifest_limit": 0,
            "manifest_rows": 2,
            "rows": 0,
            "unique_manifest_ids": 2,
            "unique_ledger_ids": 0,
            "missing_manifest_ids": 2,
            "unexpected_ledger_ids": 0,
            "duplicate_manifest_ids": 0,
            "duplicate_ledger_ids": 0,
            "model_id": "MIT/ast-finetuned-audioset-10-10-0.4593",
            "model_revision": "f826b80d28226b62986cc218e5cec390b1096902",
            "score_activation": "sigmoid_multilabel",
            "window_sec": 10.0,
            "hop_sec": 5.0,
            "music_threshold": 0.5,
            "noise_threshold": 0.5,
            "status_counts": {},
            "scored_hours": 0.0,
            "rows_added_this_run": 0,
            "counted_hours": 0.0,
        }
        cases = {
            "malformed": "{not-json",
            "wrong_manifest": json.dumps(
                {**valid_looking, "manifest_sha256": "0" * 64}
            ),
            "nonzero_counted_hours": json.dumps(
                {**valid_looking, "counted_hours": 1.0}
            ),
            "wrong_ledger_hash": json.dumps(
                {**valid_looking, "ledger_sha256": "f" * 64}
            ),
        }
        for name, content in cases.items():
            with self.subTest(name=name):
                summary.write_text(content, encoding="utf-8")
                process = subprocess.Popen(
                    ["sh", str(RUNNER)],
                    env=self.environment(FAKE_AST_SLEEP_SEC="30"),
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                try:
                    job = self.wait_for_progress_status(
                        process, "invalid_checkpoint_ignored"
                    )
                    self.assertNotIn("progress", job)
                    self.assertEqual(job["counted_hours"], 0.0)
                    self.assertEqual(job["final_accepted_hours"], 0.0)
                    self.assertEqual(
                        job["ignored_checkpoint_sha256"], sha256_file(summary)
                    )
                finally:
                    if process.poll() is None:
                        process.send_signal(signal.SIGTERM)
                    stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 143, stdout + stderr)

    def test_heartbeat_advances_and_term_reaps_the_ast_child(self):
        process = subprocess.Popen(
            ["sh", str(RUNNER)],
            env=self.environment(FAKE_AST_SLEEP_SEC="30"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: process.poll() is None and process.kill())
        first = self.wait_for_active_ast(process)
        first_heartbeat = first["updated_at"]
        child_pid = int(first["active_child_pid"])

        heartbeat_advanced = False
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and process.poll() is None:
            job = json.loads(self.job_path.read_text(encoding="utf-8"))
            if job.get("updated_at") != first_heartbeat:
                heartbeat_advanced = True
                break
            time.sleep(0.1)
        self.assertTrue(heartbeat_advanced)

        process.send_signal(signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 143, stdout + stderr)
        terminal = json.loads(self.job_path.read_text(encoding="utf-8"))
        self.assertEqual(terminal["status"], "interrupted")
        self.assertIsNone(terminal["active_child_pid"])
        self.assert_pid_exits(child_pid)
        self.assertFalse((self.root / "jobs" / ".omac_indicvoices_ast_full_quality.lock").exists())


if __name__ == "__main__":
    unittest.main()
