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


builder = load_script("build_external_action_completion_evidence_packet")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionCompletionEvidencePacketBuilderTest(unittest.TestCase):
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

    def construction_input(self, case: dict, action_id: str) -> dict:
        action = next(
            row for row in self.completion_fixture.actions() if row["action_id"] == action_id
        )
        artifact_hash = hashlib.sha256(f"artifact:{action_id}".encode()).hexdigest()
        return {
            "version": builder.completion_builder.INPUT_VERSION,
            "completion_id": f"external-action-completion-{action_id}",
            "created_at": "2026-07-21T00:00:00+00:00",
            "queue": {
                "path": str(case["queue"].resolve()),
                "sha256": sha256_file(case["queue"]),
            },
            "action_id": action_id,
            "completion_evidence": self.completion_fixture.completion_values(
                action, artifact_hash
            ),
            "custody_artifacts": [
                {
                    "artifact_id": f"artifact-{action_id}",
                    "custody_reference": f"custody-{action_id}",
                    "sha256": artifact_hash,
                    "captured_at": "2026-07-20T00:00:00+00:00",
                    "access_control_class": (
                        builder.completion_builder.completion_auditor.ACCESS_CONTROL_CLASSES[
                            action["action_class"]
                        ]
                    ),
                    "payload_in_repository": False,
                }
            ],
            "independent_review": {
                "reviewed_at": "2026-07-21T01:00:00+00:00",
                "reviewer_role": "independent_assurance_owner",
                "review_reference": f"review-{action_id}",
                "evidence_fields_verified": True,
                "artifact_hashes_verified": True,
                "sensitive_material_excluded_from_record": True,
            },
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def write_case(
        self,
        root: Path,
        action_ids: tuple[str, ...] = (
            "authorize_omac_hf_for_rasa",
            "send_vendor_no_audio_rfi",
        ),
    ) -> dict:
        case = self.completion_fixture.write_case(root)
        input_records = []
        input_paths = {}
        for action_id in action_ids:
            input_path = self.write_json(
                root / "inputs" / f"{action_id}.input.json",
                self.construction_input(case, action_id),
            )
            input_paths[action_id] = input_path
            input_records.append(
                {
                    "action_id": action_id,
                    "path": str(input_path.resolve()),
                    "sha256": sha256_file(input_path),
                }
            )
        input_manifest = {
            "version": builder.INPUT_VERSION,
            "packet_id": "external-action-completion-evidence-packet-test-001",
            "queue": {
                "path": str(case["queue"].resolve()),
                "sha256": sha256_file(case["queue"]),
            },
            "construction_inputs": input_records,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        case.update(
            {
                "input_paths": input_paths,
                "input_manifest": self.write_json(
                    root / "completion-packet.input.json", input_manifest
                ),
                "packet_source_pins": self.write_source_pins(
                    root / "completion-packet-source-pins.json"
                ),
                "packet_output": root / "completion-evidence-packet",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        input_manifest_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            case["input_manifest"],
            input_manifest_hash or sha256_file(case["input_manifest"]),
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
            "production external action completion evidence packet construction"
        )
        return result

    def mutate_manifest(self, case: dict, mutation) -> None:
        value = json.loads(case["input_manifest"].read_text(encoding="utf-8"))
        mutation(value)
        self.write_json(case["input_manifest"], value)

    def test_valid_packet_is_hash_inventoried_ordered_and_independently_auditable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            queue_hash = sha256_file(case["queue"])
            result = self.run_case(case)
            persisted = json.loads(
                (case["packet_output"] / "manifest.json").read_text(encoding="utf-8")
            )

            self.assertEqual(result, persisted)
            self.assertEqual(result["completion_record_count"], 2)
            self.assertEqual(
                result["action_ids"],
                ["authorize_omac_hf_for_rasa", "send_vendor_no_audio_rfi"],
            )
            self.assertTrue(result["completion_records_independently_validated"])
            self.assertTrue(result["ready_for_independent_audit"])
            self.assertFalse(result["ready_for_owner_queue_revision"])
            self.assertFalse(result["external_actions_automatically_closed"])
            self.assertEqual(result["final_accepted_hours"], 0.0)
            builder.verify_packet(
                case["packet_output"], result, case["queue"], queue_hash,
                json.loads(case["queue"].read_text(encoding="utf-8")),
            )
            for index, row in enumerate(result["records"]):
                audit_case = {
                    **case,
                    "completion": Path(row["completion_record"]["path"]),
                    "output": Path(temp_dir) / f"completion-{index}.audit.json",
                }
                audit = self.completion_fixture.run_case(audit_case)
                self.assertTrue(audit["ready_for_owner_queue_revision"])
            self.assertEqual(sha256_file(case["queue"]), queue_hash)

    def test_all_six_dependency_free_shapes_build_in_queue_order(self):
        action_ids = tuple(
            row["action_id"]
            for row in self.completion_fixture.actions()
            if not row["dependencies"]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), action_ids)
            result = self.run_case(case)
        self.assertEqual(result["action_ids"], list(action_ids))
        self.assertEqual(result["completion_record_count"], 6)

    def test_manifest_identity_order_uniqueness_and_zero_hours_fail_closed(self):
        mutations = (
            (
                "version",
                lambda value: value.__setitem__("version", "wrong"),
                "version mismatch",
            ),
            (
                "packet_id",
                lambda value: value.__setitem__("packet_id", "INVALID ID"),
                "packet ID mismatch",
            ),
            (
                "empty",
                lambda value: value.__setitem__("construction_inputs", []),
                "at least one",
            ),
            (
                "duplicate_action",
                lambda value: value["construction_inputs"].append(
                    dict(value["construction_inputs"][0])
                ),
                "action IDs must be unique",
            ),
            (
                "duplicate_path",
                lambda value: value["construction_inputs"][1].update(
                    {
                        "path": value["construction_inputs"][0]["path"],
                        "sha256": value["construction_inputs"][0]["sha256"],
                    }
                ),
                "paths must be unique",
            ),
            (
                "wrong_order",
                lambda value: value["construction_inputs"].reverse(),
                "preserve queue order",
            ),
            (
                "action_mismatch",
                lambda value: value["construction_inputs"][0].__setitem__(
                    "action_id", "send_prompt_authoring_rfi"
                ),
                "action identity mismatch",
            ),
            (
                "counted_hours",
                lambda value: value.__setitem__("counted_hours", 1.0),
                "must be exactly zero",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.mutate_manifest(case, mutation)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["packet_output"].exists())

    def test_dependencies_invalid_fields_and_stale_hashes_fail_closed(self):
        cases = (
            ("dependency", "dependent action requires a later prerequisite-bound"),
            ("field", "fields do not exactly match"),
            ("input_hash", "sha256 mismatch"),
            ("input_manifest_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        )
        for mutation, expected in cases:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    action_ids = (
                        ("contract_two_hour_prompt_pilot",)
                        if mutation == "dependency"
                        else ("authorize_omac_hf_for_rasa",)
                    )
                    case = self.write_case(root, action_ids)
                    kwargs = {}
                    if mutation == "field":
                        input_path = next(iter(case["input_paths"].values()))
                        value = json.loads(input_path.read_text(encoding="utf-8"))
                        value["completion_evidence"].pop("authorized_host_id")
                        self.write_json(input_path, value)
                        manifest = json.loads(
                            case["input_manifest"].read_text(encoding="utf-8")
                        )
                        manifest["construction_inputs"][0]["sha256"] = sha256_file(
                            input_path
                        )
                        self.write_json(case["input_manifest"], manifest)
                    elif mutation == "input_hash":
                        self.mutate_manifest(
                            case,
                            lambda value: value["construction_inputs"][0].__setitem__(
                                "sha256", "0" * 64
                            ),
                        )
                    elif mutation in {
                        "input_manifest_hash", "queue_hash", "source_pins_hash"
                    }:
                        kwargs[mutation] = "0" * 64
                    elif mutation == "queue_evidence":
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["packet_output"].exists())

    def test_packet_verifier_detects_missing_tampered_rehashed_and_extra_records(self):
        for mutation, expected in (
            ("missing", "not a regular non-symlink file"),
            ("tampered", "sha256 mismatch"),
            ("manifest_hash", "sha256 mismatch"),
            ("extra", "file inventory mismatch"),
            ("boolean_hours", "safety state mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    manifest = self.run_case(case)
                    record_path = Path(manifest["records"][0]["completion_record"]["path"])
                    if mutation == "missing":
                        record_path.unlink()
                    elif mutation == "tampered":
                        record_path.write_text("{}\n", encoding="utf-8")
                    elif mutation == "manifest_hash":
                        manifest["records"][0]["completion_record"]["sha256"] = "0" * 64
                    elif mutation == "extra":
                        (case["packet_output"] / "extra.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    else:
                        manifest["final_accepted_hours"] = False
                    with self.assertRaisesRegex(ValueError, expected):
                        builder.verify_packet(
                            case["packet_output"],
                            manifest,
                            case["queue"],
                            sha256_file(case["queue"]),
                            json.loads(case["queue"].read_text(encoding="utf-8")),
                        )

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
                        case["packet_output"] = case["input_manifest"]
                    elif mutation == "output":
                        case["packet_output"].mkdir()
                    elif mutation == "lock":
                        (
                            root
                            / ".completion-evidence-packet.completion-evidence-packet.lock"
                        ).mkdir()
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
                        list(root.glob(".completion-evidence-packet.staging-*")), []
                    )

    def test_bound_input_change_during_publication_fails_closed(self):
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
                    next(iter(case["input_paths"].values())).write_text(
                        "changed\n", encoding="utf-8"
                    )

            with (
                mock.patch.object(
                    builder, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(builder.os, "rename", side_effect=rename_then_change),
            ):
                with self.assertRaisesRegex(
                    ValueError, "(?:construction_input_.*changed|sha256 mismatch)"
                ):
                    self.call(case)

            self.assertFalse(case["packet_output"].exists())
            self.assertEqual(
                list(root.glob(".completion-evidence-packet.candidate-*")), []
            )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "external_action_completion_evidence_packet_builder_source_pins_v1.json"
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
