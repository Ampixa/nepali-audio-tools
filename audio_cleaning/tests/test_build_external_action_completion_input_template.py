from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import test_audit_external_action_completion_evidence


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
completion_tests = test_audit_external_action_completion_evidence


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_script("build_external_action_completion_input_template")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionCompletionInputTemplateBuilderTest(unittest.TestCase):
    def setUp(self):
        self.completion_fixture = (
            completion_tests.ExternalActionCompletionEvidenceAuditorTest()
        )

    def write_json(self, path: Path, value: object) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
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

    def write_case(self, root: Path) -> dict:
        case = self.completion_fixture.write_case(root)
        case.update(
            {
                "template_source_pins": self.write_source_pins(
                    root / "completion-template-source-pins.json"
                ),
                "template_output": root / "completion-input-template.json",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        action_id: str = "authorize_omac_hf_for_rasa",
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            action_id,
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["template_source_pins"],
            source_pins_hash or sha256_file(case["template_source_pins"]),
            case["template_output"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action completion input template construction"
        )
        return result

    def test_valid_template_is_draft_only_and_contains_no_completion_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            queue_hash = sha256_file(case["queue"])
            result = self.run_case(case)
            persisted = json.loads(case["template_output"].read_text(encoding="utf-8"))

            self.assertEqual(result, persisted)
            self.assertEqual(result["dependency_status"], "eligible_for_external_evidence_intake")
            self.assertFalse(result["completion_claimed"])
            self.assertFalse(result["external_action_performed"])
            self.assertFalse(result["ready_for_completion_builder"])
            self.assertFalse(result["automatic_action_closure_authorized"])
            self.assertEqual(result["candidate_audio_hours"], 0.0)
            self.assertEqual(result["counted_hours"], 0.0)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertIsNone(result["construction_input_skeleton"]["created_at"])
            self.assertEqual(result["construction_input_skeleton"]["custody_artifacts"], [])
            self.assertIsNone(result["construction_input_skeleton"]["independent_review"])
            self.assertTrue(
                all(
                    row["supplied_value"] is None
                    for row in result["completion_evidence_requirements"]
                )
            )
            self.assertEqual(sha256_file(case["queue"]), queue_hash)

    def test_every_open_action_has_exact_fields_types_dependencies_and_custody_class(self):
        for action in self.completion_fixture.actions():
            with self.subTest(action_id=action["action_id"]):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    result = self.run_case(case, action_id=action["action_id"])
                requirements = result["completion_evidence_requirements"]
                self.assertEqual(
                    [row["field_name"] for row in requirements],
                    action["completion_evidence_fields"],
                )
                self.assertEqual(result["dependency_ids"], action["dependencies"])
                self.assertEqual(
                    result["dependency_status"],
                    "blocked_pending_prerequisite_bound_queue_revision"
                    if action["dependencies"]
                    else "eligible_for_external_evidence_intake",
                )
                self.assertEqual(
                    result["custody_artifact_requirements"][
                        "required_access_control_class"
                    ],
                    builder.completion_auditor.ACCESS_CONTROL_CLASSES[
                        action["action_class"]
                    ],
                )
                self.assertEqual(
                    list(result["construction_input_skeleton"]["completion_evidence"]),
                    action["completion_evidence_fields"],
                )
                self.assertFalse(result["ready_for_completion_builder"])

    def test_field_requirement_types_and_constraints_match_completion_contract(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            credential = self.run_case(case)
        requirements = {
            row["field_name"]: row
            for row in credential["completion_evidence_requirements"]
        }
        self.assertEqual(requirements["credential_handling_confirmation"]["value_type"], "boolean")
        self.assertEqual(requirements["credential_handling_confirmation"]["constraint"], "must_be_true")
        self.assertEqual(requirements["authorization_timestamp"]["value_type"], "timezone_aware_timestamp")
        self.assertEqual(requirements["authorization_scope"]["constraint"], "must_equal_action_blocking_scope")

        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            staffing = self.run_case(
                case, action_id="staff_twenty_hour_listening_pilot"
            )
        requirements = {
            row["field_name"]: row
            for row in staffing["completion_evidence_requirements"]
        }
        self.assertEqual(
            requirements["assignment_summary_sha256"]["value_type"],
            "lowercase_sha256",
        )
        self.assertEqual(
            requirements["assignment_summary_sha256"]["constraint"],
            "must_match_a_custody_artifact_sha256",
        )
        self.assertEqual(
            requirements["maximum_assigned_playback_hours"]["value_type"],
            "nonnegative_number",
        )
        self.assertEqual(
            requirements["maximum_assigned_playback_hours"]["constraint"],
            "must_be_at_most_20",
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            budget = self.run_case(
                case, action_id="approve_commissioned_budget_envelope"
            )
        requirements = {
            row["field_name"]: row
            for row in budget["completion_evidence_requirements"]
        }
        self.assertEqual(
            requirements["approved_stage_ids"]["value_type"],
            "array_of_nonempty_opaque_identifiers",
        )

    def test_unknown_action_stale_hashes_and_queue_evidence_fail_closed(self):
        for mutation, expected in (
            ("unknown_action", "not open"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation == "unknown_action":
                        kwargs["action_id"] = "unknown_action"
                    elif mutation in {"queue_hash", "source_pins_hash"}:
                        kwargs[mutation] = "0" * 64
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["template_output"].exists())

    def test_unsafe_output_lock_and_interruption_are_transactional(self):
        for mutation, expected in (
            ("protected", "overlaps a protected input"),
            ("output", "output already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if mutation == "protected":
                        case["template_output"] = case["queue"]
                    elif mutation == "output":
                        case["template_output"].write_text(
                            "existing\n", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (root / ".completion-input-template.json.completion-template.lock").mkdir()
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
                            builder, "require_heavy_worker", return_value=64 * 1024**3
                        ),
                        patcher,
                    ):
                        exception_type = RuntimeError if mutation == "interrupt" else ValueError
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation not in {"output", "protected"}:
                        self.assertFalse(case["template_output"].exists())
                    self.assertEqual(
                        list(root.glob(".completion-input-template.json.staging-*")), []
                    )

    def test_queue_evidence_change_during_publication_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            original_rename = builder.os.rename
            rename_count = 0

            def rename_then_change(source, destination):
                nonlocal rename_count
                original_rename(source, destination)
                rename_count += 1
                if rename_count == 1:
                    case["support"].write_text("changed\n", encoding="utf-8")

            with (
                mock.patch.object(
                    builder, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(builder.os, "rename", side_effect=rename_then_change),
            ):
                with self.assertRaisesRegex(ValueError, "queue_evidence.*changed"):
                    self.call(case)

            self.assertFalse(case["template_output"].exists())
            self.assertEqual(
                list(root.glob(".completion-input-template.json.candidate-*")), []
            )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "external_action_completion_input_template_builder_source_pins_v1.json"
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
