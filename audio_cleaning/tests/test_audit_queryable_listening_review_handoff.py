from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import (
    test_build_queryable_listening_review_ui_registry as ui_registry_fixture,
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


handoff_auditor = load_script("audit_queryable_listening_review_handoff")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewHandoffAuditorTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return path

    def write_case(self, root: Path) -> dict:
        fixture = ui_registry_fixture.QueryableListeningReviewUiRegistryBuilderTest()
        case = fixture.write_case(root)
        with mock.patch.object(
            ui_registry_fixture.registry_builder,
            "require_heavy_worker",
            return_value=64 * 1024**3,
        ):
            fixture.call(case)
        source_pins = self.write_json(
            root / "handoff-auditor-pins.json",
            {
                "version": handoff_auditor.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(path)}
                    for label, path in handoff_auditor.SOURCE_PATHS.items()
                },
            },
        )
        case["registry_summary"] = (
            case["ui_registry_output"] / handoff_auditor.SUMMARY_FILENAME
        )
        case["registry"] = (
            case["ui_registry_output"] / handoff_auditor.REGISTRY_FILENAME
        )
        case["handoff_source_pins"] = source_pins
        case["handoff_output"] = root / "handoff-audit.json"
        return case

    def call(self, case: dict):
        return handoff_auditor.audit(
            case["summary"],
            sha256_file(case["summary"]),
            case["registry_summary"],
            sha256_file(case["registry_summary"]),
            case["maximum_assigned_audio_hours"],
            case["handoff_source_pins"],
            sha256_file(case["handoff_source_pins"]),
            case["handoff_output"],
        )

    def run_case(self, case: dict):
        with mock.patch.object(
            handoff_auditor,
            "require_heavy_worker",
            return_value=64 * 1024**3,
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review handoff audit"
        )
        return result

    def test_audits_real_registry_v2_handoff(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            persisted = json.loads(case["handoff_output"].read_text())

        self.assertEqual(result, persisted)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["auditor_version"], handoff_auditor.AUDITOR_VERSION)
        self.assertEqual(result["expected_maximum_assigned_audio_hours"], 20.0)
        self.assertEqual(result["assigned_audio_hours"], round(4 / 3600, 9))
        self.assertEqual(result["reviewer_count"], 1)
        self.assertEqual(result["review_rows"], 2)
        self.assertEqual(result["shard_count"], 2)
        self.assertGreater(result["evidence_file_count"], 10)
        self.assertTrue(result["ready_for_authorized_review_release"])
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertFalse(result["remote_action_taken"])

    def test_expected_ceiling_must_match_and_be_positive_finite(self):
        for value, expected in (
            (19.0, "maximum assigned audio hours mismatch"),
            (0, "must be a positive finite number"),
            (True, "must be a positive finite number"),
            (float("nan"), "must be a positive finite number"),
        ):
            with self.subTest(value=value):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    case["maximum_assigned_audio_hours"] = value
                    with mock.patch.object(
                        handoff_auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["handoff_output"].exists())

    def test_changed_nested_evidence_and_directory_coverage_fail_closed(self):
        for mutation, expected in (
            ("registry", "sha256 mismatch"),
            ("html", "sha256 mismatch"),
            ("assignment_input", "sha256 mismatch"),
            ("extra_file", "directory coverage mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "registry":
                        case["registry"].write_text("changed", encoding="utf-8")
                    elif mutation == "html":
                        registry = json.loads(case["registry"].read_text())
                        Path(
                            registry["reviewers"][0]["shards"][0]["review_html"]
                        ).write_text("changed", encoding="utf-8")
                    elif mutation == "assignment_input":
                        assignment = json.loads(case["summary"].read_text())
                        Path(assignment["inputs"]["reviewer_roster"]["path"]).write_text(
                            "changed", encoding="utf-8"
                        )
                    else:
                        (case["ui_output"] / "unexpected.txt").write_text(
                            "unexpected", encoding="utf-8"
                        )
                    with mock.patch.object(
                        handoff_auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["handoff_output"].exists())

    def test_resigned_aggregate_or_substituted_path_fails_closed(self):
        for mutation, expected in (
            ("aggregate", "aggregate mismatch"),
            ("path", "review UI registry path mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    summary = json.loads(case["registry_summary"].read_text())
                    if mutation == "aggregate":
                        registry = json.loads(case["registry"].read_text())
                        registry["assigned_audio_hours"] = 0.001
                        self.write_json(case["registry"], registry)
                        summary["assigned_audio_hours"] = 0.001
                        summary["registry"]["sha256"] = sha256_file(case["registry"])
                    else:
                        substituted = root / "substituted-registry.json"
                        substituted.write_bytes(case["registry"].read_bytes())
                        summary["registry"]["path"] = str(substituted.resolve())
                    self.write_json(case["registry_summary"], summary)
                    with mock.patch.object(
                        handoff_auditor,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["handoff_output"].exists())

    def test_changed_source_pins_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            pins = json.loads(case["handoff_source_pins"].read_text())
            pins["sources"]["auditor"]["sha256"] = "0" * 64
            self.write_json(case["handoff_source_pins"], pins)
            with mock.patch.object(
                handoff_auditor,
                "require_heavy_worker",
                return_value=64 * 1024**3,
            ):
                with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                    self.call(case)
            self.assertFalse(case["handoff_output"].exists())

    def test_output_lock_and_interruption_fail_without_partial_publication(self):
        for mutation, expected, exception_type in (
            ("output", "output already exists", ValueError),
            ("lock", "lock already exists", ValueError),
            ("interrupt", "synthetic interruption", RuntimeError),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    lock_path = root / ".handoff-audit.json.handoff-audit.lock"
                    if mutation == "output":
                        case["handoff_output"].write_text("existing", encoding="utf-8")
                    elif mutation == "lock":
                        lock_path.mkdir()
                    rename_patch = (
                        mock.patch.object(
                            handoff_auditor.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(
                            handoff_auditor.os,
                            "rename",
                            wraps=handoff_auditor.os.rename,
                        )
                    )
                    with (
                        mock.patch.object(
                            handoff_auditor,
                            "require_heavy_worker",
                            return_value=64 * 1024**3,
                        ),
                        rename_patch,
                    ):
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation != "output":
                        self.assertFalse(case["handoff_output"].exists())
                    self.assertEqual(list(root.glob(".handoff-audit.json.*.tmp")), [])
                    if mutation != "lock":
                        self.assertFalse(lock_path.exists())

    def test_checked_in_source_pins_are_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_handoff_auditor_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], handoff_auditor.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(handoff_auditor.SOURCE_PATHS))
        for label, source_path in handoff_auditor.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label],
                {"sha256": sha256_file(source_path)},
            )


if __name__ == "__main__":
    unittest.main()
