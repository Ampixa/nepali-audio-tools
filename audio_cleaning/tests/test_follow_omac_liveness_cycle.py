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
FOLLOWER = REPO_ROOT / "audio_cleaning" / "scripts" / "follow_omac_liveness_cycle.py"
SOURCE_POLICY = (
    REPO_ROOT
    / "audio_cleaning"
    / "sources"
    / "omac_liveness_strict_audit_policy_v1.json"
)
WATCH_CONFIG_SHA = "c" * 64
CLASSIFIER_CONFIG_SHA = "5" * 64
STRICT_CONFIG_SHA = "6" * 64
KINDS = (
    "same_worker_attempt_progress",
    "same_worker_same_attempt_continuity",
    "same_worker_point_liveness",
    "same_phase_retry_rollover",
    "phase_transition",
    "terminal_transfer_completion",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FollowOmacLivenessCycleTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.before_dir = self.root / "omac_job_liveness_20260721T190200Z"
        self.after_dir = self.root / "omac_job_liveness_20260722T040000Z"
        self.before_dir.mkdir()
        self.after_dir.mkdir()
        self.before = self.before_dir / "snapshot.json"
        self.after = self.after_dir / "snapshot.json"
        self.before.write_text('{"snapshot":"before"}\n', encoding="utf-8")
        self.after.write_text(
            json.dumps(
                {
                    "snapshot_version": "remote_job_liveness_snapshot_v1",
                    "status": "captured_read_only_job_liveness",
                    "host": "omacs-test.local",
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self.policy = self.root / "policy.json"
        self.policy.write_bytes(SOURCE_POLICY.read_bytes())
        self.classification = self.root / "classification.json"
        self.strict_audit = self.root / "strict-audit.json"
        self.watch_state = self.root / "watch.json"
        self.classifier_state = self.root / "classifier.json"
        self.strict_state = self.root / "strict.json"
        self.receipt = self.root / "receipt.json"
        self.state = self.root / "receipt-follower.json"
        self.write_success_cycle("same_worker_point_liveness")

    def command(
        self,
        *,
        state: Path | None = None,
        receipt: Path | None = None,
        poll: float = 0.02,
        max_wait: float = 2,
    ) -> list[str]:
        return [
            sys.executable,
            str(FOLLOWER),
            "--watch-state",
            str(self.watch_state),
            "--expected-watch-configuration-sha256",
            WATCH_CONFIG_SHA,
            "--classifier-follower-state",
            str(self.classifier_state),
            "--expected-classifier-configuration-sha256",
            CLASSIFIER_CONFIG_SHA,
            "--strict-follower-state",
            str(self.strict_state),
            "--expected-strict-configuration-sha256",
            STRICT_CONFIG_SHA,
            "--policy",
            str(self.policy),
            "--expected-policy-sha256",
            sha256(self.policy),
            "--receipt",
            str(receipt or self.receipt),
            "--state",
            str(state or self.state),
            "--poll-interval-sec",
            str(poll),
            "--max-wait-sec",
            str(max_wait),
        ]

    def write_json_atomic(self, path: Path, value: dict) -> None:
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(value) + "\n", encoding="utf-8")
        temporary.replace(path)

    def write_success_cycle(self, kind: str) -> None:
        policy = json.loads(self.policy.read_text(encoding="utf-8"))
        classification = {
            "classification_version": (
                "remote_job_liveness_transition_classification_v1"
            ),
            "status": "classified_transition_candidate_strict_audit_required",
            "before_snapshot": str(self.before.resolve()),
            "before_snapshot_sha256": sha256(self.before),
            "after_snapshot": str(self.after.resolve()),
            "after_snapshot_sha256": sha256(self.after),
            "controller_id": "k2_to_omac_controller_20260715",
            "transition_kind": kind,
            "strict_audit_required": True,
            "checkpoint_promotion_authorized": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        self.write_json_atomic(self.classification, classification)
        audit_policy = policy["auditors"][kind]
        audit = {
            "audit_version": audit_policy["audit_version"],
            "status": audit_policy["success_status"],
            "controller_id": classification["controller_id"],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        if kind == "same_worker_point_liveness":
            audit.update(
                snapshot=str(self.after.resolve()),
                snapshot_sha256=sha256(self.after),
            )
        else:
            audit.update(
                before_snapshot=str(self.before.resolve()),
                before_snapshot_sha256=sha256(self.before),
                after_snapshot=str(self.after.resolve()),
                after_snapshot_sha256=sha256(self.after),
            )
        if kind == "terminal_transfer_completion":
            audit["full_transfer_completion_verified"] = True
        self.write_json_atomic(self.strict_audit, audit)
        watch = {
            "watch_version": "omac_job_liveness_watch_v1",
            "status": "capture_succeeded",
            "configuration_sha256": WATCH_CONFIG_SHA,
            "snapshot": {
                "path": str(self.after.resolve()),
                "sha256": sha256(self.after),
            },
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        classifier = {
            "follower_version": "omac_liveness_watch_follower_v1",
            "status": "classification_succeeded",
            "configuration_sha256": CLASSIFIER_CONFIG_SHA,
            "classification": {
                "path": str(self.classification.resolve()),
                "sha256": sha256(self.classification),
                "transition_kind": kind,
                "checkpoint_promotion_authorized": False,
            },
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        strict = {
            "runner_version": "omac_liveness_strict_audit_follower_v1",
            "status": "strict_audit_succeeded",
            "configuration_sha256": STRICT_CONFIG_SHA,
            "classification_path": str(self.classification.resolve()),
            "classification_sha256": sha256(self.classification),
            "transition_kind": kind,
            "strict_audit": {
                "path": str(self.strict_audit.resolve()),
                "sha256": sha256(self.strict_audit),
                "transition_kind": kind,
                "full_transfer_completion_verified": (
                    kind == "terminal_transfer_completion"
                ),
                "checkpoint_promotion_authorized": False,
            },
            "checkpoint_promotion_authorized": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        self.write_json_atomic(self.watch_state, watch)
        self.write_json_atomic(self.classifier_state, classifier)
        self.write_json_atomic(self.strict_state, strict)

    def write_waiting_cycle(self) -> None:
        self.write_json_atomic(
            self.watch_state,
            {
                "watch_version": "omac_job_liveness_watch_v1",
                "status": "waiting_to_retry",
                "configuration_sha256": WATCH_CONFIG_SHA,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        self.write_json_atomic(
            self.classifier_state,
            {
                "follower_version": "omac_liveness_watch_follower_v1",
                "status": "waiting_for_watch",
                "configuration_sha256": CLASSIFIER_CONFIG_SHA,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        self.write_json_atomic(
            self.strict_state,
            {
                "runner_version": "omac_liveness_strict_audit_follower_v1",
                "status": "waiting_for_classification",
                "configuration_sha256": STRICT_CONFIG_SHA,
                "checkpoint_promotion_authorized": False,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )

    def run_follower(
        self,
        *,
        state: Path | None = None,
        receipt: Path | None = None,
        max_wait: float = 2,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(state=state, receipt=receipt, max_wait=max_wait),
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

    def test_all_six_routes_seal_cross_bound_zero_hour_receipts(self):
        for index, kind in enumerate(KINDS):
            with self.subTest(kind=kind):
                state = self.root / f"state-{index}.json"
                receipt = self.root / f"receipt-{index}.json"
                self.write_success_cycle(kind)
                result = self.run_follower(state=state, receipt=receipt)
                self.assertEqual(result.returncode, 0, result.stderr)
                value = json.loads(receipt.read_text(encoding="utf-8"))
                self.assertEqual(value["transition_kind"], kind)
                self.assertTrue(value["strict_audit_verified"])
                self.assertFalse(value["checkpoint_promotion_authorized"])
                self.assertEqual(value["final_accepted_hours"], 0.0)
                self.assertEqual(
                    value["full_transfer_completion_verified"],
                    kind == "terminal_transfer_completion",
                )

    def test_waiting_cycle_then_success(self):
        self.write_waiting_cycle()
        process = subprocess.Popen(
            self.command(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_state("waiting_for_cycle_completion")
        self.write_success_cycle("same_worker_point_liveness")
        stdout, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 0, stdout + stderr)
        self.assertTrue(self.receipt.exists())

    def test_policy_hash_is_rechecked_after_wait(self):
        self.write_waiting_cycle()
        process = subprocess.Popen(
            self.command(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, process)
        self.wait_for_state("waiting_for_cycle_completion")
        self.policy.write_text(
            self.policy.read_text(encoding="utf-8") + "\n", encoding="utf-8"
        )
        self.write_success_cycle("same_worker_point_liveness")
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 2)
        self.assertFalse(self.receipt.exists())

    def test_snapshot_classification_and_audit_hash_drift_fail_closed(self):
        mutations = ("watch", "classification", "audit")
        for index, mutation in enumerate(mutations):
            with self.subTest(mutation=mutation):
                state = self.root / f"drift-state-{index}.json"
                receipt = self.root / f"drift-receipt-{index}.json"
                self.write_success_cycle("same_worker_point_liveness")
                if mutation == "watch":
                    value = json.loads(self.watch_state.read_text(encoding="utf-8"))
                    value["snapshot"]["sha256"] = "0" * 64
                    self.write_json_atomic(self.watch_state, value)
                elif mutation == "classification":
                    value = json.loads(self.classifier_state.read_text(encoding="utf-8"))
                    value["classification"]["sha256"] = "0" * 64
                    self.write_json_atomic(self.classifier_state, value)
                else:
                    value = json.loads(self.strict_state.read_text(encoding="utf-8"))
                    value["strict_audit"]["sha256"] = "0" * 64
                    self.write_json_atomic(self.strict_state, value)
                result = self.run_follower(state=state, receipt=receipt)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(receipt.exists())

    def test_nonzero_and_promotion_states_fail_closed(self):
        mutations = ("classification_promotion", "strict_nonzero", "strict_promotion")
        for index, mutation in enumerate(mutations):
            with self.subTest(mutation=mutation):
                state = self.root / f"invalid-state-{index}.json"
                receipt = self.root / f"invalid-receipt-{index}.json"
                self.write_success_cycle("same_worker_point_liveness")
                if mutation == "classification_promotion":
                    value = json.loads(self.classification.read_text(encoding="utf-8"))
                    value["checkpoint_promotion_authorized"] = True
                    self.write_json_atomic(self.classification, value)
                    classifier = json.loads(
                        self.classifier_state.read_text(encoding="utf-8")
                    )
                    classifier["classification"]["sha256"] = sha256(self.classification)
                    self.write_json_atomic(self.classifier_state, classifier)
                elif mutation == "strict_nonzero":
                    value = json.loads(self.strict_audit.read_text(encoding="utf-8"))
                    value["final_accepted_hours"] = 1.0
                    self.write_json_atomic(self.strict_audit, value)
                    strict = json.loads(self.strict_state.read_text(encoding="utf-8"))
                    strict["strict_audit"]["sha256"] = sha256(self.strict_audit)
                    self.write_json_atomic(self.strict_state, strict)
                else:
                    value = json.loads(self.strict_state.read_text(encoding="utf-8"))
                    value["checkpoint_promotion_authorized"] = True
                    self.write_json_atomic(self.strict_state, value)
                result = self.run_follower(state=state, receipt=receipt)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(receipt.exists())

    def test_terminal_completion_flag_mismatch_fails_closed(self):
        self.write_success_cycle("terminal_transfer_completion")
        value = json.loads(self.strict_audit.read_text(encoding="utf-8"))
        value["full_transfer_completion_verified"] = False
        self.write_json_atomic(self.strict_audit, value)
        strict = json.loads(self.strict_state.read_text(encoding="utf-8"))
        strict["strict_audit"]["sha256"] = sha256(self.strict_audit)
        self.write_json_atomic(self.strict_state, strict)
        result = self.run_follower()
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.receipt.exists())

    def test_upstream_terminal_state_is_zero_hour_transient(self):
        self.write_waiting_cycle()
        watch = json.loads(self.watch_state.read_text(encoding="utf-8"))
        watch.update(status="attempts_exhausted", last_exit_code=75)
        self.write_json_atomic(self.watch_state, watch)
        result = self.run_follower()
        self.assertEqual(result.returncode, 75)
        value = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(value["status"], "upstream_terminal_without_receipt")
        self.assertEqual(value["final_accepted_hours"], 0.0)

    def test_duplicate_follower_is_locked_and_signal_is_resumable(self):
        self.write_waiting_cycle()
        first = subprocess.Popen(
            self.command(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup_process, first)
        self.wait_for_state("waiting_for_cycle_completion")
        second = subprocess.run(
            self.command(),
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

    def test_deadline_exhaustion_is_zero_hour(self):
        self.write_waiting_cycle()
        result = self.run_follower(max_wait=0.05)
        self.assertEqual(result.returncode, 75)
        value = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(value["status"], "wait_deadline_exhausted")
        self.assertEqual(value["final_accepted_hours"], 0.0)

    def test_existing_receipt_and_configuration_drift_fail_closed(self):
        self.receipt.write_text("existing\n", encoding="utf-8")
        result = self.run_follower()
        self.assertEqual(result.returncode, 2)
        original = self.state.read_bytes()
        changed = subprocess.run(
            self.command(poll=0.03),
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
