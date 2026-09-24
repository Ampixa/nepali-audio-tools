from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import test_audit_external_action_queue_revision


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
revision_tests = test_audit_external_action_queue_revision


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_script("build_external_action_queue_revision")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionQueueRevisionBuilderTest(unittest.TestCase):
    def setUp(self):
        self.revision_fixture = revision_tests.ExternalActionQueueRevisionAuditorTest()
        self.revision_fixture.setUp()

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
        action_ids: tuple[str, ...] = ("authorize_omac_hf_for_rasa",),
    ) -> dict:
        case = self.revision_fixture.write_case(root, action_ids)
        revision = json.loads(case["revision"].read_text(encoding="utf-8"))
        authorization = {
            "version": builder.AUTHORIZATION_VERSION,
            "revision_id": revision["revision_id"],
            "revision_created_at": revision["created_at"],
            "prior_queue": revision["prior_queue"],
            "completed_actions": revision["completed_actions"],
            "owner_authorization": revision["owner_authorization"],
            "automatic_replacement_authorized": False,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        case.update(
            {
                "authorization": self.write_json(
                    root / "revision-construction-authorization.json", authorization
                ),
                "builder_source_pins": self.write_source_pins(
                    root / "revision-builder-source-pins.json"
                ),
                "built_revision": root / "built-revision.json",
                "built_revision_audit": root / "built-revision.audit.json",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        authorization_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            case["authorization"],
            authorization_hash or sha256_file(case["authorization"]),
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["builder_source_pins"],
            source_pins_hash or sha256_file(case["builder_source_pins"]),
            case["built_revision"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action queue revision construction"
        )
        return result

    def audit_built_revision(self, case: dict):
        audit_case = {
            **case,
            "revision": case["built_revision"],
            "revision_output": case["built_revision_audit"],
        }
        return self.revision_fixture.run_case(audit_case)

    def mutate_authorization(self, case: dict, mutation) -> None:
        value = json.loads(case["authorization"].read_text(encoding="utf-8"))
        mutation(value)
        self.write_json(case["authorization"], value)

    def test_valid_authorization_builds_independently_auditable_revision(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            queue_hash = sha256_file(case["queue"])
            result = self.run_case(case)
            persisted = json.loads(case["built_revision"].read_text(encoding="utf-8"))
            audit = self.audit_built_revision(case)

            self.assertEqual(result, persisted)
            self.assertEqual(result["version"], builder.revision_auditor.REVISION_VERSION)
            self.assertEqual(result["open_action_count"], 7)
            self.assertFalse(result["automatic_replacement_authorized"])
            self.assertEqual(result["counted_hours"], 0.0)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertTrue(audit["ready_for_manual_queue_replacement"])
            self.assertFalse(audit["queue_automatically_replaced"])
            self.assertFalse(audit["actions_automatically_closed"])
            self.assertEqual(sha256_file(case["queue"]), queue_hash)

    def test_multiple_completions_build_dependency_safe_replacement_queue(self):
        action_ids = (
            "send_prompt_authoring_rfi",
            "authorize_omac_hf_for_rasa",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root, action_ids)
            result = self.run_case(case)
            self.audit_built_revision(case)
            queue = json.loads(case["queue"].read_text(encoding="utf-8"))
            replacement = {
                **queue,
                "actions": result["open_actions"],
                "open_action_count": result["open_action_count"],
            }
            replacement_path = self.write_json(root / "replacement.json", replacement)
            report = builder.revision_auditor.completion_auditor.queue_auditor.audit(
                replacement_path, case["repo_root"]
            )

        contract = next(
            row
            for row in result["open_actions"]
            if row["action_id"] == "contract_two_hour_prompt_pilot"
        )
        self.assertEqual(contract["dependencies"], [])
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["issue_count"], 0)

    def test_authorization_shape_identity_timing_and_zero_hours_fail_closed(self):
        mutations = (
            (
                "version",
                lambda value: value.__setitem__("version", "wrong"),
                "version mismatch",
            ),
            (
                "revision_id",
                lambda value: value.__setitem__("revision_id", "INVALID ID"),
                "ID mismatch",
            ),
            (
                "queue_identity",
                lambda value: value["prior_queue"].__setitem__("sha256", "0" * 64),
                "evidence identity mismatch",
            ),
            (
                "owner_role",
                lambda value: value["owner_authorization"].__setitem__(
                    "owner_role", "procurement_owner"
                ),
                "owner role mismatch",
            ),
            (
                "owner_false",
                lambda value: value["owner_authorization"].__setitem__(
                    "queue_replacement_authorized", False
                ),
                "must be true",
            ),
            (
                "authorization_early",
                lambda value: value["owner_authorization"].__setitem__(
                    "authorized_at", "2026-07-01T00:00:00+00:00"
                ),
                "predates the revision",
            ),
            (
                "authorization_future",
                lambda value: value["owner_authorization"].__setitem__(
                    "authorized_at", "2100-01-01T00:00:00+00:00"
                ),
                "in the future",
            ),
            (
                "revision_future",
                lambda value: value.__setitem__(
                    "revision_created_at", "2100-01-01T00:00:00+00:00"
                ),
                "creation time is in the future",
            ),
            (
                "automatic_replacement",
                lambda value: value.__setitem__(
                    "automatic_replacement_authorized", True
                ),
                "must remain disabled",
            ),
            (
                "counted_hours",
                lambda value: value.__setitem__("counted_hours", 1.0),
                "must be exactly zero",
            ),
            (
                "credential_like",
                lambda value: value["owner_authorization"].__setitem__(
                    "authorization_reference", "hf_abcdefghijklmnopqrstuvwxyz"
                ),
                "credential-like value",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.mutate_authorization(case, mutation)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["built_revision"].exists())

    def test_completion_set_order_duplicates_and_chronology_fail_closed(self):
        for label, mutation, expected in (
            (
                "unsorted",
                lambda value: value["completed_actions"].reverse(),
                "unique and sorted",
            ),
            (
                "duplicate_audit",
                lambda value: value["completed_actions"][1].__setitem__(
                    "completion_audit", value["completed_actions"][0]["completion_audit"]
                ),
                "audit paths must be unique",
            ),
            (
                "revision_predates_audit",
                lambda value: (
                    value.__setitem__(
                        "revision_created_at", "2026-07-01T00:00:00+00:00"
                    ),
                    value["owner_authorization"].__setitem__(
                        "authorized_at", "2026-07-02T00:00:00+00:00"
                    ),
                ),
                "predates a completion audit",
            ),
        ):
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(
                        Path(temp_dir),
                        ("authorize_omac_hf_for_rasa", "send_vendor_no_audio_rfi"),
                    )
                    self.mutate_authorization(case, mutation)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_forged_completion_audit_fails_independent_validation(self):
        for label, mutation, expected in (
            (
                "action_id",
                lambda report: report.__setitem__(
                    "action_id", "send_vendor_no_audio_rfi"
                ),
                "identity mismatch",
            ),
            (
                "readiness",
                lambda report: report.__setitem__(
                    "ready_for_owner_queue_revision", False
                ),
                "identity mismatch",
            ),
            (
                "hours",
                lambda report: report.__setitem__("candidate_audio_hours", 1.0),
                "must be exactly zero",
            ),
        ):
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    audit_path = case["completions"][0]["audit"]
                    report = json.loads(audit_path.read_text(encoding="utf-8"))
                    mutation(report)
                    self.write_json(audit_path, report)
                    self.mutate_authorization(
                        case,
                        lambda value: value["completed_actions"][0][
                            "completion_audit"
                        ].__setitem__("sha256", sha256_file(audit_path)),
                    )
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_hashes_and_changed_underlying_evidence_fail(self):
        for mutation, expected in (
            ("authorization_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("completion_record", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation in {
                        "authorization_hash",
                        "queue_hash",
                        "source_pins_hash",
                    }:
                        kwargs[mutation] = "0" * 64
                    elif mutation == "completion_record":
                        case["completions"][0]["completion"].write_text(
                            "{}\n", encoding="utf-8"
                        )
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["built_revision"].exists())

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
                        case["built_revision"] = case["authorization"]
                    elif mutation == "output":
                        case["built_revision"].write_text(
                            "existing\n", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (root / ".built-revision.json.queue-revision-builder.lock").mkdir()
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
                        self.assertFalse(case["built_revision"].exists())
                    self.assertEqual(list(root.glob(".built-revision.json.staging-*")), [])

    def test_completion_change_during_publication_fails_closed(self):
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
                    case["completions"][0]["completion"].write_text(
                        "{}\n", encoding="utf-8"
                    )

            with (
                mock.patch.object(
                    builder, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(builder.os, "rename", side_effect=rename_then_change),
            ):
                with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                    self.call(case)

            self.assertFalse(case["built_revision"].exists())
            self.assertEqual(list(root.glob(".built-revision.json.candidate-*")), [])

    def test_checked_in_source_registry_is_exact(self):
        path = SOURCES / "external_action_queue_revision_builder_source_pins_v1.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(builder.SOURCE_PATHS))
        for label, source_path in builder.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
