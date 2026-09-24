from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import test_run_queryable_listening_review_progress_cycle


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
runner_test = test_run_queryable_listening_review_progress_cycle


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_script("audit_queryable_listening_review_progress_cycle_recovery")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressCycleRecoveryAuditorTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_source_pins(self, path: Path, module) -> Path:
        return self.write_json(
            path,
            {
                "version": module.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in module.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(self, root: Path) -> dict:
        fixture = runner_test.QueryableListeningReviewProgressCycleRunnerTest()
        case = fixture.write_case(root)
        case["recovery_source_pins"] = self.write_source_pins(
            root / "recovery-auditor-pins.json", auditor
        )
        case["recovery_output"] = root / "recovery-audit.json"
        return case

    def call(self, case: dict, source_pins_hash: str | None = None):
        return auditor.build(
            case["history_root"],
            case["progress_cycle_output"],
            case["runner_source_pins"],
            sha256_file(case["runner_source_pins"]),
            case["recovery_source_pins"],
            source_pins_hash or sha256_file(case["recovery_source_pins"]),
            case["recovery_output"],
        )

    def run_case(self, case: dict):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review progress cycle recovery audit"
        )
        return result

    def run_progress_cycle(self, case: dict):
        return runner_test.QueryableListeningReviewProgressCycleRunnerTest().run_case(
            case
        )

    def write_lock_owner(self, case: dict, mutate=None) -> Path:
        lock_path = (
            case["history_root"].parent
            / f".{case['history_root'].name}.progress-cycle.lock"
        )
        lock_path.mkdir()
        auditor.cycle_runner.write_lock_owner(
            lock_path,
            case["history_root"].resolve(),
            case["progress_cycle_output"].resolve(),
        )
        owner_path = lock_path / auditor.cycle_runner.LOCK_OWNER_FILENAME
        if mutate is not None:
            owner = json.loads(owner_path.read_text())
            mutate(owner)
            self.write_json(owner_path, owner)
        return lock_path

    def test_complete_cycle_is_valid_and_assessed_roots_are_unchanged(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            self.run_progress_cycle(case)
            history_before = auditor.inspect_history(case["history_root"])
            output_before = auditor.inventory_directory(case["progress_cycle_output"])
            result = self.run_case(case)
            persisted = json.loads(case["recovery_output"].read_text())
            history_after = auditor.inspect_history(case["history_root"])
            output_after = auditor.inventory_directory(case["progress_cycle_output"])

        self.assertEqual(result, persisted)
        self.assertEqual(result["recovery_state"], "clean_complete_cycle")
        self.assertFalse(result["requires_operator_inspection"])
        self.assertEqual(
            result["cycle_output"]["validation_status"], "valid_complete_cycle"
        )
        self.assertEqual(result["history"]["structure_status"], "complete")
        self.assertEqual(history_before, history_after)
        self.assertEqual(output_before, output_after)
        self.assertFalse(result["assessed_roots_mutated"])
        self.assertFalse(result["automatic_recovery_permitted"])
        self.assertFalse(result["automatic_deletion_permitted"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_live_same_host_owner_is_classified_active(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            lock_path = self.write_lock_owner(case)
            result = self.run_case(case)
            owner = json.loads(
                (lock_path / auditor.cycle_runner.LOCK_OWNER_FILENAME).read_text()
            )

        self.assertEqual(owner["pid"], os.getpid())
        self.assertEqual(result["cycle_lock"]["metadata_status"], "valid")
        self.assertEqual(result["cycle_lock"]["owner_process_state"], "running")
        self.assertEqual(result["recovery_state"], "active_incomplete_cycle")
        self.assertFalse(result["requires_operator_inspection"])
        self.assertEqual(result["safe_next_action"], "wait_for_runner_completion")

    def test_dead_owner_classifies_incomplete_and_complete_stale_locks(self):
        for complete, expected in (
            (False, "stale_lock_incomplete_cycle"),
            (True, "stale_lock_after_complete_cycle"),
        ):
            with self.subTest(complete=complete):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if complete:
                        self.run_progress_cycle(case)
                    else:
                        case["progress_cycle_output"].mkdir()
                        (case["progress_cycle_output"] / "partial.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    self.write_lock_owner(case)
                    with mock.patch.object(
                        auditor,
                        "probe_owner_process",
                        return_value="not_running",
                    ):
                        result = self.run_case(case)

                self.assertEqual(result["recovery_state"], expected)
                self.assertTrue(result["requires_operator_inspection"])
                self.assertFalse(result["automatic_deletion_permitted"])

    def test_orphan_output_and_terminal_progress_are_distinguished(self):
        for mutation, expected in (
            ("output", "orphan_incomplete_cycle_output"),
            ("terminal_progress", "orphan_terminal_progress_report"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if mutation == "output":
                        case["progress_cycle_output"].mkdir()
                        (case["progress_cycle_output"] / "partial.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    else:
                        self.run_progress_cycle(case)
                        runner_test.QueryableListeningReviewProgressCycleRunnerTest().advance_output(
                            case, 2
                        )
                        self.run_progress_cycle(case)
                        (
                            case["history_root"]
                            / "continuity-000001-000002.json"
                        ).unlink()
                        runner_test.QueryableListeningReviewProgressCycleRunnerTest().advance_output(
                            case, 3
                        )
                    result = self.run_case(case)

                self.assertEqual(result["recovery_state"], expected)
                self.assertTrue(result["requires_operator_inspection"])
                self.assertFalse(result["automatic_recovery_permitted"])

    def test_invalid_completion_marker_is_incident_evidence_not_exception(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            self.run_progress_cycle(case)
            summary_path = (
                case["progress_cycle_output"] / auditor.cycle_runner.SUMMARY_FILENAME
            )
            summary = json.loads(summary_path.read_text())
            summary["counted_hours"] = 1.0
            self.write_json(summary_path, summary)
            result = self.run_case(case)

        self.assertEqual(
            result["cycle_output"]["validation_status"],
            "invalid_completion_marker",
        )
        self.assertIn("must be exactly zero", result["cycle_output"]["validation_error"])
        self.assertEqual(result["recovery_state"], "invalid_cycle_completion_evidence")
        self.assertTrue(result["requires_operator_inspection"])

    def test_legacy_invalid_and_different_host_locks_remain_unresolved(self):
        for mutation, expected_metadata, expected_process in (
            ("empty", "missing_owner_metadata", "unverifiable"),
            ("invalid_json", "invalid_owner_metadata", "unverifiable"),
            ("different_host", "valid", "different_host_unverifiable"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    lock_path = (
                        case["history_root"].parent
                        / ".progress-history.progress-cycle.lock"
                    )
                    if mutation == "empty":
                        lock_path.mkdir()
                    else:
                        self.write_lock_owner(
                            case,
                            (
                                (lambda owner: owner.__setitem__("host", "other-host"))
                                if mutation == "different_host"
                                else None
                            ),
                        )
                        if mutation == "invalid_json":
                            (
                                lock_path / auditor.cycle_runner.LOCK_OWNER_FILENAME
                            ).write_text("not-json\n", encoding="utf-8")
                    result = self.run_case(case)

                self.assertEqual(
                    result["cycle_lock"]["metadata_status"], expected_metadata
                )
                self.assertEqual(
                    result["cycle_lock"]["owner_process_state"], expected_process
                )
                self.assertEqual(result["recovery_state"], "unresolved_locked_cycle")
                self.assertTrue(result["requires_operator_inspection"])

    def test_concurrent_cycle_output_change_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            case["progress_cycle_output"].mkdir()
            (case["progress_cycle_output"] / "partial.json").write_text(
                "{}\n", encoding="utf-8"
            )
            original_inspect = auditor.inspect_cycle_output

            def inspect_then_change(*args, **kwargs):
                value = original_inspect(*args, **kwargs)
                (case["progress_cycle_output"] / "raced.json").write_text(
                    "{}\n", encoding="utf-8"
                )
                return value

            with (
                mock.patch.object(
                    auditor, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    auditor,
                    "inspect_cycle_output",
                    side_effect=inspect_then_change,
                ),
            ):
                with self.assertRaisesRegex(ValueError, "cycle output changed"):
                    self.call(case)

            self.assertFalse(case["recovery_output"].exists())

    def test_stale_pins_unsafe_output_lock_and_interruption_are_transactional(self):
        for mutation, expected in (
            ("stale_pin", "sha256 mismatch"),
            ("inside_history", "outside the history root"),
            ("output", "output already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    pins_hash = None
                    if mutation == "stale_pin":
                        pins_hash = "0" * 64
                    elif mutation == "inside_history":
                        case["recovery_output"] = case["history_root"] / "audit.json"
                    elif mutation == "output":
                        case["recovery_output"].write_text("existing", encoding="utf-8")
                    elif mutation == "lock":
                        (root / ".recovery-audit.json.recovery-audit.lock").mkdir()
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
                            self.call(case, pins_hash)
                    if mutation != "output":
                        self.assertFalse(case["recovery_output"].exists())
                    self.assertEqual(
                        list(root.glob(".recovery-audit.json.staging-*")), []
                    )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_progress_cycle_recovery_auditor_source_pins_v1.json"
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
