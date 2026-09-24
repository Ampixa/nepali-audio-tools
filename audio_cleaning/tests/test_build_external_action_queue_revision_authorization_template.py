from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import (
    test_audit_external_action_completion_evidence_packet,
)


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
audit_packet_tests = test_audit_external_action_completion_evidence_packet


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_script("build_external_action_queue_revision_authorization_template")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionQueueRevisionAuthorizationTemplateBuilderTest(unittest.TestCase):
    def setUp(self):
        self.audit_packet_fixture = (
            audit_packet_tests.ExternalActionCompletionEvidencePacketAuditorTest()
        )
        self.audit_packet_fixture.setUp()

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

    def write_revision_source_pins(self, path: Path) -> Path:
        return self.write_json(
            path,
            {
                "version": builder.revision_builder.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in builder.revision_builder.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(
        self,
        root: Path,
        action_ids: tuple[str, ...] = (
            "send_prompt_authoring_rfi",
            "approve_commissioned_rights_terms",
        ),
    ) -> dict:
        case = self.audit_packet_fixture.write_case(root, action_ids)
        self.audit_packet_fixture.run_case(case)
        case.update(
            {
                "audit_packet_manifest": case["audit_packet_output"] / "manifest.json",
                "template_source_pins": self.write_source_pins(
                    root / "revision-authorization-template-source-pins.json"
                ),
                "template_output": root / "revision-authorization.template.json",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        audit_packet_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            case["audit_packet_manifest"],
            audit_packet_hash or sha256_file(case["audit_packet_manifest"]),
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
            "production external action queue revision authorization template construction"
        )
        return result

    def verify(self, case: dict, template: dict) -> None:
        builder.verify_template(
            case["template_output"],
            template,
            case["queue"],
            sha256_file(case["queue"]),
            json.loads(case["queue"].read_text(encoding="utf-8")),
            case["repo_root"],
            published=True,
        )

    def test_valid_template_sorts_audits_and_filled_skeleton_builds_revision(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            result = self.run_case(case)
            persisted = json.loads(case["template_output"].read_text(encoding="utf-8"))
            self.assertEqual(result, persisted)
            self.assertEqual(
                result["completed_action_ids"],
                ["approve_commissioned_rights_terms", "send_prompt_authoring_rfi"],
            )
            self.assertTrue(result["completion_audits_passed"])
            self.assertTrue(result["ready_for_owner_authorization"])
            self.assertFalse(result["owner_authorization_supplied"])
            self.assertFalse(result["queue_revision_authorized"])
            self.assertFalse(result["ready_for_queue_revision_builder"])
            self.assertEqual(result["final_accepted_hours"], 0.0)
            skeleton = result["construction_authorization_skeleton"]
            self.assertIsNone(skeleton["revision_id"])
            self.assertIsNone(skeleton["revision_created_at"])
            self.assertIsNone(skeleton["owner_authorization"]["authorized_at"])
            self.assertFalse(
                skeleton["owner_authorization"]["queue_replacement_authorized"]
            )
            self.verify(case, result)

            timestamp = datetime.now(timezone.utc).isoformat()
            authorization = json.loads(json.dumps(skeleton))
            authorization["revision_id"] = "external-action-queue-revision-template-test"
            authorization["revision_created_at"] = timestamp
            authorization["owner_authorization"].update(
                {
                    "authorized_at": timestamp,
                    "authorization_reference": "revision-template-owner-approval",
                    "queue_replacement_authorized": True,
                    "sensitive_payload_reviewed_absent": True,
                }
            )
            authorization_path = self.write_json(root / "authorization.json", authorization)
            revision_pins = self.write_revision_source_pins(
                root / "revision-builder-source-pins.json"
            )
            revision_output = root / "revision.json"
            with mock.patch.object(
                builder.revision_builder,
                "require_heavy_worker",
                return_value=64 * 1024**3,
            ):
                revision = builder.revision_builder.build(
                    authorization_path,
                    sha256_file(authorization_path),
                    case["queue"],
                    sha256_file(case["queue"]),
                    case["repo_root"],
                    revision_pins,
                    sha256_file(revision_pins),
                    revision_output,
                )
            self.assertEqual(
                [row["action_id"] for row in revision["completed_actions"]],
                result["completed_action_ids"],
            )

    def test_all_six_eligible_actions_are_sorted_without_authorization_claims(self):
        action_ids = tuple(
            row["action_id"]
            for row in self.audit_packet_fixture.packet_fixture.completion_fixture.actions()
            if not row["dependencies"]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), action_ids)
            result = self.run_case(case)
        self.assertEqual(result["completed_action_ids"], sorted(action_ids))
        self.assertEqual(result["completed_action_count"], 6)
        self.assertFalse(result["queue_revision_authorized"])

    def test_owner_fill_contract_is_exact_and_non_claiming(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
        self.assertEqual(result["owner_fields_required"], builder.OWNER_FIELDS_REQUIRED)
        skeleton = result["construction_authorization_skeleton"]
        self.assertEqual(set(skeleton), builder.revision_builder.AUTHORIZATION_KEYS)
        self.assertEqual(
            set(skeleton["owner_authorization"]),
            builder.revision_builder.revision_auditor.OWNER_AUTHORIZATION_KEYS,
        )
        self.assertFalse(skeleton["automatic_replacement_authorized"])
        self.assertEqual(skeleton["counted_hours"], 0.0)

    def test_stale_audit_packet_queue_sources_and_evidence_fail_closed(self):
        for mutation, expected in (
            ("audit_packet_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("audit_report", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation in {
                        "audit_packet_hash",
                        "queue_hash",
                        "source_pins_hash",
                    }:
                        kwargs[mutation] = "0" * 64
                    elif mutation == "audit_report":
                        packet = json.loads(
                            case["audit_packet_manifest"].read_text(encoding="utf-8")
                        )
                        Path(packet["audits"][0]["completion_audit"]["path"]).write_text(
                            "{}\n", encoding="utf-8"
                        )
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["template_output"].exists())

    def test_verifier_detects_template_and_derived_inventory_tampering(self):
        for mutation, expected in (
            ("content", "content mismatch"),
            ("action_order", "content mismatch"),
            ("owner_true", "content mismatch"),
            ("boolean_hours", "safety state mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    template = self.run_case(case)
                    if mutation == "content":
                        case["template_output"].write_text("{}\n", encoding="utf-8")
                    elif mutation == "action_order":
                        template["completed_action_ids"].reverse()
                    elif mutation == "owner_true":
                        template["construction_authorization_skeleton"][
                            "owner_authorization"
                        ]["queue_replacement_authorized"] = True
                    else:
                        template["final_accepted_hours"] = False
                    with self.assertRaisesRegex(ValueError, expected):
                        self.verify(case, template)

    def test_output_protection_collision_lock_and_interruption_are_transactional(self):
        for mutation, expected in (
            ("protected", "overlaps a protected input"),
            ("protected_root", "overlaps a protected root"),
            ("output", "already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if mutation == "protected":
                        case["template_output"] = case["audit_packet_manifest"]
                    elif mutation == "protected_root":
                        case["template_output"] = case["audit_packet_output"] / "template.json"
                    elif mutation == "output":
                        case["template_output"].write_text("existing\n", encoding="utf-8")
                    elif mutation == "lock":
                        (
                            root
                            / ".revision-authorization.template.json.revision-authorization-template.lock"
                        ).mkdir()
                    patcher = (
                        mock.patch.object(
                            builder.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(builder.os, "rename", wraps=builder.os.rename)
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
                    if mutation not in {"output", "protected", "protected_root"}:
                        self.assertFalse(case["template_output"].exists())
                    self.assertEqual(
                        list(root.glob(".revision-authorization.template.json.staging-*")),
                        [],
                    )

    def test_audit_packet_change_during_publication_fails_closed(self):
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
                    case["audit_packet_manifest"].write_text("changed\n", encoding="utf-8")

            with (
                mock.patch.object(
                    builder, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(builder.os, "rename", side_effect=rename_then_change),
            ):
                with self.assertRaisesRegex(
                    ValueError, "(?:audit_packet_manifest changed|sha256 mismatch)"
                ):
                    self.call(case)
            self.assertFalse(case["template_output"].exists())
            self.assertEqual(
                list(root.glob(".revision-authorization.template.json.candidate-*")), []
            )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "external_action_queue_revision_authorization_template_builder_source_pins_v1.json"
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
