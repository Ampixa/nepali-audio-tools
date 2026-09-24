from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests.test_audit_queryable_listening_review_progress import (
    QueryableListeningReviewProgressAuditorTest,
)


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_script("audit_queryable_listening_review_progress_continuity")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressContinuityAuditorTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_case(
        self,
        root: Path,
        before_indexes: tuple[int, ...] = (),
        after_indexes: tuple[int, ...] = (1,),
    ) -> dict:
        progress_fixture = QueryableListeningReviewProgressAuditorTest()
        case = progress_fixture.write_case(root)
        export_payloads = {
            index: path.read_bytes() for index, path in enumerate(case["exports"], 1)
        }
        for path in case["exports"]:
            path.unlink()

        for index in before_indexes:
            case["exports"][index - 1].write_bytes(export_payloads[index])
        case["progress_output"] = root / "progress-before.json"
        before = progress_fixture.run_case(case)

        for path in case["exports"]:
            path.unlink(missing_ok=True)
        for index in after_indexes:
            case["exports"][index - 1].write_bytes(export_payloads[index])
        case["progress_output"] = root / "progress-after.json"
        after = progress_fixture.run_case(case)

        source_pins = self.write_json(
            root / "continuity-pins.json",
            {
                "version": auditor.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(path)}
                    for label, path in auditor.SOURCE_PATHS.items()
                },
            },
        )
        case.update(
            {
                "before_progress": root / "progress-before.json",
                "after_progress": root / "progress-after.json",
                "before_result": before,
                "after_result": after,
                "continuity_source_pins": source_pins,
                "continuity_output": root / "continuity.json",
            }
        )
        return case

    def call(
        self,
        case: dict,
        before_hash: str | None = None,
        after_hash: str | None = None,
    ):
        return auditor.build(
            case["before_progress"],
            before_hash or sha256_file(case["before_progress"]),
            case["after_progress"],
            after_hash or sha256_file(case["after_progress"]),
            case["continuity_source_pins"],
            sha256_file(case["continuity_source_pins"]),
            case["continuity_output"],
        )

    def run_case(self, case: dict):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review progress continuity audit"
        )
        return result

    def test_real_progress_snapshots_advance_monotonically_and_count_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            persisted = json.loads(case["continuity_output"].read_text())

        self.assertEqual(result, persisted)
        self.assertEqual(result["continuity_status"], "verified_monotonic_progress")
        self.assertEqual(result["before_progress_status"], "not_started")
        self.assertEqual(result["after_progress_status"], "in_progress")
        self.assertEqual(result["new_review_rows"], 1)
        self.assertEqual(result["new_part_count"], 1)
        self.assertEqual(result["new_assigned_audio_hours"], round(1.5 / 3600, 9))
        self.assertTrue(result["prior_shards_immutable"])
        self.assertFalse(result["ready_for_full_export_registry"])
        self.assertFalse(result["ready_for_counting"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_unchanged_and_complete_advances_are_valid(self):
        for name, before_indexes, after_indexes, expected_new_parts, ready in (
            ("unchanged", (1,), (1,), 0, False),
            ("complete", (1,), (1, 2), 1, True),
        ):
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(
                        Path(temp_dir), before_indexes, after_indexes
                    )
                    result = self.run_case(case)

                self.assertEqual(result["new_part_count"], expected_new_parts)
                self.assertIs(result["ready_for_full_export_registry"], ready)

    def test_chronology_and_prior_part_retention_fail_closed(self):
        for mutation, expected in (
            ("reversed", "progress_reports_not_chronological"),
            ("removed", "previously_submitted_parts_missing"),
            ("changed", "previously_submitted_parts_changed"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root, (1,), (1,))
                    if mutation == "reversed":
                        case["before_progress"], case["after_progress"] = (
                            case["after_progress"],
                            case["before_progress"],
                        )
                    else:
                        after = json.loads(case["after_progress"].read_text())
                        if mutation == "removed":
                            after["source_export_parts"] = []
                            reviewer = after["reviewer_progress"]["reviewer-01"]
                            reviewer.update(
                                {
                                    "completed_review_rows": 0,
                                    "remaining_review_rows": 2,
                                    "completed_assigned_audio_hours": 0.0,
                                    "completion_fraction": 0.0,
                                    "submitted_part_count": 0,
                                    "submitted_part_indexes": [],
                                    "part_sequence_contiguous_from_one": True,
                                    "submitted_parts_form_contiguous_sheet_prefix": True,
                                }
                            )
                            after.update(
                                {
                                    "review_progress_status": "not_started",
                                    "completed_review_rows": 0,
                                    "remaining_review_rows": 2,
                                    "completion_fraction": 0.0,
                                    "completed_assigned_audio_hours": 0.0,
                                    "submitted_part_count": 0,
                                    "submitted_reviewer_count": 0,
                                }
                            )
                        else:
                            after["source_export_parts"][0][
                                "latest_reviewed_at"
                            ] = "2026-07-22T09:02:03.456Z"
                        self.write_json(case["after_progress"], after)
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["continuity_output"].exists())

    def test_changed_shard_bytes_and_handoff_identity_fail_closed(self):
        for mutation, expected in (
            ("shard_bytes", "sha256 mismatch"),
            ("handoff_path", "progress_inputs_changed"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root, (1,), (1,))
                    if mutation == "shard_bytes":
                        case["exports"][0].write_text(
                            case["exports"][0].read_text() + "\n", encoding="utf-8"
                        )
                    else:
                        after = json.loads(case["after_progress"].read_text())
                        original = Path(
                            after["inputs"]["review_handoff_audit"]["path"]
                        )
                        substituted = root / "substituted-handoff.json"
                        substituted.write_bytes(original.read_bytes())
                        after["inputs"]["review_handoff_audit"] = {
                            "path": str(substituted.resolve()),
                            "sha256": sha256_file(substituted),
                        }
                        self.write_json(case["after_progress"], after)
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_report_hash_and_source_pin_fail_closed(self):
        for mutation, expected in (
            ("before_hash", "sha256 mismatch"),
            ("source_pin", "sha256 mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    before_hash = None
                    if mutation == "before_hash":
                        before_hash = "0" * 64
                    else:
                        pins = json.loads(case["continuity_source_pins"].read_text())
                        pins["sources"]["continuity_auditor"]["sha256"] = "0" * 64
                        self.write_json(case["continuity_source_pins"], pins)
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, before_hash=before_hash)

    def test_output_lock_and_interruption_are_transactional(self):
        for mutation, expected in (
            ("output", "output already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if mutation == "output":
                        case["continuity_output"].write_text(
                            "existing", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (root / ".continuity.json.review-progress-continuity.lock").mkdir()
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
                            self.call(case)
                    if mutation != "output":
                        self.assertFalse(case["continuity_output"].exists())
                    self.assertEqual(
                        list(root.glob(".continuity.json.staging-*")), []
                    )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_progress_continuity_auditor_source_pins_v1.json"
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
