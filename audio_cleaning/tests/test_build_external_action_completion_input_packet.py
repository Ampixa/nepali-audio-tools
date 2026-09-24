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


builder = load_script("build_external_action_completion_input_packet")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionCompletionInputPacketBuilderTest(unittest.TestCase):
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
                "packet_source_pins": self.write_source_pins(
                    root / "completion-packet-source-pins.json"
                ),
                "packet_output": root / "completion-input-packet",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        packet_id: str = "external-action-completion-input-packet-test-001",
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            packet_id,
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["packet_source_pins"],
            source_pins_hash or sha256_file(case["packet_source_pins"]),
            case["packet_output"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action completion input packet construction"
        )
        return result

    def test_valid_packet_has_hash_bound_eight_template_inventory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            queue_hash = sha256_file(case["queue"])
            result = self.run_case(case)
            persisted = json.loads(
                (case["packet_output"] / "manifest.json").read_text(encoding="utf-8")
            )

            self.assertEqual(result, persisted)
            self.assertEqual(result["template_count"], 8)
            self.assertEqual(result["eligible_action_count"], 6)
            self.assertEqual(result["blocked_action_count"], 2)
            self.assertEqual(
                result["blocked_action_ids"],
                [
                    "contract_two_hour_prompt_pilot",
                    "contract_twenty_hour_recording_pilot",
                ],
            )
            self.assertFalse(result["completion_claimed"])
            self.assertFalse(result["external_action_performed"])
            self.assertFalse(result["automatic_action_closure_authorized"])
            self.assertEqual(result["counted_hours"], 0.0)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            builder.verify_packet(case["packet_output"], result)
            self.assertEqual(sha256_file(case["queue"]), queue_hash)

    def test_every_template_preserves_queue_order_fields_and_non_claiming_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            actions = self.completion_fixture.actions()

            self.assertEqual(
                [record["action_id"] for record in result["templates"]],
                [action["action_id"] for action in actions],
            )
            for action, record in zip(actions, result["templates"], strict=True):
                with self.subTest(action_id=action["action_id"]):
                    template_path = (
                        case["packet_output"]
                        / "templates"
                        / f"{action['action_id']}.template.json"
                    )
                    template = json.loads(template_path.read_text(encoding="utf-8"))
                    self.assertEqual(record["sha256"], sha256_file(template_path))
                    self.assertEqual(
                        [
                            row["field_name"]
                            for row in template["completion_evidence_requirements"]
                        ],
                        action["completion_evidence_fields"],
                    )
                    self.assertEqual(template["dependency_ids"], action["dependencies"])
                    self.assertFalse(template["completion_claimed"])
                    self.assertFalse(template["external_action_performed"])
                    self.assertFalse(template["ready_for_completion_builder"])

    def test_manifest_inventory_detects_template_tampering(self):
        for mutation, expected in (
            ("content", "template hash mismatch"),
            ("missing", "template file is missing"),
            ("manifest_hash", "template hash mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    manifest = self.run_case(case)
                    action_id = manifest["templates"][0]["action_id"]
                    template_path = (
                        case["packet_output"]
                        / "templates"
                        / f"{action_id}.template.json"
                    )
                    if mutation == "content":
                        template_path.write_text("{}\n", encoding="utf-8")
                    elif mutation == "missing":
                        template_path.unlink()
                    else:
                        manifest["templates"][0]["sha256"] = "0" * 64
                    with self.assertRaisesRegex(ValueError, expected):
                        builder.verify_packet(case["packet_output"], manifest)

    def test_invalid_id_stale_hashes_and_queue_evidence_fail_closed(self):
        for mutation, expected in (
            ("packet_id", "packet ID mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation == "packet_id":
                        kwargs["packet_id"] = "INVALID ID"
                    elif mutation in {"queue_hash", "source_pins_hash"}:
                        kwargs[mutation] = "0" * 64
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["packet_output"].exists())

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
                        case["packet_output"] = case["queue"]
                    elif mutation == "output":
                        case["packet_output"].mkdir()
                    elif mutation == "lock":
                        (root / ".completion-input-packet.completion-input-packet.lock").mkdir()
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
                        self.assertFalse(case["packet_output"].exists())
                    self.assertEqual(
                        list(root.glob(".completion-input-packet.staging-*")), []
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

            self.assertFalse(case["packet_output"].exists())
            self.assertEqual(
                list(root.glob(".completion-input-packet.candidate-*")), []
            )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "external_action_completion_input_packet_builder_source_pins_v1.json"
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
