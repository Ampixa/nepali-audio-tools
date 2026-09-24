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


registry_builder = load_script("build_queryable_listening_review_ui_registry")
ui_builder = registry_builder.ui_builder


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewUiRegistryBuilderTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_case(self, root: Path) -> dict:
        fixture = QueryableListeningReviewExportRegistryBuilderTest()
        case = fixture.write_case(root)
        ui_root = root / "review-uis"
        ui_root.mkdir()
        ui_output = ui_root / "reviewer-01"
        canonical_ui_pins = registry_builder.CANONICAL_UI_SOURCE_PINS_PATH
        with mock.patch.object(
            ui_builder, "require_heavy_worker", return_value=64 * 1024**3
        ):
            ui_builder.build(
                case["summary"],
                sha256_file(case["summary"]),
                "reviewer-01",
                canonical_ui_pins,
                sha256_file(canonical_ui_pins),
                ui_output,
                1,
                1.0,
            )
        registry_pins = self.write_json(
            root / "ui-registry-pins.json",
            {
                "version": registry_builder.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(path)}
                    for label, path in registry_builder.SOURCE_PATHS.items()
                },
            },
        )
        case["ui_root"] = ui_root
        case["ui_output"] = ui_output
        case["ui_summary"] = ui_output / ui_builder.SUMMARY_FILENAME
        case["ui_registry_pins"] = registry_pins
        case["ui_registry_output"] = root / "review-ui-registry"
        case["maximum_assigned_audio_hours"] = 20.0
        return case

    def call(self, case: dict):
        return registry_builder.build(
            case["summary"],
            sha256_file(case["summary"]),
            case["ui_root"],
            case["ui_registry_pins"],
            sha256_file(case["ui_registry_pins"]),
            case["maximum_assigned_audio_hours"],
            case["ui_registry_output"],
        )

    def run_case(self, case: dict):
        with mock.patch.object(
            registry_builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review UI registry construction"
        )
        return result

    def mutate_summary(self, case: dict, mutate) -> None:
        value = json.loads(case["ui_summary"].read_text())
        mutate(value)
        self.write_json(case["ui_summary"], value)

    def test_builds_one_assignment_bound_handoff_registry(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            registry_path = (
                case["ui_registry_output"] / registry_builder.REGISTRY_FILENAME
            )
            registry = json.loads(registry_path.read_text())
            persisted = json.loads(
                (case["ui_registry_output"] / registry_builder.SUMMARY_FILENAME).read_text()
            )

        self.assertEqual(result, persisted)
        self.assertEqual(result["reviewer_count"], 1)
        self.assertEqual(result["review_rows"], 2)
        self.assertEqual(result["shard_count"], 2)
        self.assertEqual(result["maximum_assigned_audio_hours"], 20.0)
        self.assertEqual(result["assigned_audio_hours"], round(4 / 3600, 9))
        self.assertTrue(result["ready_for_review_handoff"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(registry["version"], registry_builder.REGISTRY_VERSION)
        self.assertEqual(registry["maximum_assigned_audio_hours"], 20.0)
        self.assertEqual(registry["assigned_audio_hours"], round(4 / 3600, 9))
        self.assertEqual(registry["reviewers"][0]["reviewer_id"], "reviewer-01")
        self.assertEqual(
            [
                shard["expected_export_filename"]
                for shard in registry["reviewers"][0]["shards"]
            ],
            [
                "reviewer-01.part-00001.jsonl",
                "reviewer-01.part-00002.jsonl",
            ],
        )
        self.assertEqual(
            [
                (shard["start_review_index"], shard["end_review_index"])
                for shard in registry["reviewers"][0]["shards"]
            ],
            [(1, 1), (2, 2)],
        )

    def test_registry_is_deterministic_across_output_roots(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            self.run_case(case)
            first = (
                case["ui_registry_output"] / registry_builder.REGISTRY_FILENAME
            ).read_bytes()
            case["ui_registry_output"] = Path(temp_dir) / "review-ui-registry-2"
            self.run_case(case)
            second = (
                case["ui_registry_output"] / registry_builder.REGISTRY_FILENAME
            ).read_bytes()
        self.assertEqual(first, second)

    def test_assigned_playback_hours_must_not_exceed_authorized_ceiling(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            case["maximum_assigned_audio_hours"] = 0.001
            with mock.patch.object(
                registry_builder,
                "require_heavy_worker",
                return_value=64 * 1024**3,
            ):
                with self.assertRaisesRegex(
                    ValueError,
                    "exceeds maximum assigned audio hours",
                ):
                    self.call(case)
            self.assertFalse(case["ui_registry_output"].exists())

    def test_assigned_playback_hour_ceiling_must_be_positive_and_finite(self):
        for value in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(value=value):
                with mock.patch.object(
                    registry_builder,
                    "require_heavy_worker",
                    return_value=64 * 1024**3,
                ):
                    with self.assertRaisesRegex(
                        ValueError,
                        "maximum_assigned_audio_hours must be a positive finite number",
                    ):
                        registry_builder.build(
                            Path("missing-assignment-summary.json"),
                            "0" * 64,
                            Path("missing-review-ui-root"),
                            Path("missing-source-pins.json"),
                            "0" * 64,
                            value,
                            Path("missing-output-root"),
                        )

    def test_reviewer_and_directory_coverage_is_exact(self):
        for mutation, expected in (
            ("missing", "review UI root coverage mismatch"),
            ("extra_reviewer", "review UI root coverage mismatch"),
            ("extra_file", "review UI directory coverage mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "missing":
                        case["ui_output"].rename(Path(temp_dir) / "removed-ui")
                    elif mutation == "extra_reviewer":
                        (case["ui_root"] / "reviewer-02").mkdir()
                    else:
                        (case["ui_output"] / "unexpected.txt").write_text(
                            "unexpected", encoding="utf-8"
                        )
                    with mock.patch.object(
                        registry_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_mutated_ui_identity_ranges_exports_and_html_fail_closed(self):
        cases = (
            (
                "identity",
                lambda case: self.mutate_summary(
                    case,
                    lambda value: value.__setitem__("reviewer_id", "reviewer-02"),
                ),
                "summary identity mismatch",
            ),
            (
                "range",
                lambda case: self.mutate_summary(
                    case,
                    lambda value: value["shards"][0].__setitem__(
                        "start_review_index", 2
                    ),
                ),
                "shard range mismatch",
            ),
            (
                "export",
                lambda case: self.mutate_summary(
                    case,
                    lambda value: value["shards"][0].__setitem__(
                        "export_filename", "substituted.jsonl"
                    ),
                ),
                "export filename mismatch",
            ),
            (
                "source_pins",
                lambda case: self.mutate_summary(
                    case,
                    lambda value: value["inputs"]["source_pins"].__setitem__(
                        "path", "/tmp/substituted-pins.json"
                    ),
                ),
                "source pins evidence mismatch",
            ),
            (
                "html",
                lambda case: Path(
                    json.loads(case["ui_summary"].read_text())["shards"][0]["html"][
                        "path"
                    ]
                ).write_text("changed", encoding="utf-8"),
                "sha256 mismatch",
            ),
        )
        for name, mutate, expected in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    mutate(case)
                    with mock.patch.object(
                        registry_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["ui_registry_output"].exists())

    def test_changed_pins_collisions_and_interruption_fail_closed(self):
        for mutation, expected, exception_type in (
            ("summary_hash", "sha256 mismatch", ValueError),
            ("source_pin", "sha256 mismatch", ValueError),
            ("output", "output root already exists", ValueError),
            ("lock", "lock already exists", ValueError),
            ("interrupt", "synthetic interruption", RuntimeError),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    summary_hash = sha256_file(case["summary"])
                    pins_hash = sha256_file(case["ui_registry_pins"])
                    if mutation == "summary_hash":
                        summary_hash = "0" * 64
                    elif mutation == "source_pin":
                        pins = json.loads(case["ui_registry_pins"].read_text())
                        pins["sources"]["registry_builder"]["sha256"] = "0" * 64
                        self.write_json(case["ui_registry_pins"], pins)
                        pins_hash = sha256_file(case["ui_registry_pins"])
                    elif mutation == "output":
                        case["ui_registry_output"].mkdir()
                    elif mutation == "lock":
                        (root / ".review-ui-registry.review-ui-registry.lock").mkdir()
                    rename_patch = (
                        mock.patch.object(
                            registry_builder.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(
                            registry_builder.os,
                            "rename",
                            wraps=registry_builder.os.rename,
                        )
                    )
                    with (
                        mock.patch.object(
                            registry_builder,
                            "require_heavy_worker",
                            return_value=64 * 1024**3,
                        ),
                        rename_patch,
                    ):
                        with self.assertRaisesRegex(exception_type, expected):
                            registry_builder.build(
                                case["summary"],
                                summary_hash,
                                case["ui_root"],
                                case["ui_registry_pins"],
                                pins_hash,
                                case["maximum_assigned_audio_hours"],
                                case["ui_registry_output"],
                            )
                    if mutation != "output":
                        self.assertFalse(case["ui_registry_output"].exists())
                    self.assertEqual(
                        list(root.glob(".review-ui-registry.staging-*")), []
                    )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_ui_registry_builder_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], registry_builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(registry_builder.SOURCE_PATHS))
        for label, source_path in registry_builder.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
