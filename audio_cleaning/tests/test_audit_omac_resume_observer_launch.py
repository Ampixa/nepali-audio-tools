from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_omac_resume_observer_launch.py"
SPEC = importlib.util.spec_from_file_location("audit_omac_resume_observer_launch", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class AuditOmacResumeObserverLaunchTests(unittest.TestCase):
    controller_id = "controller-resume"

    def write(self, path: Path, value) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, dict):
            path.write_text(json.dumps(value), encoding="utf-8")
        else:
            path.write_text(value, encoding="utf-8")
        return path

    def state(self, version_field, version, status, configuration):
        return {
            version_field: version,
            "status": status,
            "configuration": configuration,
            "configuration_sha256": MODULE.object_hash(configuration),
            "operator_intervention_required_now": False,
            "checkpoint_promotion_authorized": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def fixture(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        watch_path = root / "watch.json"
        classification_path = root / "classification.json"
        strict_path = root / "strict.json"
        cycle_path = root / "cycle.json"
        snapshot_path = self.write(root / "snapshot.json", {"snapshot": "before"})
        policy_path = self.write(root / "policy.json", {"policy": "strict"})
        source_paths = {
            label: self.write(root / f"{label}.py", f"# {label}\n")
            for label in ("classification", "strict", "cycle")
        }

        watch = self.state(
            "watch_version",
            "omac_job_liveness_watch_v1",
            "waiting_to_retry",
            {"capture": "bounded-read-only"},
        )
        watch.update(
            {
                "attempts_completed": 21,
                "last_attempt_started_at": "2026-07-22T21:54:11+00:00",
                "last_attempt_finished_at": "2026-07-22T21:54:23+00:00",
                "last_exit_code": 75,
                "next_attempt_not_before": "2026-07-22T22:54:23+00:00",
                "snapshot": None,
            }
        )
        self.write(watch_path, watch)
        classification = self.state(
            "follower_version",
            "omac_liveness_watch_follower_v1",
            "waiting_for_watch",
            {
                "watch_state": str(watch_path),
                "expected_watch_configuration_sha256": watch["configuration_sha256"],
                "before_snapshot": str(snapshot_path),
                "expected_before_sha256": MODULE.sha256_file(snapshot_path),
                "expected_controller_id": self.controller_id,
            },
        )
        self.write(classification_path, classification)
        strict = self.state(
            "runner_version",
            "omac_liveness_strict_audit_follower_v1",
            "waiting_for_classification",
            {
                "classification_follower_state": str(classification_path),
                "expected_classification_follower_configuration_sha256": classification[
                    "configuration_sha256"
                ],
                "policy": str(policy_path),
                "expected_policy_sha256": MODULE.sha256_file(policy_path),
            },
        )
        self.write(strict_path, strict)
        cycle = self.state(
            "follower_version",
            "omac_liveness_cycle_receipt_follower_v1",
            "waiting_for_cycle_completion",
            {
                "watch_state": str(watch_path),
                "classifier_follower_state": str(classification_path),
                "strict_follower_state": str(strict_path),
                "expected_watch_configuration_sha256": watch["configuration_sha256"],
                "expected_classifier_configuration_sha256": classification[
                    "configuration_sha256"
                ],
                "expected_strict_configuration_sha256": strict["configuration_sha256"],
                "expected_policy_sha256": MODULE.sha256_file(policy_path),
            },
        )
        self.write(cycle_path, cycle)

        launch = {
            "audit_version": MODULE.LAUNCH_VERSION,
            "status": "verified_local_resume_controller_observer_chain_live",
            "expected_controller_id": self.controller_id,
            "active_remote_chain_modified": False,
            "remote_state_changed_by_launch": False,
            "checkpoint_promotion_authorized": False,
            "additional_ssh_capture_watchers_started": 0,
            "local_follower_count": 3,
            "before_snapshot": str(snapshot_path),
            "before_snapshot_sha256": MODULE.sha256_file(snapshot_path),
            "policy": {
                "path": str(policy_path),
                "sha256": MODULE.sha256_file(policy_path),
            },
            "shared_watch": {
                "state": str(watch_path),
                "configuration_sha256": watch["configuration_sha256"],
            },
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        records = {
            "classification_follower": (classification_path, classification),
            "strict_follower": (strict_path, strict),
            "cycle_follower": (cycle_path, cycle),
        }
        for label, (state_path, state_value) in records.items():
            launch[label] = {
                "state": str(state_path),
                "configuration_sha256": state_value["configuration_sha256"],
                "state_sha256_at_capture": "a" * 64,
                "source": str(source_paths[label.removesuffix("_follower")]),
                "source_sha256": MODULE.sha256_file(
                    source_paths[label.removesuffix("_follower")]
                ),
            }
        launch_path = self.write(root / "launch.json", launch)
        return {
            "root": root,
            "launch_path": launch_path,
            "watch_path": watch_path,
            "classification_path": classification_path,
            "strict_path": strict_path,
            "cycle_path": cycle_path,
            "source_paths": source_paths,
        }

    def run_audit(self, fixture):
        return MODULE.audit(
            fixture["launch_path"],
            fixture["watch_path"],
            fixture["classification_path"],
            fixture["strict_path"],
            fixture["cycle_path"],
            self.controller_id,
            fixture["root"] / "audit.json",
        )

    def test_valid_chain_is_verified_zero_hour(self):
        fixture = self.fixture()
        result = self.run_audit(fixture)
        self.assertEqual(
            result["status"], "verified_resume_controller_observer_chain_configured"
        )
        self.assertEqual(result["local_follower_count"], 3)
        self.assertEqual(result["additional_ssh_capture_watchers_started"], 0)
        self.assertEqual(result["watch_observation"]["attempts_completed"], 21)
        self.assertFalse(result["watch_observation"]["snapshot_created"])
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_additional_capture_watcher_is_rejected(self):
        fixture = self.fixture()
        launch = MODULE.load_json(fixture["launch_path"])
        launch["additional_ssh_capture_watchers_started"] = 1
        self.write(fixture["launch_path"], launch)
        with self.assertRaisesRegex(ValueError, "single-watcher contract"):
            self.run_audit(fixture)

    def test_controller_drift_is_rejected(self):
        fixture = self.fixture()
        state = MODULE.load_json(fixture["classification_path"])
        state["configuration"]["expected_controller_id"] = "old-controller"
        state["configuration_sha256"] = MODULE.object_hash(state["configuration"])
        self.write(fixture["classification_path"], state)
        launch = MODULE.load_json(fixture["launch_path"])
        launch["classification_follower"]["configuration_sha256"] = state[
            "configuration_sha256"
        ]
        self.write(fixture["launch_path"], launch)
        with self.assertRaisesRegex(ValueError, "classification controller ID mismatch"):
            self.run_audit(fixture)

    def test_source_hash_drift_is_rejected(self):
        fixture = self.fixture()
        fixture["source_paths"]["classification"].write_text("# changed\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "source hash mismatch"):
            self.run_audit(fixture)

    def test_strict_upstream_substitution_is_rejected(self):
        fixture = self.fixture()
        state = MODULE.load_json(fixture["strict_path"])
        state["configuration"]["classification_follower_state"] = str(
            fixture["root"] / "other.json"
        )
        state["configuration_sha256"] = MODULE.object_hash(state["configuration"])
        self.write(fixture["strict_path"], state)
        launch = MODULE.load_json(fixture["launch_path"])
        launch["strict_follower"]["configuration_sha256"] = state["configuration_sha256"]
        self.write(fixture["launch_path"], launch)
        with self.assertRaisesRegex(ValueError, "strict upstream path mismatch"):
            self.run_audit(fixture)

    def test_nonzero_launch_hours_are_rejected(self):
        fixture = self.fixture()
        launch = MODULE.load_json(fixture["launch_path"])
        launch["counted_hours"] = 1.0
        self.write(fixture["launch_path"], launch)
        with self.assertRaisesRegex(ValueError, "must be present and zero"):
            self.run_audit(fixture)

    def test_transient_retry_with_snapshot_is_rejected(self):
        fixture = self.fixture()
        watch = MODULE.load_json(fixture["watch_path"])
        watch["snapshot"] = {"path": "unexpected.json"}
        self.write(fixture["watch_path"], watch)
        with self.assertRaisesRegex(ValueError, "transient retry state is inconsistent"):
            self.run_audit(fixture)


if __name__ == "__main__":
    unittest.main()
