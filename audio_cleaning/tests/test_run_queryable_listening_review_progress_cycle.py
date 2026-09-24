from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import test_audit_queryable_listening_review_progress


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
progress_test = test_audit_queryable_listening_review_progress


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_script("run_queryable_listening_review_progress_cycle")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressCycleRunnerTest(unittest.TestCase):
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
        fixture = progress_test.QueryableListeningReviewProgressAuditorTest()
        case = fixture.write_case(root)
        case["export_payloads"] = [path.read_bytes() for path in case["exports"]]
        for path in case["exports"]:
            path.unlink()
        history_root = root / "progress-history"
        history_root.mkdir()
        case.update(
            {
                "history_root": history_root,
                "progress_cycle_output": root / "progress-cycle-000001",
                "continuity_source_pins": self.write_source_pins(
                    root / "continuity-pins.json", runner.continuity_auditor
                ),
                "manifest_builder_source_pins": self.write_source_pins(
                    root / "manifest-builder-pins.json", runner.manifest_builder
                ),
                "chain_auditor_source_pins": self.write_source_pins(
                    root / "chain-auditor-pins.json", runner.chain_auditor
                ),
                "runner_source_pins": self.write_source_pins(
                    root / "progress-cycle-runner-pins.json", runner
                ),
            }
        )
        return case

    def call(self, case: dict, runner_pins_hash: str | None = None):
        return runner.run_cycle(
            case["summary"],
            sha256_file(case["summary"]),
            case["handoff_audit"],
            sha256_file(case["handoff_audit"]),
            case["export_root"],
            case["history_root"],
            case["progress_source_pins"],
            sha256_file(case["progress_source_pins"]),
            case["continuity_source_pins"],
            sha256_file(case["continuity_source_pins"]),
            case["manifest_builder_source_pins"],
            sha256_file(case["manifest_builder_source_pins"]),
            case["chain_auditor_source_pins"],
            sha256_file(case["chain_auditor_source_pins"]),
            case["runner_source_pins"],
            runner_pins_hash or sha256_file(case["runner_source_pins"]),
            case["progress_cycle_output"],
        )

    @contextlib.contextmanager
    def patched_host_guards(self):
        modules = (
            runner,
            runner.progress_auditor,
            runner.continuity_auditor,
            runner.manifest_builder,
            runner.chain_auditor,
        )
        with contextlib.ExitStack() as stack:
            guards = [
                stack.enter_context(
                    mock.patch.object(
                        module,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    )
                )
                for module in modules
            ]
            yield guards

    def run_case(self, case: dict):
        with self.patched_host_guards() as guards:
            result = self.call(case)
        guards[0].assert_called_once_with(
            "production queryable listening review progress cycle"
        )
        return result

    def restore_export(self, case: dict, index: int) -> None:
        case["exports"][index].write_bytes(case["export_payloads"][index])

    def advance_output(self, case: dict, sequence: int) -> None:
        case["progress_cycle_output"] = (
            case["history_root"].parent / f"progress-cycle-{sequence:06d}"
        )

    def test_three_cycles_reach_complete_with_gap_free_final_chain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            first = self.run_case(case)
            first_hash = sha256_file(case["history_root"] / "progress-000001.json")

            self.restore_export(case, 0)
            self.advance_output(case, 2)
            second = self.run_case(case)

            self.restore_export(case, 1)
            self.advance_output(case, 3)
            third = self.run_case(case)
            persisted = json.loads(
                (case["progress_cycle_output"] / runner.SUMMARY_FILENAME).read_text()
            )
            history_names = sorted(path.name for path in case["history_root"].iterdir())
            final_first_hash = sha256_file(
                case["history_root"] / "progress-000001.json"
            )

        self.assertEqual(first["sequence"], 1)
        self.assertFalse(first["previous_chain_validated"])
        self.assertEqual(first["review_progress_status"], "not_started")
        self.assertEqual(second["sequence"], 2)
        self.assertTrue(second["previous_chain_validated"])
        self.assertEqual(second["review_progress_status"], "in_progress")
        self.assertEqual(third, persisted)
        self.assertEqual(third["sequence"], 3)
        self.assertEqual(third["cycle_count"], 3)
        self.assertEqual(third["review_progress_status"], "complete")
        self.assertTrue(third["ready_for_full_export_registry"])
        self.assertEqual(third["chain_status"], "verified_gap_free_monotonic_history")
        self.assertTrue(third["prior_history_immutable"])
        self.assertTrue(third["completion_marker_written_last"])
        self.assertEqual(third["counted_hours"], 0.0)
        self.assertEqual(third["final_accepted_hours"], 0.0)
        self.assertEqual(
            history_names,
            [
                "continuity-000001-000002.json",
                "continuity-000002-000003.json",
                "progress-000001.json",
                "progress-000002.json",
                "progress-000003.json",
            ],
        )
        self.assertEqual(final_first_hash, first_hash)

    def test_unchanged_interval_is_a_valid_second_cycle(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            first = self.run_case(case)
            first_path = case["history_root"] / "progress-000001.json"
            first_hash = sha256_file(first_path)
            self.advance_output(case, 2)
            second = self.run_case(case)
            final_first_hash = sha256_file(first_path)

        self.assertEqual(first["review_progress_status"], "not_started")
        self.assertEqual(second["review_progress_status"], "not_started")
        self.assertEqual(second["completed_review_rows"], 0)
        self.assertEqual(final_first_hash, first_hash)
        self.assertEqual(second["cycle_count"], 2)

    def test_continuity_failure_rolls_back_new_progress_and_preserves_prior(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            self.run_case(case)
            prior_path = case["history_root"] / "progress-000001.json"
            prior_hash = sha256_file(prior_path)
            self.restore_export(case, 0)
            self.advance_output(case, 2)
            with (
                self.patched_host_guards(),
                mock.patch.object(
                    runner.continuity_auditor,
                    "build",
                    side_effect=RuntimeError("synthetic continuity failure"),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "synthetic continuity"):
                    self.call(case)

            history_names = sorted(path.name for path in case["history_root"].iterdir())
            final_prior_hash = sha256_file(prior_path)
            output_exists = case["progress_cycle_output"].exists()
            lock_exists = (root / ".progress-history.progress-cycle.lock").exists()
            work_entries = list(root.glob(".progress-cycle-000002.cycle-work-*"))

        self.assertEqual(history_names, ["progress-000001.json"])
        self.assertEqual(final_prior_hash, prior_hash)
        self.assertFalse(output_exists)
        self.assertFalse(lock_exists)
        self.assertEqual(work_entries, [])

    def test_final_chain_failure_rolls_back_first_cycle(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            with (
                self.patched_host_guards(),
                mock.patch.object(
                    runner.chain_auditor,
                    "build",
                    side_effect=RuntimeError("synthetic final chain failure"),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "synthetic final chain"):
                    self.call(case)
            history_entries = list(case["history_root"].iterdir())
            output_exists = case["progress_cycle_output"].exists()
            lock_exists = (root / ".progress-history.progress-cycle.lock").exists()
            work_entries = list(root.glob(".progress-cycle-000001.cycle-work-*"))

        self.assertEqual(history_entries, [])
        self.assertFalse(output_exists)
        self.assertFalse(lock_exists)
        self.assertEqual(work_entries, [])

    def test_corrupt_or_extra_prior_history_fails_before_append(self):
        for mutation, expected in (
            ("corrupt", "progress report identity mismatch"),
            ("extra", "unexpected progress history entry"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.run_case(case)
                    self.advance_output(case, 2)
                    if mutation == "corrupt":
                        path = case["history_root"] / "progress-000001.json"
                        report = json.loads(path.read_text())
                        report["output"] = str(case["history_root"] / "wrong.json")
                        self.write_json(path, report)
                    else:
                        (case["history_root"] / "notes.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    with self.patched_host_guards():
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["progress_cycle_output"].exists())
                    self.assertFalse(
                        (
                            case["history_root"].parent
                            / ".progress-history.progress-cycle.lock"
                        ).exists()
                    )

    def test_stale_runner_pin_unsafe_output_and_existing_lock_fail_closed(self):
        for mutation, expected in (
            ("stale_pin", "sha256 mismatch"),
            ("inside_history", "outside the history root"),
            ("lock", "lock already exists"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    runner_pins_hash = None
                    if mutation == "stale_pin":
                        runner_pins_hash = "0" * 64
                    elif mutation == "inside_history":
                        case["progress_cycle_output"] = (
                            case["history_root"] / "cycle-output"
                        )
                    else:
                        (root / ".progress-history.progress-cycle.lock").mkdir()
                    with self.patched_host_guards():
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, runner_pins_hash)
                    self.assertEqual(list(case["history_root"].iterdir()), [])
                    self.assertFalse(case["progress_cycle_output"].exists())

    def test_output_reservation_race_does_not_delete_unowned_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            original_check = runner.require_output_outside_history

            def create_racing_output(output_root_value, history_root):
                output_root = original_check(output_root_value, history_root)
                output_root.mkdir()
                (output_root / "unowned.txt").write_text("keep\n", encoding="utf-8")
                return output_root

            with (
                self.patched_host_guards(),
                mock.patch.object(
                    runner,
                    "require_output_outside_history",
                    side_effect=create_racing_output,
                ),
            ):
                with self.assertRaisesRegex(ValueError, "appeared before reservation"):
                    self.call(case)

            self.assertEqual(
                (case["progress_cycle_output"] / "unowned.txt").read_text(),
                "keep\n",
            )
            self.assertEqual(list(case["history_root"].iterdir()), [])
            self.assertFalse(
                (root / ".progress-history.progress-cycle.lock").exists()
            )

    def test_lock_owner_metadata_exists_while_cycle_is_active(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            original_build = runner.progress_auditor.build
            captured = {}

            def inspect_lock_owner(*args, **kwargs):
                owner_path = (
                    root
                    / ".progress-history.progress-cycle.lock"
                    / runner.LOCK_OWNER_FILENAME
                )
                captured.update(json.loads(owner_path.read_text()))
                return original_build(*args, **kwargs)

            with (
                self.patched_host_guards(),
                mock.patch.object(
                    runner.progress_auditor,
                    "build",
                    side_effect=inspect_lock_owner,
                ),
            ):
                self.call(case)

            self.assertEqual(captured["version"], runner.LOCK_OWNER_VERSION)
            self.assertEqual(captured["runner_version"], runner.RUNNER_VERSION)
            self.assertEqual(captured["pid"], os.getpid())
            self.assertEqual(
                captured["history_root"], str(case["history_root"].resolve())
            )
            self.assertEqual(
                captured["output_root"], str(case["progress_cycle_output"].resolve())
            )
            self.assertTrue(captured["host"])
            self.assertTrue(captured["started_at"])
            self.assertFalse(
                (root / ".progress-history.progress-cycle.lock").exists()
            )

    def test_output_root_coverage_and_zero_hour_summary_are_exact(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            names = {path.name for path in case["progress_cycle_output"].iterdir()}
            manifest_names = {
                path.name
                for path in (
                    case["progress_cycle_output"] / runner.MANIFEST_DIRECTORY
                ).iterdir()
            }

        self.assertEqual(
            names,
            {
                runner.MANIFEST_DIRECTORY,
                runner.CHAIN_AUDIT_FILENAME,
                runner.SUMMARY_FILENAME,
            },
        )
        self.assertEqual(
            manifest_names,
            {
                runner.manifest_builder.MANIFEST_FILENAME,
                runner.manifest_builder.SUMMARY_FILENAME,
            },
        )
        self.assertEqual(result["candidate_audio_hours"], 0.0)
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertFalse(result["ready_for_counting"])

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_progress_cycle_runner_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], runner.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(runner.SOURCE_PATHS))
        for label, source_path in runner.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
