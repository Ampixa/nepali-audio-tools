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


auditor = load_script("audit_queryable_listening_review_progress_chain")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressChainAuditorTest(unittest.TestCase):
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

    def write_case(
        self,
        root: Path,
        cycle_parts: tuple[tuple[int, ...], ...] = ((), (1,), (1, 2)),
    ) -> dict:
        progress_fixture = QueryableListeningReviewProgressAuditorTest()
        case = progress_fixture.write_case(root)
        export_payloads = {
            index: path.read_bytes() for index, path in enumerate(case["exports"], 1)
        }
        history_root = root / "history"
        history_root.mkdir()
        progress_paths = []
        for sequence, part_indexes in enumerate(cycle_parts, 1):
            for path in case["exports"]:
                path.unlink(missing_ok=True)
            for index in part_indexes:
                case["exports"][index - 1].write_bytes(export_payloads[index])
            case["progress_output"] = (
                history_root / f"progress-{sequence:06d}.json"
            )
            progress_fixture.run_case(case)
            progress_paths.append(case["progress_output"])

        continuity_pins = self.write_source_pins(
            root / "continuity-pins.json", auditor.continuity_auditor
        )
        continuity_paths = []
        for sequence in range(2, len(progress_paths) + 1):
            output = (
                history_root
                / f"continuity-{sequence - 1:06d}-{sequence:06d}.json"
            )
            with mock.patch.object(
                auditor.continuity_auditor,
                "require_heavy_worker",
                return_value=64 * 1024**3,
            ):
                auditor.continuity_auditor.build(
                    progress_paths[sequence - 2],
                    sha256_file(progress_paths[sequence - 2]),
                    progress_paths[sequence - 1],
                    sha256_file(progress_paths[sequence - 1]),
                    continuity_pins,
                    sha256_file(continuity_pins),
                    output,
                )
            continuity_paths.append(output)

        cycles = []
        for sequence, progress_path in enumerate(progress_paths, 1):
            continuity_path = (
                None if sequence == 1 else continuity_paths[sequence - 2]
            )
            cycles.append(
                {
                    "sequence": sequence,
                    "progress_report": str(progress_path.resolve()),
                    "progress_report_sha256": sha256_file(progress_path),
                    "continuity_from_previous": (
                        None
                        if continuity_path is None
                        else str(continuity_path.resolve())
                    ),
                    "continuity_from_previous_sha256": (
                        None
                        if continuity_path is None
                        else sha256_file(continuity_path)
                    ),
                }
            )
        manifest = self.write_json(
            root / "chain-manifest.json",
            {
                "version": auditor.MANIFEST_VERSION,
                "history_root": str(history_root.resolve()),
                "cycles": cycles,
            },
        )
        chain_pins = self.write_source_pins(root / "chain-pins.json", auditor)
        case.update(
            {
                "history_root": history_root,
                "progress_paths": progress_paths,
                "continuity_paths": continuity_paths,
                "continuity_pins": continuity_pins,
                "chain_manifest": manifest,
                "chain_source_pins": chain_pins,
                "chain_output": root / "chain-audit.json",
            }
        )
        return case

    def call(
        self,
        case: dict,
        manifest_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return auditor.build(
            case["history_root"],
            case["chain_manifest"],
            manifest_hash or sha256_file(case["chain_manifest"]),
            case["chain_source_pins"],
            source_pins_hash or sha256_file(case["chain_source_pins"]),
            case["chain_output"],
        )

    def run_case(self, case: dict):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review progress chain audit"
        )
        return result

    def rewrite_manifest(self, case: dict, mutate) -> None:
        manifest = json.loads(case["chain_manifest"].read_text())
        mutate(manifest)
        self.write_json(case["chain_manifest"], manifest)

    def test_real_three_cycle_history_is_gap_free_and_counts_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            persisted = json.loads(case["chain_output"].read_text())

        self.assertEqual(result, persisted)
        self.assertEqual(result["chain_status"], "verified_gap_free_monotonic_history")
        self.assertEqual(result["cycle_count"], 3)
        self.assertEqual(result["continuity_link_count"], 2)
        self.assertEqual(result["first_progress_status"], "not_started")
        self.assertEqual(result["latest_progress_status"], "complete")
        self.assertEqual(result["cumulative_new_review_rows"], 2)
        self.assertEqual(result["cumulative_new_assigned_audio_hours"], round(4 / 3600, 9))
        self.assertTrue(result["exact_history_directory_coverage"])
        self.assertTrue(result["prior_shards_immutable"])
        self.assertTrue(result["ready_for_full_export_registry"])
        self.assertFalse(result["ready_for_counting"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_single_initial_cycle_is_valid(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), ((),))
            result = self.run_case(case)

        self.assertEqual(result["cycle_count"], 1)
        self.assertEqual(result["continuity_link_count"], 0)
        self.assertEqual(result["first_progress_report"], result["latest_progress_report"])
        self.assertFalse(result["ready_for_full_export_registry"])

    def test_history_directory_gaps_forks_and_output_inside_root_fail_closed(self):
        for mutation, expected in (
            ("missing", "coverage mismatch"),
            ("extra", "coverage mismatch"),
            ("directory", "not a regular file"),
            ("output_inside", "output must be outside"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "missing":
                        case["continuity_paths"][0].unlink()
                    elif mutation == "extra":
                        (case["history_root"] / "progress-000004.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    elif mutation == "directory":
                        path = case["continuity_paths"][0]
                        path.unlink()
                        path.mkdir()
                    else:
                        case["chain_output"] = case["history_root"] / "chain-audit.json"
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_manifest_sequence_path_and_first_link_fail_closed(self):
        for mutation, expected in (
            ("sequence", "sequence mismatch"),
            ("path", "path mismatch"),
            ("first_link", "first progress chain cycle cannot have continuity"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "sequence":
                        self.rewrite_manifest(
                            case,
                            lambda value: value["cycles"][1].__setitem__(
                                "sequence", 3
                            ),
                        )
                    elif mutation == "path":
                        self.rewrite_manifest(
                            case,
                            lambda value: value["cycles"][1].__setitem__(
                                "progress_report", value["cycles"][0]["progress_report"]
                            ),
                        )
                    else:
                        def add_first_link(value):
                            value["cycles"][0]["continuity_from_previous"] = value[
                                "cycles"
                            ][1]["continuity_from_previous"]
                            value["cycles"][0][
                                "continuity_from_previous_sha256"
                            ] = value["cycles"][1][
                                "continuity_from_previous_sha256"
                            ]

                        self.rewrite_manifest(case, add_first_link)
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_receipt_claims_and_adjacent_report_bindings_are_replayed(self):
        for mutation, expected in (
            ("metric", "new_review_rows mismatch"),
            ("wrong_predecessor", "before_progress_report path mismatch"),
            ("rollback", "previously_submitted_parts_missing"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation in {"metric", "wrong_predecessor"}:
                        receipt_path = case["continuity_paths"][1]
                        receipt = json.loads(receipt_path.read_text())
                        if mutation == "metric":
                            receipt["new_review_rows"] = 999
                        else:
                            first = case["progress_paths"][0]
                            receipt["inputs"]["before_progress_report"] = {
                                "path": str(first.resolve()),
                                "sha256": sha256_file(first),
                            }
                        self.write_json(receipt_path, receipt)
                        self.rewrite_manifest(
                            case,
                            lambda value: value["cycles"][2].__setitem__(
                                "continuity_from_previous_sha256",
                                sha256_file(receipt_path),
                            ),
                        )
                    else:
                        progress_path = case["progress_paths"][2]
                        progress = json.loads(progress_path.read_text())
                        progress["source_export_parts"] = []
                        reviewer = progress["reviewer_progress"]["reviewer-01"]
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
                                "complete": False,
                                "ready_for_full_export_registry": False,
                            }
                        )
                        progress.update(
                            {
                                "review_progress_status": "not_started",
                                "completed_review_rows": 0,
                                "remaining_review_rows": 2,
                                "completion_fraction": 0.0,
                                "completed_assigned_audio_hours": 0.0,
                                "submitted_part_count": 0,
                                "submitted_reviewer_count": 0,
                                "ready_for_full_export_registry": False,
                            }
                        )
                        self.write_json(progress_path, progress)
                        self.rewrite_manifest(
                            case,
                            lambda value: value["cycles"][2].__setitem__(
                                "progress_report_sha256", sha256_file(progress_path)
                            ),
                        )
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_manifest_and_source_pin_fail_closed(self):
        for mutation, expected in (
            ("manifest_hash", "sha256 mismatch"),
            ("source_pin", "sha256 mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    manifest_hash = None
                    source_pins_hash = None
                    if mutation == "manifest_hash":
                        manifest_hash = "0" * 64
                    else:
                        pins = json.loads(case["chain_source_pins"].read_text())
                        pins["sources"]["chain_auditor"]["sha256"] = "0" * 64
                        self.write_json(case["chain_source_pins"], pins)
                        source_pins_hash = sha256_file(case["chain_source_pins"])
                    with mock.patch.object(
                        auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(
                                case,
                                manifest_hash=manifest_hash,
                                source_pins_hash=source_pins_hash,
                            )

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
                        case["chain_output"].write_text("existing", encoding="utf-8")
                    elif mutation == "lock":
                        (root / ".chain-audit.json.review-progress-chain.lock").mkdir()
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
                        self.assertFalse(case["chain_output"].exists())
                    self.assertEqual(
                        list(root.glob(".chain-audit.json.staging-*")), []
                    )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_progress_chain_auditor_source_pins_v1.json"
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
