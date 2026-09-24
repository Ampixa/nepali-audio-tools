from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import (
    test_audit_queryable_listening_review_progress_cycle_recovery_decision,
)


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
decision_test = (
    test_audit_queryable_listening_review_progress_cycle_recovery_decision
)


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_script(
    "build_queryable_listening_review_progress_cycle_recovery_decision"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressCycleRecoveryDecisionBuilderTest(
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
                "version": builder.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in builder.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(self, root: Path) -> tuple[dict, object, object]:
        decision_fixture = (
            decision_test.QueryableListeningReviewProgressCycleRecoveryDecisionAuditorTest()
        )
        case, recovery_fixture = decision_fixture.write_case(root)
        case.update(
            {
                "builder_source_pins": self.write_source_pins(
                    root / "recovery-decision-builder-pins.json"
                ),
                "built_decision": root / "built-recovery-decision.json",
            }
        )
        return case, decision_fixture, recovery_fixture

    def call(
        self,
        case: dict,
        *,
        decision_id: str = "recovery-decision-cycle-000001",
        recovery_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            decision_id,
            case["recovery_output"],
            recovery_hash or sha256_file(case["recovery_output"]),
            case["builder_source_pins"],
            source_pins_hash or sha256_file(case["builder_source_pins"]),
            case["built_decision"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production queryable listening review progress cycle recovery decision construction"
        )
        return result

    def test_stale_recovery_builds_draft_accepted_by_independent_auditor(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case, decision_fixture, recovery_fixture = self.write_case(Path(temp_dir))
            decision_fixture.create_recovery_state(
                case, recovery_fixture, "stale_lock_incomplete_cycle"
            )
            recovery_fixture.run_case(case)
            result = self.run_case(case)
            persisted = json.loads(case["built_decision"].read_text(encoding="utf-8"))
            case["decision"] = case["built_decision"]
            audit = decision_fixture.run_case(case)

        self.assertEqual(result, persisted)
        self.assertEqual(result["decision_status"], "draft_not_approved")
        self.assertEqual(result["decision_class"], "request_manual_recovery_plan")
        self.assertIsNone(result["review"])
        self.assertFalse(result["mutation_authorized"])
        self.assertFalse(result["automatic_recovery_authorized"])
        self.assertFalse(result["automatic_deletion_authorized"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertEqual(audit["decision_id"], result["decision_id"])
        self.assertFalse(audit["ready_for_manual_mutation"])

    def test_every_recovery_state_builds_the_exact_draft_class(self):
        for state, expected_class in builder.decision_auditor.STATE_DECISION_CLASSES.items():
            with self.subTest(state=state):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case, decision_fixture, recovery_fixture = self.write_case(
                        Path(temp_dir)
                    )
                    decision_fixture.create_recovery_state(
                        case, recovery_fixture, state
                    )
                    recovery = recovery_fixture.run_case(case)
                    result = self.run_case(
                        case, decision_id=f"recovery-decision-{state}"
                    )

                self.assertEqual(recovery["recovery_state"], state)
                self.assertEqual(result["recovery_state"], state)
                self.assertEqual(result["decision_class"], expected_class)
                self.assertEqual(
                    result["required_preconditions"],
                    builder.decision_auditor.REQUIRED_PRECONDITIONS[expected_class],
                )

    def test_invalid_id_resigned_report_and_unsafe_recovery_flags_fail_closed(self):
        for mutation, expected in (
            ("invalid_id", "decision ID mismatch"),
            ("resigned_state", "classification mismatch"),
            ("automatic_deletion", "recovery report identity mismatch"),
            ("future_timestamp", "timestamp is in the future"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case, _, recovery_fixture = self.write_case(Path(temp_dir))
                    recovery_fixture.run_case(case)
                    decision_id = "recovery-decision-cycle-000001"
                    if mutation == "invalid_id":
                        decision_id = "INVALID ID"
                    else:
                        report = json.loads(
                            case["recovery_output"].read_text(encoding="utf-8")
                        )
                        if mutation == "resigned_state":
                            report.update(
                                {
                                    "recovery_state": "invalid_progress_history",
                                    "requires_operator_inspection": True,
                                    "safe_next_action": "quarantine_and_investigate_history_without_deletion",
                                }
                            )
                        elif mutation == "automatic_deletion":
                            report["automatic_deletion_permitted"] = True
                        else:
                            report["generated_at"] = "2100-01-01T00:00:00+00:00"
                        self.write_json(case["recovery_output"], report)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, decision_id=decision_id)
                    self.assertFalse(case["built_decision"].exists())

    def test_assessed_state_change_after_recovery_audit_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case, _, recovery_fixture = self.write_case(Path(temp_dir))
            recovery_fixture.run_case(case)
            (case["history_root"] / "notes.json").write_text(
                "{}\n", encoding="utf-8"
            )
            with mock.patch.object(
                builder, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(ValueError, "history changed after audit"):
                    self.call(case)

        self.assertFalse(case["built_decision"].exists())

    def test_assessed_state_change_during_publication_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case, _, recovery_fixture = self.write_case(root)
            recovery_fixture.run_case(case)
            original_rename = builder.os.rename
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
                    builder, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    builder.os, "rename", side_effect=rename_then_change
                ),
            ):
                with self.assertRaisesRegex(ValueError, "history changed after audit"):
                    self.call(case)

            self.assertFalse(case["built_decision"].exists())
            self.assertEqual(
                list(root.glob(".built-recovery-decision.json.candidate-*")), []
            )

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
                    case, _, recovery_fixture = self.write_case(root)
                    recovery_fixture.run_case(case)
                    pins_hash = None
                    if mutation == "stale_pin":
                        pins_hash = "0" * 64
                    elif mutation == "inside_history":
                        case["built_decision"] = case["history_root"] / "decision.json"
                    elif mutation == "output":
                        case["built_decision"].write_text(
                            "existing\n", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (
                            root
                            / ".built-recovery-decision.json.recovery-decision.lock"
                        ).mkdir()
                    patcher = (
                        mock.patch.object(
                            builder.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(
                            builder.os, "rename", wraps=builder.os.rename
                        )
                    )
                    with (
                        mock.patch.object(
                            builder,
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
                        self.assertFalse(case["built_decision"].exists())
                    self.assertEqual(
                        list(root.glob(".built-recovery-decision.json.staging-*")), []
                    )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_progress_cycle_recovery_decision_builder_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(builder.SOURCE_PATHS))
        for label, source_path in builder.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
