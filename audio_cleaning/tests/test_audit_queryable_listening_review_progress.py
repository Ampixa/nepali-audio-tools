from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests.test_build_queryable_listening_review_export_registry import (
    QueryableListeningReviewExportRegistryBuilderTest,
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


auditor = load_script("audit_queryable_listening_review_progress")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressAuditorTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_jsonl(self, path: Path, rows: list[dict]) -> Path:
        path.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )
        return path

    def write_case(self, root: Path) -> dict:
        fixture = QueryableListeningReviewExportRegistryBuilderTest()
        case = fixture.write_case(root)
        source_pins = self.write_json(
            root / "progress-pins.json",
            {
                "version": auditor.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(path)}
                    for label, path in auditor.SOURCE_PATHS.items()
                },
            },
        )
        case["progress_source_pins"] = source_pins
        case["progress_output"] = root / "review-progress.json"
        return case

    def call(self, case: dict):
        return auditor.build(
            case["summary"],
            sha256_file(case["summary"]),
            case["handoff_audit"],
            sha256_file(case["handoff_audit"]),
            case["export_root"],
            case["progress_source_pins"],
            sha256_file(case["progress_source_pins"]),
            case["progress_output"],
        )

    def run_case(self, case: dict):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review progress audit"
        )
        return result

    def read_rows(self, path: Path) -> list[dict]:
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_partial_prefix_reports_workload_but_counts_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            case["exports"][1].unlink()
            result = self.run_case(case)
            persisted = json.loads(case["progress_output"].read_text())
            handoff_hash = sha256_file(case["handoff_audit"])

        self.assertEqual(result, persisted)
        self.assertEqual(result["review_progress_status"], "in_progress")
        self.assertEqual(result["completed_review_rows"], 1)
        self.assertEqual(result["remaining_review_rows"], 1)
        self.assertEqual(result["completion_fraction"], 0.5)
        self.assertEqual(result["completed_assigned_audio_hours"], round(1.5 / 3600, 9))
        self.assertFalse(result["ready_for_full_export_registry"])
        self.assertFalse(result["ready_for_counting"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertEqual(
            result["inputs"]["review_handoff_audit"]["sha256"],
            handoff_hash,
        )

    def test_empty_export_root_reports_not_started(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            for export in case["exports"]:
                export.unlink()
            result = self.run_case(case)

        self.assertEqual(result["review_progress_status"], "not_started")
        self.assertEqual(result["completed_review_rows"], 0)
        self.assertEqual(result["submitted_part_count"], 0)
        self.assertFalse(result["ready_for_full_export_registry"])
        self.assertEqual(result["completed_assigned_audio_hours"], 0.0)

    def test_out_of_order_part_is_valid_progress_but_not_sealer_ready(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            case["exports"][0].unlink()
            result = self.run_case(case)

        reviewer = result["reviewer_progress"]["reviewer-01"]
        self.assertEqual(reviewer["submitted_part_indexes"], [2])
        self.assertEqual(reviewer["completed_review_rows"], 1)
        self.assertFalse(reviewer["part_sequence_contiguous_from_one"])
        self.assertFalse(reviewer["submitted_parts_form_contiguous_sheet_prefix"])
        self.assertFalse(reviewer["ready_for_full_export_registry"])
        self.assertEqual(result["source_export_parts"][0]["start_review_index"], 2)

    def test_registered_parts_cannot_be_reordered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            first_rows = self.read_rows(case["exports"][0])
            second_rows = self.read_rows(case["exports"][1])
            self.write_jsonl(case["exports"][0], second_rows)
            self.write_jsonl(case["exports"][1], first_rows)
            with mock.patch.object(
                auditor, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(
                    ValueError, "does not match registered shard"
                ):
                    self.call(case)

        self.assertFalse(case["progress_output"].exists())

    def test_complete_parts_are_ready_only_for_the_existing_full_sealer(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)

        self.assertEqual(result["review_progress_status"], "complete")
        self.assertEqual(result["completed_review_rows"], 2)
        self.assertEqual(result["submitted_part_count"], 2)
        self.assertTrue(result["ready_for_full_export_registry"])
        self.assertFalse(result["ready_for_counting"])
        self.assertEqual(result["completed_assigned_audio_hours"], round(4 / 3600, 9))
        reviewer = result["reviewer_progress"]["reviewer-01"]
        self.assertEqual(reviewer["registered_part_indexes"], [1, 2])
        self.assertEqual(reviewer["submitted_part_indexes"], [1, 2])

    def test_registered_shards_cannot_be_recombined_or_renamed(self):
        for mutation, expected in (
            ("recombined", "does not match registered shard"),
            ("renamed", "unexpected export-root entries"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "recombined":
                        rows = self.read_rows(case["exports"][0])
                        rows.extend(self.read_rows(case["exports"][1]))
                        self.write_jsonl(case["exports"][0], rows)
                        case["exports"][1].unlink()
                    else:
                        case["exports"][1].rename(
                            case["export_root"]
                            / "reviewer-01.part-00003.jsonl"
                        )
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["progress_output"].exists())

    def test_failed_or_stale_handoff_audit_fails_closed(self):
        for mutation, expected in (
            ("failed", "review handoff audit identity mismatch"),
            ("stale_hash", "sha256 mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    handoff_hash = sha256_file(case["handoff_audit"])
                    if mutation == "failed":
                        handoff = json.loads(case["handoff_audit"].read_text())
                        handoff["status"] = "failed"
                        self.write_json(case["handoff_audit"], handoff)
                        handoff_hash = sha256_file(case["handoff_audit"])
                    else:
                        handoff_hash = "0" * 64
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            auditor.build(
                                case["summary"],
                                sha256_file(case["summary"]),
                                case["handoff_audit"],
                                handoff_hash,
                                case["export_root"],
                                case["progress_source_pins"],
                                sha256_file(case["progress_source_pins"]),
                                case["progress_output"],
                            )
                    self.assertFalse(case["progress_output"].exists())

    def test_overlaps_and_malformed_attestations_fail_closed(self):
        cases = (
            (
                "overlap",
                lambda case, rows: rows.__setitem__(
                    slice(None), self.read_rows(case["exports"][0])
                ),
                "overlapping completed review index",
            ),
            (
                "reviewer",
                lambda _case, rows: rows[0].__setitem__(
                    "reviewer_id", "substituted-reviewer"
                ),
                "review assignment/order mismatch",
            ),
            (
                "playback",
                lambda _case, rows: rows[0].__setitem__(
                    "full_playback_confirmed", False
                ),
                "full_playback_confirmed must be the JSON boolean true",
            ),
            (
                "timestamp",
                lambda _case, rows: rows[0].__setitem__(
                    "reviewed_at", "2026-07-22T08:02:03"
                ),
                "reviewed_at must include an explicit timezone",
            ),
        )
        for name, mutate, expected in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    rows = self.read_rows(case["exports"][1])
                    mutate(case, rows)
                    self.write_jsonl(case["exports"][1], rows)
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["progress_output"].exists())

    def test_empty_parts_and_unexpected_entries_fail_closed(self):
        for mutation, expected in (
            ("empty", "review export part is empty"),
            ("unexpected", "unexpected export-root entries"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "empty":
                        case["exports"][1].write_text("", encoding="utf-8")
                    else:
                        (case["export_root"] / "unrelated.jsonl").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_changed_pins_output_and_interruption_fail_closed(self):
        for mutation, expected in (
            ("summary_hash", "sha256 mismatch"),
            ("source_pin", "sha256 mismatch"),
            ("output", "output already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    summary_hash = sha256_file(case["summary"])
                    pins_hash = sha256_file(case["progress_source_pins"])
                    if mutation == "summary_hash":
                        summary_hash = "0" * 64
                    elif mutation == "source_pin":
                        pins = json.loads(case["progress_source_pins"].read_text())
                        pins["sources"]["progress_auditor"]["sha256"] = "0" * 64
                        self.write_json(case["progress_source_pins"], pins)
                        pins_hash = sha256_file(case["progress_source_pins"])
                    elif mutation == "output":
                        case["progress_output"].write_text("existing", encoding="utf-8")
                    elif mutation == "lock":
                        (root / ".review-progress.json.review-progress.lock").mkdir()
                    patcher = (
                        mock.patch.object(
                            auditor.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(auditor.os, "rename", wraps=auditor.os.rename)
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
                            ValueError if mutation != "interrupt" else RuntimeError
                        )
                        with self.assertRaisesRegex(exception_type, expected):
                            auditor.build(
                                case["summary"],
                                summary_hash,
                                case["handoff_audit"],
                                sha256_file(case["handoff_audit"]),
                                case["export_root"],
                                case["progress_source_pins"],
                                pins_hash,
                                case["progress_output"],
                            )
                    if mutation != "output":
                        self.assertFalse(case["progress_output"].exists())
                    self.assertEqual(list(root.glob(".review-progress.json.staging-*")), [])

    def test_checked_in_source_registry_is_exact(self):
        path = SOURCES / "queryable_listening_review_progress_auditor_source_pins_v1.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], auditor.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(auditor.SOURCE_PATHS))
        for label, source_path in auditor.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
