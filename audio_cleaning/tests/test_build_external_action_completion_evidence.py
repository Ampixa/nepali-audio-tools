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


builder = load_script("build_external_action_completion_evidence")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionCompletionEvidenceBuilderTest(unittest.TestCase):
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

    def write_case(
        self,
        root: Path,
        action_id: str = "authorize_omac_hf_for_rasa",
    ) -> dict:
        case = self.completion_fixture.write_case(root, action_id)
        completion = json.loads(case["completion"].read_text(encoding="utf-8"))
        construction_input = {
            "version": builder.INPUT_VERSION,
            "completion_id": completion["completion_id"],
            "created_at": completion["created_at"],
            "queue": completion["queue"],
            "action_id": completion["action_id"],
            "completion_evidence": completion["completion_evidence"],
            "custody_artifacts": completion["custody_artifacts"],
            "independent_review": completion["independent_review"],
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        case.update(
            {
                "construction_input": self.write_json(
                    root / "completion-construction-input.json", construction_input
                ),
                "builder_source_pins": self.write_source_pins(
                    root / "completion-builder-source-pins.json"
                ),
                "built_completion": root / "built-completion.json",
                "built_completion_audit": root / "built-completion.audit.json",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        construction_input_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            case["construction_input"],
            construction_input_hash or sha256_file(case["construction_input"]),
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["builder_source_pins"],
            source_pins_hash or sha256_file(case["builder_source_pins"]),
            case["built_completion"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action completion evidence construction"
        )
        return result

    def audit_built_completion(self, case: dict):
        audit_case = {
            **case,
            "completion": case["built_completion"],
            "output": case["built_completion_audit"],
        }
        return self.completion_fixture.run_case(audit_case)

    def mutate_input(self, case: dict, mutation) -> None:
        value = json.loads(case["construction_input"].read_text(encoding="utf-8"))
        mutation(value)
        self.write_json(case["construction_input"], value)

    def test_valid_input_builds_independently_auditable_completion_record(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            queue_hash = sha256_file(case["queue"])
            result = self.run_case(case)
            persisted = json.loads(case["built_completion"].read_text(encoding="utf-8"))
            audit = self.audit_built_completion(case)

            self.assertEqual(result, persisted)
            self.assertEqual(result["owner_role"], "infrastructure_security_owner")
            self.assertEqual(result["action_class"], "credential_authorization")
            self.assertEqual(result["prior_status"], "awaiting_explicit_authorization")
            self.assertEqual(result["counted_hours"], 0.0)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertTrue(audit["ready_for_owner_queue_revision"])
            self.assertFalse(audit["external_action_automatically_closed"])
            self.assertFalse(audit["substantive_external_facts_machine_verified"])
            self.assertEqual(sha256_file(case["queue"]), queue_hash)

    def test_all_six_dependency_free_action_shapes_build_and_audit(self):
        action_ids = [
            row["action_id"]
            for row in self.completion_fixture.actions()
            if not row["dependencies"]
        ]
        for action_id in action_ids:
            with self.subTest(action_id=action_id):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir), action_id)
                    result = self.run_case(case)
                    audit = self.audit_built_completion(case)
                self.assertEqual(result["action_id"], action_id)
                self.assertEqual(audit["action_id"], action_id)

    def test_dependent_actions_remain_blocked_until_later_queue_revision(self):
        for action_id in (
            "contract_two_hour_prompt_pilot",
            "contract_twenty_hour_recording_pilot",
        ):
            with self.subTest(action_id=action_id):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir), action_id)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, "later prerequisite-bound"):
                            self.call(case)
                    self.assertFalse(case["built_completion"].exists())

    def test_input_identity_timing_sensitive_data_and_zero_hours_fail_closed(self):
        mutations = (
            (
                "version",
                lambda value: value.__setitem__("version", "wrong"),
                "version mismatch",
            ),
            (
                "completion_id",
                lambda value: value.__setitem__("completion_id", "INVALID ID"),
                "ID mismatch",
            ),
            (
                "action_id",
                lambda value: value.__setitem__("action_id", "unknown_action"),
                "not open",
            ),
            (
                "queue_identity",
                lambda value: value["queue"].__setitem__("sha256", "0" * 64),
                "evidence identity mismatch",
            ),
            (
                "future_creation",
                lambda value: value.__setitem__(
                    "created_at", "2100-01-01T00:00:00+00:00"
                ),
                "in the future",
            ),
            (
                "sensitive_key",
                lambda value: value["completion_evidence"].__setitem__(
                    "api_key", "redacted"
                ),
                "sensitive key",
            ),
            (
                "credential_like",
                lambda value: value["completion_evidence"].__setitem__(
                    "authorized_host_id", "hf_abcdefghijklmnopqrstuvwxyz"
                ),
                "credential-like value",
            ),
            (
                "counted_hours",
                lambda value: value.__setitem__("counted_hours", 1.0),
                "must be exactly zero",
            ),
            (
                "accepted_hours",
                lambda value: value.__setitem__("final_accepted_hours", 1.0),
                "must be exactly zero",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.mutate_input(case, mutation)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["built_completion"].exists())

    def test_completion_fields_custody_and_review_fail_independent_validation(self):
        mutations = (
            (
                "missing_field",
                lambda value: value["completion_evidence"].pop("authorized_host_id"),
                "fields do not exactly match",
            ),
            (
                "broader_scope",
                lambda value: value["completion_evidence"].__setitem__(
                    "authorization_scope", "broader_scope"
                ),
                "authorization scope",
            ),
            (
                "payload_in_repository",
                lambda value: value["custody_artifacts"][0].__setitem__(
                    "payload_in_repository", True
                ),
                "must be false",
            ),
            (
                "access_class",
                lambda value: value["custody_artifacts"][0].__setitem__(
                    "access_control_class", "public"
                ),
                "access-control class mismatch",
            ),
            (
                "owner_is_reviewer",
                lambda value: value["independent_review"].__setitem__(
                    "reviewer_role", "infrastructure_security_owner"
                ),
                "must differ",
            ),
            (
                "review_false",
                lambda value: value["independent_review"].__setitem__(
                    "artifact_hashes_verified", False
                ),
                "must be true",
            ),
            (
                "review_future",
                lambda value: value["independent_review"].__setitem__(
                    "reviewed_at", "2100-01-01T00:00:00+00:00"
                ),
                "review time is in the future",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.mutate_input(case, mutation)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_hashes_and_queue_evidence_drift_fail(self):
        for mutation, expected in (
            ("construction_input_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation in {
                        "construction_input_hash",
                        "queue_hash",
                        "source_pins_hash",
                    }:
                        kwargs[mutation] = "0" * 64
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["built_completion"].exists())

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
                        case["built_completion"] = case["construction_input"]
                    elif mutation == "output":
                        case["built_completion"].write_text(
                            "existing\n", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (root / ".built-completion.json.completion-builder.lock").mkdir()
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
                        self.assertFalse(case["built_completion"].exists())
                    self.assertEqual(
                        list(root.glob(".built-completion.json.staging-*")), []
                    )

    def test_input_change_during_publication_fails_closed(self):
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
                    case["construction_input"].write_text("{}\n", encoding="utf-8")

            with (
                mock.patch.object(
                    builder, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(builder.os, "rename", side_effect=rename_then_change),
            ):
                with self.assertRaisesRegex(ValueError, "construction_input changed"):
                    self.call(case)

            self.assertFalse(case["built_completion"].exists())
            self.assertEqual(list(root.glob(".built-completion.json.candidate-*")), [])

    def test_checked_in_source_registry_is_exact(self):
        path = SOURCES / "external_action_completion_evidence_builder_source_pins_v1.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(builder.SOURCE_PATHS))
        for label, source_path in builder.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
