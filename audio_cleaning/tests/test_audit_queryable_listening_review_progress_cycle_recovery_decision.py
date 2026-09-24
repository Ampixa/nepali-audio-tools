from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import (
    test_audit_queryable_listening_review_progress_cycle_recovery,
)


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
recovery_test = test_audit_queryable_listening_review_progress_cycle_recovery


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_script(
    "audit_queryable_listening_review_progress_cycle_recovery_decision"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressCycleRecoveryDecisionAuditorTest(
    unittest.TestCase
):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_source_pins(self, path: Path) -> Path:
        return self.write_json(
            path,
            {
                "version": auditor.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in auditor.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(self, root: Path) -> tuple[dict, object]:
        fixture = recovery_test.QueryableListeningReviewProgressCycleRecoveryAuditorTest()
        case = fixture.write_case(root)
        case.update(
            {
                "decision_source_pins": self.write_source_pins(
                    root / "recovery-decision-auditor-pins.json"
                ),
                "decision": root / "recovery-decision.json",
                "decision_audit": root / "recovery-decision.audit.json",
            }
        )
        return case, fixture

    def write_decision(
        self,
        case: dict,
        *,
        status: str = "draft_not_approved",
        mutate=None,
    ) -> dict:
        report = json.loads(case["recovery_output"].read_text(encoding="utf-8"))
        decision_class = auditor.STATE_DECISION_CLASSES[report["recovery_state"]]
        decision = {
            "version": auditor.DECISION_VERSION,
            "decision_id": f"recovery-decision-{report['recovery_state']}",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "recovery_audit": {
                "path": str(case["recovery_output"].resolve()),
                "sha256": sha256_file(case["recovery_output"]),
            },
            "recovery_state": report["recovery_state"],
            "decision_class": decision_class,
            "decision_status": status,
            "owner_role": "review_operations_owner",
            "review": None,
            "scope": {
                "history_root": report["inputs"]["history_root"]["path"],
                "cycle_output_root": report["inputs"]["cycle_output_root"]["path"],
                "cycle_lock": report["cycle_lock"]["path"],
            },
            "required_preconditions": auditor.REQUIRED_PRECONDITIONS[decision_class],
            "prohibited_actions": auditor.PROHIBITED_ACTIONS,
            "mutation_authorized": False,
            "automatic_recovery_authorized": False,
            "automatic_deletion_authorized": False,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        if status == "reviewed_no_mutation_authorized":
            decision["review"] = {
                "reviewed_at": datetime.now(timezone.utc).isoformat(),
                "reviewer_role": "review_operations_owner",
                "review_reference": "incident-review-0001",
            }
        if mutate is not None:
            mutate(decision)
        self.write_json(case["decision"], decision)
        return decision

    def call(
        self,
        case: dict,
        *,
        recovery_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return auditor.build(
            case["decision"],
            case["recovery_output"],
            recovery_hash or sha256_file(case["recovery_output"]),
            case["decision_source_pins"],
            source_pins_hash or sha256_file(case["decision_source_pins"]),
            case["decision_audit"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production queryable listening review progress cycle recovery decision audit"
        )
        return result

    def create_recovery_state(self, case: dict, fixture, state: str) -> None:
        runner_fixture = recovery_test.runner_test.QueryableListeningReviewProgressCycleRunnerTest()
        if state in {
            "clean_complete_cycle",
            "active_cycle_finalizing",
            "stale_lock_after_complete_cycle",
            "unresolved_lock_after_complete_cycle",
            "invalid_cycle_completion_evidence",
        }:
            fixture.run_progress_cycle(case)
        if state in {
            "active_cycle_finalizing",
            "active_incomplete_cycle",
            "stale_lock_after_complete_cycle",
            "stale_lock_incomplete_cycle",
        }:
            fixture.write_lock_owner(case)
        if state in {
            "stale_lock_after_complete_cycle",
            "stale_lock_incomplete_cycle",
        }:
            owner_path = (
                case["history_root"].parent
                / f".{case['history_root'].name}.progress-cycle.lock"
                / auditor.recovery_auditor.cycle_runner.LOCK_OWNER_FILENAME
            )
            owner = json.loads(owner_path.read_text(encoding="utf-8"))
            owner["pid"] = 2_147_483_647
            self.write_json(owner_path, owner)
        if state in {
            "unresolved_lock_after_complete_cycle",
            "unresolved_locked_cycle",
        }:
            (
                case["history_root"].parent
                / f".{case['history_root'].name}.progress-cycle.lock"
            ).mkdir()
        if state == "orphan_incomplete_cycle_output":
            case["progress_cycle_output"].mkdir()
            (case["progress_cycle_output"] / "partial.json").write_text(
                "{}\n", encoding="utf-8"
            )
        if state == "orphan_terminal_progress_report":
            fixture.run_progress_cycle(case)
            runner_fixture.advance_output(case, 2)
            fixture.run_progress_cycle(case)
            (case["history_root"] / "continuity-000001-000002.json").unlink()
            runner_fixture.advance_output(case, 3)
        if state == "invalid_cycle_completion_evidence":
            summary_path = (
                case["progress_cycle_output"]
                / auditor.recovery_auditor.cycle_runner.SUMMARY_FILENAME
            )
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            summary["counted_hours"] = 1.0
            self.write_json(summary_path, summary)
        if state == "invalid_progress_history":
            (case["history_root"] / "notes.json").write_text(
                "{}\n", encoding="utf-8"
            )

    def test_clean_complete_draft_is_valid_zero_hour_triage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case, fixture = self.write_case(Path(temp_dir))
            fixture.run_progress_cycle(case)
            fixture.run_case(case)
            self.write_decision(case)
            result = self.run_case(case)
            persisted = json.loads(case["decision_audit"].read_text(encoding="utf-8"))

        self.assertEqual(result, persisted)
        self.assertEqual(result["recovery_state"], "clean_complete_cycle")
        self.assertEqual(result["decision_class"], "retain_verified_cycle_evidence")
        self.assertEqual(result["decision_status"], "draft_not_approved")
        self.assertFalse(result["mutation_authorized"])
        self.assertFalse(result["automatic_recovery_authorized"])
        self.assertFalse(result["automatic_deletion_authorized"])
        self.assertFalse(result["ready_for_manual_mutation"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_reviewed_decision_still_authorizes_no_mutation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case, fixture = self.write_case(Path(temp_dir))
            fixture.run_case(case)
            self.write_decision(case, status="reviewed_no_mutation_authorized")
            result = self.run_case(case)

        self.assertEqual(result["decision_status"], "reviewed_no_mutation_authorized")
        self.assertFalse(result["ready_for_manual_mutation"])
        self.assertFalse(result["requires_separate_execution_authorization"])

    def test_every_recovery_state_maps_to_one_exact_decision_class(self):
        for state, expected_class in auditor.STATE_DECISION_CLASSES.items():
            with self.subTest(state=state):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case, fixture = self.write_case(Path(temp_dir))
                    self.create_recovery_state(case, fixture, state)
                    recovery = fixture.run_case(case)
                    self.assertEqual(recovery["recovery_state"], state)
                    self.write_decision(case)
                    result = self.run_case(case)

                self.assertEqual(result["decision_class"], expected_class)
                self.assertEqual(
                    result["requires_separate_execution_authorization"],
                    expected_class == "request_manual_recovery_plan",
                )

    def test_state_class_scope_and_policy_tampering_fail_closed(self):
        mutations = (
            (
                "state",
                lambda value: value.__setitem__(
                    "recovery_state", "invalid_progress_history"
                ),
                "state or class mismatch",
            ),
            (
                "class",
                lambda value: value.__setitem__(
                    "decision_class", "preserve_and_escalate"
                ),
                "state or class mismatch",
            ),
            (
                "scope",
                lambda value: value["scope"].__setitem__(
                    "cycle_output_root", "/tmp/wrong"
                ),
                "scope mismatch",
            ),
            (
                "preconditions",
                lambda value: value.__setitem__(
                    "required_preconditions", ["wrong_precondition"]
                ),
                "preconditions mismatch",
            ),
            (
                "prohibited_actions",
                lambda value: value.__setitem__("prohibited_actions", []),
                "prohibited actions mismatch",
            ),
            (
                "mutation_authorized",
                lambda value: value.__setitem__("mutation_authorized", True),
                "must be false",
            ),
            (
                "automatic_recovery",
                lambda value: value.__setitem__(
                    "automatic_recovery_authorized", True
                ),
                "must be false",
            ),
            (
                "automatic_deletion",
                lambda value: value.__setitem__(
                    "automatic_deletion_authorized", True
                ),
                "must be false",
            ),
            (
                "hours",
                lambda value: value.__setitem__("counted_hours", 1.0),
                "must be exactly zero",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case, fixture = self.write_case(Path(temp_dir))
                    fixture.run_case(case)
                    self.write_decision(case, mutate=mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["decision_audit"].exists())

    def test_resigned_recovery_report_cannot_override_recomputed_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case, fixture = self.write_case(Path(temp_dir))
            fixture.run_case(case)
            report = json.loads(case["recovery_output"].read_text(encoding="utf-8"))
            report.update(
                {
                    "recovery_state": "invalid_progress_history",
                    "requires_operator_inspection": True,
                    "safe_next_action": "quarantine_and_investigate_history_without_deletion",
                }
            )
            self.write_json(case["recovery_output"], report)
            self.write_decision(case)
            with mock.patch.object(
                auditor, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(ValueError, "classification mismatch"):
                    self.call(case)

        self.assertFalse(case["decision_audit"].exists())

    def test_changed_assessed_root_after_recovery_audit_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case, fixture = self.write_case(Path(temp_dir))
            fixture.run_case(case)
            self.write_decision(case)
            (case["history_root"] / "notes.json").write_text(
                "{}\n", encoding="utf-8"
            )
            with mock.patch.object(
                auditor, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(ValueError, "history changed after audit"):
                    self.call(case)

        self.assertFalse(case["decision_audit"].exists())

    def test_assessed_root_change_during_publication_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case, fixture = self.write_case(root)
            fixture.run_case(case)
            self.write_decision(case)
            original_rename = auditor.os.rename
            rename_count = 0

            def rename_then_change(source, destination):
                nonlocal rename_count
                original_rename(source, destination)
                rename_count += 1
                if rename_count == 1:
                    (case["history_root"] / "notes.json").write_text(
                        "{}\n", encoding="utf-8"
                    )

            with (
                mock.patch.object(
                    auditor, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    auditor.os, "rename", side_effect=rename_then_change
                ),
            ):
                with self.assertRaisesRegex(ValueError, "history changed after audit"):
                    self.call(case)

            self.assertFalse(case["decision_audit"].exists())
            self.assertEqual(
                list(root.glob(".recovery-decision.audit.json.candidate-*")), []
            )

    def test_review_status_time_and_identity_are_exact(self):
        mutations = (
            (
                "draft_review",
                "draft_not_approved",
                lambda value: value.__setitem__("review", {}),
                "cannot contain review",
            ),
            (
                "review_missing",
                "reviewed_no_mutation_authorized",
                lambda value: value.__setitem__("review", None),
                "review keys mismatch",
            ),
            (
                "review_time",
                "reviewed_no_mutation_authorized",
                lambda value: value["review"].__setitem__(
                    "reviewed_at", "2000-01-01T00:00:00+00:00"
                ),
                "review predates decision",
            ),
            (
                "review_role",
                "reviewed_no_mutation_authorized",
                lambda value: value["review"].__setitem__(
                    "reviewer_role", "executor"
                ),
                "review identity mismatch",
            ),
            (
                "status",
                "draft_not_approved",
                lambda value: value.__setitem__("decision_status", "approved"),
                "status mismatch",
            ),
        )
        for label, status, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case, fixture = self.write_case(Path(temp_dir))
                    fixture.run_case(case)
                    self.write_decision(case, status=status, mutate=mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_pins_unsafe_output_lock_and_interruption_are_transactional(self):
        for mutation, expected in (
            ("stale_pin", "sha256 mismatch"),
            ("inside_history", "inside a protected input path"),
            ("output", "output already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case, fixture = self.write_case(root)
                    fixture.run_case(case)
                    self.write_decision(case)
                    pins_hash = None
                    if mutation == "stale_pin":
                        pins_hash = "0" * 64
                    elif mutation == "inside_history":
                        case["decision_audit"] = case["history_root"] / "audit.json"
                    elif mutation == "output":
                        case["decision_audit"].write_text(
                            "existing\n", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (root / ".recovery-decision.audit.json.recovery-decision-audit.lock").mkdir()
                    patcher = (
                        mock.patch.object(
                            auditor.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(
                            auditor.os, "rename", wraps=auditor.os.rename
                        )
                    )
                    with (
                        mock.patch.object(
                            auditor,
                            "require_heavy_worker",
                            return_value=64 * 1024**3,
                        ),
                        patcher,
                    ):
                        exception_type = (
                            RuntimeError if mutation == "interrupt" else ValueError
                        )
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case, source_pins_hash=pins_hash)
                    if mutation != "output":
                        self.assertFalse(case["decision_audit"].exists())
                    self.assertEqual(
                        list(root.glob(".recovery-decision.audit.json.staging-*")), []
                    )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_progress_cycle_recovery_decision_auditor_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], auditor.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(auditor.SOURCE_PATHS))
        for label, source_path in auditor.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
