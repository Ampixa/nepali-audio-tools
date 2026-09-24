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


REPO_ROOT = Path(__file__).parents[2]
RUNNER = REPO_ROOT / "audio_cleaning" / "scripts" / "follow_omac_liveness_classification.py"
SOURCE_POLICY = (
    REPO_ROOT
    / "audio_cleaning"
    / "sources"
    / "omac_liveness_strict_audit_policy_v1.json"
)
UPSTREAM_CONFIG_SHA = "5" * 64
KINDS = {
    "same_worker_attempt_progress": "audit_remote_job_liveness_progress.py",
    "same_worker_same_attempt_continuity": "audit_remote_job_liveness_continuity.py",
    "same_worker_point_liveness": "audit_remote_job_liveness.py",
    "same_phase_retry_rollover": "audit_remote_job_liveness_rollover.py",
    "phase_transition": "audit_remote_job_liveness_phase_transition.py",
    "terminal_transfer_completion": "audit_remote_job_liveness_completion.py",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FollowOmacLivenessClassificationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.auditors = self.root / "auditors"
        self.auditors.mkdir()
        self.before_dir = self.root / "omac_job_liveness_20260721T190200Z"
        self.after_dir = self.root / "omac_job_liveness_20260722T040000Z"
        self.before_dir.mkdir()
        self.after_dir.mkdir()
        self.before = self.before_dir / "snapshot.json"
        self.after = self.after_dir / "snapshot.json"
        self.before.write_text('{"snapshot":"before"}\n', encoding="utf-8")
        self.after.write_text('{"snapshot":"after"}\n', encoding="utf-8")
        self.classification = self.root / "classification.json"
        self.upstream = self.root / "classification-follower.json"
        self.policy = self.root / "policy.json"
        self.state = self.root / "strict-follower.json"
        self.output = self.root / "strict-audit.json"
        self.child_pid = self.root / "auditor.pid"
        self.fake_auditor_source = """#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import time
from pathlib import Path

parser = argparse.ArgumentParser()
for name in (
    "snapshot", "before_snapshot", "after_snapshot", "expected_controller_id",
    "expected_stale_running_records", "max_current_activity_age_sec",
    "max_dependent_heartbeat_age_sec", "max_observation_gap_sec",
    "minimum_attempt_advance", "expected_before_phase", "expected_after_phase",
    "expected_before_manifest_sha256", "expected_after_manifest_sha256",
    "expected_final_phase", "expected_first_manifest_sha256",
    "expected_final_manifest_sha256", "output",
):
    parser.add_argument("--" + name.replace("_", "-"))
args = parser.parse_args()
mode = os.environ.get("FAKE_AUDITOR_MODE", "success")
if mode == "hang":
    Path(os.environ["FAKE_AUDITOR_PID"]).write_text(str(os.getpid()))
    while True:
        time.sleep(1)
if mode == "fail":
    raise SystemExit(9)
definitions = {
    "audit_remote_job_liveness.py": (
        "remote_job_liveness_audit_v1",
        "verified_live_transfer_with_stale_superseded_records",
    ),
    "audit_remote_job_liveness_continuity.py": (
        "remote_job_liveness_continuity_audit_v1",
        "verified_same_attempt_rsync_continuity",
    ),
    "audit_remote_job_liveness_progress.py": (
        "remote_job_liveness_progress_audit_v1",
        "verified_retry_progress_with_active_rsync",
    ),
    "audit_remote_job_liveness_rollover.py": (
        "remote_job_liveness_rollover_audit_v1",
        "verified_serialized_transfer_rollover",
    ),
    "audit_remote_job_liveness_phase_transition.py": (
        "remote_job_liveness_phase_transition_audit_v1",
        "verified_serialized_transfer_phase_transition",
    ),
    "audit_remote_job_liveness_completion.py": (
        "remote_job_liveness_completion_audit_v1",
        "verified_serialized_transfer_completion",
    ),
}
version, status = definitions[Path(__file__).name]
digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
value = {
    "audit_version": version,
    "status": status,
    "controller_id": args.expected_controller_id,
    "operator_intervention_required_now": False,
    "candidate_audio_hours": 0.0,
    "counted_hours": 0.0,
    "final_accepted_hours": 1.0 if mode == "nonzero" else 0.0,
}
if args.snapshot:
    snapshot = Path(args.snapshot).resolve()
    value.update(snapshot=str(snapshot), snapshot_sha256=digest(snapshot))
else:
    before = Path(args.before_snapshot).resolve()
    after = Path(args.after_snapshot).resolve()
    value.update(
        before_snapshot=str(before),
        before_snapshot_sha256=digest(before),
        after_snapshot=str(after),
        after_snapshot_sha256=digest(after),
    )
if Path(__file__).name == "audit_remote_job_liveness_completion.py":
    value["full_transfer_completion_verified"] = mode != "bad_completion"
if mode == "promotion":
    value["checkpoint_promotion_authorized"] = True
Path(args.output).write_text(json.dumps(value) + "\\n")
"""
        for filename in KINDS.values():
            auditor = self.auditors / filename
            auditor.write_text(self.fake_auditor_source, encoding="utf-8")
            auditor.chmod(0o755)
        policy = json.loads(SOURCE_POLICY.read_text(encoding="utf-8"))
        for record in policy["auditors"].values():
            record["sha256"] = sha256(self.auditors / record["filename"])
        self.policy.write_text(json.dumps(policy) + "\n", encoding="utf-8")
        self.write_classification("same_worker_point_liveness")
        self.write_upstream("classification_succeeded")

    def environment(self, **changes: str) -> dict[str, str]:
        environment = os.environ.copy()
        environment.update(
            {
                "FAKE_AUDITOR_MODE": "success",
                "FAKE_AUDITOR_PID": str(self.child_pid),
            }
        )
        environment.update(changes)
        return environment

    def command(
        self,
        *,
        state: Path | None = None,
        output: Path | None = None,
        poll: float = 0.02,
        max_wait: float = 2,
        timeout: float = 2,
    ) -> list[str]:
        return [
            sys.executable,
            str(RUNNER),
            "--classification-follower-state",
            str(self.upstream),
            "--expected-classification-follower-configuration-sha256",
            UPSTREAM_CONFIG_SHA,
            "--policy",
            str(self.policy),
            "--expected-policy-sha256",
            sha256(self.policy),
            "--auditor-directory",
            str(self.auditors),
            "--output",
            str(output or self.output),
            "--state",
            str(state or self.state),
            "--poll-interval-sec",
            str(poll),
            "--max-wait-sec",
            str(max_wait),
            "--auditor-timeout-sec",
            str(timeout),
        ]

    def write_classification(
        self, kind: str, *, gap: float = 3600, promotion: bool = False
    ) -> None:
        details = {"phase": "v2"}
        if kind == "phase_transition":
            details = {"before_phase": "v1", "after_phase": "v2"}
        elif kind == "terminal_transfer_completion":
            details = {"before_phase": "v2", "after_phase": "complete"}
        value = {
            "classification_version": (
                "remote_job_liveness_transition_classification_v1"
            ),
            "status": "classified_transition_candidate_strict_audit_required",
            "before_snapshot": str(self.before.resolve()),
            "before_snapshot_sha256": sha256(self.before),
            "after_snapshot": str(self.after.resolve()),
            "after_snapshot_sha256": sha256(self.after),
            "observation_gap_sec": gap,
            "controller_id": "k2_to_omac_controller_20260715",
            "transition_kind": kind,
            "transition_details": details,
            "recommended_auditor": KINDS[kind],
            "strict_audit_required": True,
            "checkpoint_promotion_authorized": promotion,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        self.classification.write_text(json.dumps(value) + "\n", encoding="utf-8")

    def write_upstream(self, status: str) -> None:
        value = {
            "follower_version": "omac_liveness_watch_follower_v1",
            "status": status,
            "configuration_sha256": UPSTREAM_CONFIG_SHA,
            "updated_at": "2026-07-22T04:00:01+00:00",
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        if status == "classification_succeeded":
            classification = json.loads(self.classification.read_text(encoding="utf-8"))
            value["classification"] = {
                "path": str(self.classification.resolve()),
                "sha256": sha256(self.classification),
                "transition_kind": classification["transition_kind"],
                "recommended_auditor": classification["recommended_auditor"],
                "strict_audit_required": True,
                "checkpoint_promotion_authorized": False,
            }
        if status in {
            "watch_terminal_without_capture",
            "wait_deadline_exhausted",
            "fatal_follower_failure",
            "classifier_timeout",
        }:
            value["last_exit_code"] = 75
        temporary = self.upstream.with_suffix(".tmp")
        temporary.write_text(json.dumps(value) + "\n", encoding="utf-8")
        temporary.replace(self.upstream)

    def run_follower(
        self,
        *,
        environment: dict[str, str] | None = None,
        state: Path | None = None,
        output: Path | None = None,
        timeout: float = 2,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(state=state, output=output, timeout=timeout),
            env=environment or self.environment(),
            text=True,
            capture_output=True,
            timeout=6,
            check=False,
        )

    @staticmethod
    def cleanup_process(process: subprocess.Popen[str]) -> None:
        if process.poll() is None:
            process.kill()
        process.communicate()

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

    def wait_for_state(self, status: str, timeout: float = 3) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.state.exists():
                try:
                    value = json.loads(self.state.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    time.sleep(0.02)
                    continue
                if value.get("status") == status:
                    return value
            time.sleep(0.02)
        raise AssertionError(f"state did not reach {status}")

    def test_all_six_routes_run_the_exact_pinned_auditor(self):
        for index, kind in enumerate(KINDS):
            with self.subTest(kind=kind):
                state = self.root / f"state-{index}.json"
                output = self.root / f"audit-{index}.json"
                self.write_classification(kind)
                self.write_upstream("classification_succeeded")
                result = self.run_follower(state=state, output=output)
                self.assertEqual(result.returncode, 0, result.stderr)
                follower = json.loads(state.read_text(encoding="utf-8"))
                self.assertEqual(follower["status"], "strict_audit_succeeded")
                self.assertEqual(follower["transition_kind"], kind)
                self.assertFalse(follower["checkpoint_promotion_authorized"])
                self.assertEqual(follower["final_accepted_hours"], 0.0)
                self.assertEqual(
                    follower["strict_audit"]["full_transfer_completion_verified"],
                    kind == "terminal_transfer_completion",
                )

    def test_waiting_upstream_then_success(self):
        self.write_upstream("waiting_for_watch")
        process = subprocess.Popen(
            self.command(),
            env=self.environment(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_state("waiting_for_classification")
        self.write_upstream("classification_succeeded")
        stdout, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 0, stdout + stderr)

    def test_policy_hash_is_rechecked_after_wait(self):
        self.write_upstream("waiting_for_watch")
        process = subprocess.Popen(
            self.command(),
            env=self.environment(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_state("waiting_for_classification")
        self.policy.write_text(
            self.policy.read_text(encoding="utf-8") + "\n", encoding="utf-8"
        )
        self.write_upstream("classification_succeeded")
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 2)
        self.assertIn("policy hash mismatch", self.state.read_text(encoding="utf-8"))

    def test_auditor_hash_is_rechecked_after_wait(self):
        self.write_upstream("waiting_for_watch")
        process = subprocess.Popen(
            self.command(),
            env=self.environment(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_state("waiting_for_classification")
        selected = self.auditors / KINDS["same_worker_point_liveness"]
        selected.write_text(
            selected.read_text(encoding="utf-8") + "\n", encoding="utf-8"
        )
        self.write_upstream("classification_succeeded")
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 2)
        self.assertIn("source hash mismatch", self.state.read_text(encoding="utf-8"))

    def test_nonzero_and_promotion_outputs_are_rejected(self):
        for index, mode in enumerate(("nonzero", "promotion")):
            with self.subTest(mode=mode):
                state = self.root / f"invalid-state-{index}.json"
                output = self.root / f"invalid-output-{index}.json"
                result = self.run_follower(
                    environment=self.environment(FAKE_AUDITOR_MODE=mode),
                    state=state,
                    output=output,
                )
                self.assertEqual(result.returncode, 2)
                self.assertFalse(output.exists())
                value = json.loads(state.read_text(encoding="utf-8"))
                self.assertEqual(value["status"], "fatal_follower_failure")
                self.assertEqual(value["final_accepted_hours"], 0.0)

    def test_completion_requires_explicit_completion_flag(self):
        self.write_classification("terminal_transfer_completion")
        self.write_upstream("classification_succeeded")
        result = self.run_follower(
            environment=self.environment(FAKE_AUDITOR_MODE="bad_completion")
        )
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.output.exists())

    def test_classification_policy_gap_and_promotion_are_rejected(self):
        for index, changes in enumerate(
            ({"gap": 720001, "promotion": False}, {"gap": 3600, "promotion": True})
        ):
            with self.subTest(changes=changes):
                state = self.root / f"classification-state-{index}.json"
                output = self.root / f"classification-output-{index}.json"
                self.write_classification("same_worker_point_liveness", **changes)
                self.write_upstream("classification_succeeded")
                result = self.run_follower(state=state, output=output)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(output.exists())

    def test_upstream_terminal_state_is_zero_hour_transient(self):
        self.write_upstream("wait_deadline_exhausted")
        result = self.run_follower()
        self.assertEqual(result.returncode, 75)
        value = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(value["status"], "upstream_terminal_without_classification")
        self.assertEqual(value["final_accepted_hours"], 0.0)

    def test_duplicate_follower_is_locked_and_signal_is_resumable(self):
        self.write_upstream("waiting_for_watch")
        first = subprocess.Popen(
            self.command(),
            env=self.environment(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, first)
        self.wait_for_state("waiting_for_classification")
        second = subprocess.run(
            self.command(),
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
        self.assertEqual(
            json.loads(self.state.read_text(encoding="utf-8"))["status"],
            "interrupted",
        )

    def test_auditor_timeout_reaps_child(self):
        result = self.run_follower(
            environment=self.environment(FAKE_AUDITOR_MODE="hang"), timeout=0.5
        )
        self.assertEqual(result.returncode, 124)
        self.assertFalse(self.output.exists())
        self.assert_pid_exits(int(self.child_pid.read_text(encoding="utf-8")))

    def test_signal_during_auditor_reaps_child_and_removes_output(self):
        process = subprocess.Popen(
            self.command(timeout=30),
            env=self.environment(FAKE_AUDITOR_MODE="hang"),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not self.child_pid.exists():
            time.sleep(0.02)
        self.assertTrue(self.child_pid.exists())
        child_pid = int(self.child_pid.read_text(encoding="utf-8"))
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 143)
        self.assert_pid_exits(child_pid)
        self.assertFalse(self.output.exists())

    def test_existing_output_and_configuration_drift_fail_closed(self):
        self.output.write_text("existing\n", encoding="utf-8")
        result = self.run_follower()
        self.assertEqual(result.returncode, 2)
        original = self.state.read_bytes()
        changed = subprocess.run(
            self.command(poll=0.03),
            env=self.environment(),
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(changed.returncode, 2)
        self.assertIn("configuration changed", changed.stderr)
        self.assertEqual(self.state.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
