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
    test_build_external_action_completion_evidence_packet,
)


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
packet_tests = test_build_external_action_completion_evidence_packet


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_script("audit_external_action_completion_evidence_packet")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionCompletionEvidencePacketAuditorTest(unittest.TestCase):
    def setUp(self):
        self.packet_fixture = (
            packet_tests.ExternalActionCompletionEvidencePacketBuilderTest()
        )
        self.packet_fixture.setUp()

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
                "version": auditor.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in auditor.SOURCE_PATHS.items()
                },
            },
        )

    def write_revision_source_pins(self, path: Path) -> Path:
        return self.write_json(
            path,
            {
                "version": auditor.revision_auditor.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in auditor.revision_auditor.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(
        self,
        root: Path,
        action_ids: tuple[str, ...] = (
            "authorize_omac_hf_for_rasa",
            "send_vendor_no_audio_rfi",
        ),
    ) -> dict:
        case = self.packet_fixture.write_case(root, action_ids)
        self.packet_fixture.run_case(case)
        case.update(
            {
                "completion_packet_manifest": case["packet_output"] / "manifest.json",
                "completion_auditor_source_pins": case["source_pins"],
                "audit_packet_source_pins": self.write_source_pins(
                    root / "audit-packet-source-pins.json"
                ),
                "audit_packet_output": root / "completion-evidence-audit-packet",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        completion_packet_hash: str | None = None,
        queue_hash: str | None = None,
        completion_source_pins_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return auditor.audit(
            case["completion_packet_manifest"],
            completion_packet_hash or sha256_file(case["completion_packet_manifest"]),
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["completion_auditor_source_pins"],
            completion_source_pins_hash
            or sha256_file(case["completion_auditor_source_pins"]),
            case["audit_packet_source_pins"],
            source_pins_hash or sha256_file(case["audit_packet_source_pins"]),
            case["audit_packet_output"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action completion evidence packet audit"
        )
        return result

    def verify(self, case: dict, manifest: dict) -> None:
        queue = json.loads(case["queue"].read_text(encoding="utf-8"))
        auditor.verify_packet(
            case["audit_packet_output"],
            manifest,
            case["queue"],
            sha256_file(case["queue"]),
            queue,
            case["repo_root"],
            published=True,
        )

    def test_valid_packet_publishes_standard_revision_compatible_audits(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            result = self.run_case(case)
            persisted = json.loads(
                (case["audit_packet_output"] / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(result, persisted)
            self.assertEqual(result["action_count"], 2)
            self.assertTrue(result["all_completion_audits_passed"])
            self.assertTrue(result["ready_for_owner_queue_revision"])
            self.assertFalse(result["queue_revision_authorized"])
            self.assertFalse(result["external_actions_automatically_closed"])
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.verify(case, result)

            queue = json.loads(case["queue"].read_text(encoding="utf-8"))
            completed = [
                {
                    "action_id": row["action_id"],
                    "completion_audit": row["completion_audit"],
                }
                for row in sorted(result["audits"], key=lambda row: row["action_id"])
            ]
            completed_ids = {row["action_id"] for row in completed}
            created_at = datetime.now(timezone.utc).isoformat()
            revision = {
                "version": auditor.revision_auditor.REVISION_VERSION,
                "revision_id": "external-action-queue-revision-audit-packet-test",
                "created_at": created_at,
                "prior_queue": {
                    "path": str(case["queue"].resolve()),
                    "sha256": sha256_file(case["queue"]),
                },
                "completed_actions": completed,
                "open_actions": [
                    {
                        **action,
                        "dependencies": [
                            dependency
                            for dependency in action["dependencies"]
                            if dependency not in completed_ids
                        ],
                    }
                    for action in queue["actions"]
                    if action["action_id"] not in completed_ids
                ],
                "open_action_count": len(queue["actions"]) - len(completed_ids),
                "owner_authorization": {
                    "authorized_at": created_at,
                    "owner_role": "program_operations_owner",
                    "authorization_reference": "audit-packet-revision-test",
                    "queue_replacement_authorized": True,
                    "sensitive_payload_reviewed_absent": True,
                },
                "automatic_replacement_authorized": False,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            }
            revision_path = self.write_json(root / "revision.json", revision)
            revision_pins = self.write_revision_source_pins(
                root / "revision-source-pins.json"
            )
            with mock.patch.object(
                auditor.revision_auditor,
                "require_heavy_worker",
                return_value=64 * 1024**3,
            ):
                revision_report = auditor.revision_auditor.build(
                    revision_path,
                    sha256_file(revision_path),
                    case["queue"],
                    sha256_file(case["queue"]),
                    case["repo_root"],
                    revision_pins,
                    sha256_file(revision_pins),
                    root / "revision.audit.json",
                )
            self.assertTrue(revision_report["ready_for_manual_queue_replacement"])

    def test_all_six_dependency_free_actions_produce_published_replayable_audits(self):
        action_ids = tuple(
            row["action_id"]
            for row in self.packet_fixture.completion_fixture.actions()
            if not row["dependencies"]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), action_ids)
            result = self.run_case(case)
            self.verify(case, result)
        self.assertEqual(result["action_ids"], list(action_ids))
        self.assertEqual(result["action_count"], 6)

    def test_stale_packet_queue_and_source_pins_fail_closed(self):
        cases = (
            ("completion_packet_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("completion_source_pins_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("packet_record", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        )
        for mutation, expected in cases:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation in {
                        "completion_packet_hash",
                        "queue_hash",
                        "completion_source_pins_hash",
                        "source_pins_hash",
                    }:
                        kwargs[mutation] = "0" * 64
                    elif mutation == "packet_record":
                        manifest = json.loads(
                            case["completion_packet_manifest"].read_text(
                                encoding="utf-8"
                            )
                        )
                        Path(manifest["records"][0]["completion_record"]["path"]).write_text(
                            "{}\n", encoding="utf-8"
                        )
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["audit_packet_output"].exists())

    def test_verifier_detects_missing_tampered_rehashed_extra_and_path_changes(self):
        for mutation, expected in (
            ("missing", "not a regular non-symlink file"),
            ("tampered", "sha256 mismatch"),
            ("manifest_hash", "sha256 mismatch"),
            ("extra", "file inventory mismatch"),
            ("output_path", "report mismatch"),
            ("boolean_hours", "safety state mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    manifest = self.run_case(case)
                    audit_path = Path(manifest["audits"][0]["completion_audit"]["path"])
                    if mutation == "missing":
                        audit_path.unlink()
                    elif mutation == "tampered":
                        audit_path.write_text("{}\n", encoding="utf-8")
                    elif mutation == "manifest_hash":
                        manifest["audits"][0]["completion_audit"]["sha256"] = "0" * 64
                    elif mutation == "extra":
                        (case["audit_packet_output"] / "extra.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    elif mutation == "output_path":
                        report = json.loads(audit_path.read_text(encoding="utf-8"))
                        report["output"] = str(audit_path.with_name("other.audit.json"))
                        self.write_json(audit_path, report)
                        manifest["audits"][0]["completion_audit"]["sha256"] = sha256_file(
                            audit_path
                        )
                    else:
                        manifest["final_accepted_hours"] = False
                    with self.assertRaisesRegex(ValueError, expected):
                        self.verify(case, manifest)

    def test_output_collision_lock_and_interruption_are_transactional(self):
        for mutation, expected in (
            ("protected", "overlaps a protected input"),
            ("protected_root", "overlaps a protected root"),
            ("output", "output already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if mutation == "protected":
                        case["audit_packet_output"] = case["completion_packet_manifest"]
                    elif mutation == "protected_root":
                        case["audit_packet_output"] = case["packet_output"] / "audit"
                    elif mutation == "output":
                        case["audit_packet_output"].mkdir()
                    elif mutation == "lock":
                        (
                            root
                            / ".completion-evidence-audit-packet.completion-audit-packet.lock"
                        ).mkdir()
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
                            auditor, "require_heavy_worker", return_value=64 * 1024**3
                        ),
                        patcher,
                    ):
                        exception_type = RuntimeError if mutation == "interrupt" else ValueError
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation not in {"output", "protected", "protected_root"}:
                        self.assertFalse(case["audit_packet_output"].exists())
                    self.assertEqual(
                        list(root.glob(".completion-evidence-audit-packet.staging-*")),
                        [],
                    )

    def test_completion_packet_change_during_publication_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            input_manifest = json.loads(
                case["completion_packet_manifest"].read_text(encoding="utf-8")
            )
            completion_path = Path(
                input_manifest["records"][0]["completion_record"]["path"]
            )
            original_rename = auditor.os.rename
            rename_count = 0

            def rename_then_change(source, destination):
                nonlocal rename_count
                original_rename(source, destination)
                rename_count += 1
                if rename_count == 1:
                    completion_path.write_text("changed\n", encoding="utf-8")

            with (
                mock.patch.object(
                    auditor, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(auditor.os, "rename", side_effect=rename_then_change),
            ):
                with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                    self.call(case)
            self.assertFalse(case["audit_packet_output"].exists())
            self.assertEqual(
                list(root.glob(".completion-evidence-audit-packet.candidate-*")), []
            )

    def test_post_publication_revision_replay_failure_rolls_back_packet(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            with (
                mock.patch.object(
                    auditor, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    auditor.revision_auditor,
                    "read_completion_audit",
                    side_effect=ValueError("synthetic final path replay failure"),
                ),
            ):
                with self.assertRaisesRegex(ValueError, "synthetic final path replay failure"):
                    self.call(case)
            self.assertFalse(case["audit_packet_output"].exists())

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "external_action_completion_evidence_packet_auditor_source_pins_v1.json"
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
