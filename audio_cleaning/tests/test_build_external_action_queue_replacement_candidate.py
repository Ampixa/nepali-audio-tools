from __future__ import annotations

import hashlib
import importlib.util
import json
import os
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


builder = load_script("build_external_action_queue_replacement_candidate")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionQueueReplacementCandidateBuilderTest(unittest.TestCase):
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
        self.revision_fixture.run_case(case)
        case.update(
            {
                "candidate_source_pins": self.write_source_pins(
                    root / "replacement-candidate-source-pins.json"
                ),
                "candidate_output": root / "replacement-candidate-packet",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        audit_hash: str | None = None,
        revision_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return builder.build(
            case["revision_output"],
            audit_hash or sha256_file(case["revision_output"]),
            case["revision"],
            revision_hash or sha256_file(case["revision"]),
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["candidate_source_pins"],
            source_pins_hash or sha256_file(case["candidate_source_pins"]),
            case["candidate_output"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action queue replacement candidate construction"
        )
        return result

    def verify(self, case: dict, manifest: dict) -> None:
        queue = json.loads(case["queue"].read_text(encoding="utf-8"))
        builder.verify_packet(
            case["candidate_output"],
            manifest,
            case["revision_output"],
            sha256_file(case["revision_output"]),
            case["revision"],
            sha256_file(case["revision"]),
            case["queue"],
            sha256_file(case["queue"]),
            queue,
            case["repo_root"],
            published=True,
        )

    def test_valid_audit_builds_exact_non_applying_replacement_packet(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            prior_bytes = case["queue"].read_bytes()
            manifest = self.run_case(case)
            persisted = json.loads(
                (case["candidate_output"] / "manifest.json").read_text(encoding="utf-8")
            )
            replacement_path = case["candidate_output"] / "replacement_queue.json"
            replacement = json.loads(replacement_path.read_text(encoding="utf-8"))
            report = builder.queue_auditor.audit(replacement_path, case["repo_root"])

            self.assertEqual(manifest, persisted)
            self.assertEqual(
                set(path.name for path in case["candidate_output"].iterdir()),
                {
                    "manifest.json",
                    "replacement_queue.json",
                },
            )
            self.assertEqual(replacement["open_action_count"], 7)
            self.assertEqual(manifest["completed_action_count"], 1)
            self.assertTrue(manifest["revision_audit_replayed"])
            self.assertTrue(manifest["replacement_queue_independently_audited"])
            self.assertTrue(manifest["ready_for_manual_exact_queue_replacement"])
            self.assertFalse(manifest["queue_automatically_replaced"])
            self.assertFalse(manifest["actions_automatically_closed"])
            self.assertEqual(manifest["final_accepted_hours"], 0.0)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["issue_count"], 0)
            self.assertEqual(case["queue"].read_bytes(), prior_bytes)
            self.verify(case, manifest)

    def test_multiple_completions_preserve_exact_dependency_safe_partition(self):
        action_ids = (
            "authorize_omac_hf_for_rasa",
            "send_prompt_authoring_rfi",
            "approve_commissioned_rights_terms",
            "approve_commissioned_budget_envelope",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), action_ids)
            manifest = self.run_case(case)
            replacement = json.loads(
                (case["candidate_output"] / "replacement_queue.json").read_text(
                    encoding="utf-8"
                )
            )
        contract = next(
            row
            for row in replacement["actions"]
            if row["action_id"] == "contract_two_hour_prompt_pilot"
        )
        self.assertEqual(manifest["completed_action_ids"], sorted(action_ids))
        self.assertEqual(replacement["open_action_count"], 4)
        self.assertEqual(contract["dependencies"], [])

    def test_all_six_eligible_completions_leave_only_two_contract_actions(self):
        action_ids = (
            "authorize_omac_hf_for_rasa",
            "send_vendor_no_audio_rfi",
            "send_prompt_authoring_rfi",
            "approve_commissioned_rights_terms",
            "approve_commissioned_budget_envelope",
            "staff_twenty_hour_listening_pilot",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), action_ids)
            manifest = self.run_case(case)
            replacement = json.loads(
                (case["candidate_output"] / "replacement_queue.json").read_text(
                    encoding="utf-8"
                )
            )
            report = builder.queue_auditor.audit(
                case["candidate_output"] / "replacement_queue.json",
                case["repo_root"],
            )
        by_id = {row["action_id"]: row for row in replacement["actions"]}
        self.assertEqual(manifest["completed_action_ids"], sorted(action_ids))
        self.assertEqual(
            set(by_id),
            {
                "contract_two_hour_prompt_pilot",
                "contract_twenty_hour_recording_pilot",
            },
        )
        self.assertEqual(by_id["contract_two_hour_prompt_pilot"]["dependencies"], [])
        self.assertEqual(
            by_id["contract_twenty_hour_recording_pilot"]["dependencies"],
            ["contract_two_hour_prompt_pilot"],
        )
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["issue_count"], 0)

    def test_forged_re_signed_revision_audit_fails_replay(self):
        for mutation, expected in (
            ("status", "identity mismatch"),
            ("ready", "safety state mismatch"),
            ("automatic", "safety state mismatch"),
            ("completed_ids", "does not match replayed revision"),
            ("revision_path", "revision identity mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    report = json.loads(
                        case["revision_output"].read_text(encoding="utf-8")
                    )
                    if mutation == "status":
                        report["status"] = "failed"
                    elif mutation == "ready":
                        report["ready_for_manual_queue_replacement"] = False
                    elif mutation == "automatic":
                        report["queue_automatically_replaced"] = True
                    elif mutation == "completed_ids":
                        report["completed_action_ids"] = []
                    else:
                        report["inputs"]["revision"]["path"] = str(
                            case["queue"].resolve()
                        )
                        report["inputs"]["revision"]["sha256"] = sha256_file(
                            case["queue"]
                        )
                    self.write_json(case["revision_output"], report)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["candidate_output"].exists())

    def test_stale_inputs_sources_and_underlying_evidence_fail_closed(self):
        for mutation, expected in (
            ("audit_hash", "sha256 mismatch"),
            ("revision_hash", "revision identity mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("completion", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
            ("audit_source_pins", "sha256 mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation in {
                        "audit_hash",
                        "revision_hash",
                        "queue_hash",
                        "source_pins_hash",
                    }:
                        kwargs[mutation] = "0" * 64
                    elif mutation == "completion":
                        case["completions"][0]["completion"].write_text(
                            "{}\n", encoding="utf-8"
                        )
                    elif mutation == "queue_evidence":
                        case["support"].write_text("changed\n", encoding="utf-8")
                    else:
                        case["revision_source_pins"].write_text(
                            "{}\n", encoding="utf-8"
                        )
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["candidate_output"].exists())

    def test_standalone_verifier_rejects_packet_tampering(self):
        for mutation, expected in (
            ("manifest", "manifest content mismatch"),
            ("queue", "sha256 mismatch"),
            ("extra", "file inventory mismatch"),
            ("symlink", "contains a symlink"),
            ("safety", "safety state mismatch"),
            ("queue_path", "queue evidence mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    manifest = self.run_case(case)
                    manifest_path = case["candidate_output"] / "manifest.json"
                    if mutation == "manifest":
                        manifest_path.write_text("{}\n", encoding="utf-8")
                    elif mutation == "queue":
                        (
                            case["candidate_output"] / "replacement_queue.json"
                        ).write_text("{}\n", encoding="utf-8")
                    elif mutation == "extra":
                        (case["candidate_output"] / "extra.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    elif mutation == "symlink":
                        os.symlink(
                            manifest_path,
                            case["candidate_output"] / "manifest-link.json",
                        )
                    elif mutation == "safety":
                        manifest["queue_automatically_replaced"] = True
                        self.write_json(manifest_path, manifest)
                    else:
                        manifest["replacement_queue"]["path"] = str(
                            case["candidate_output"] / "wrong.json"
                        )
                        self.write_json(manifest_path, manifest)
                    with self.assertRaisesRegex(ValueError, expected):
                        self.verify(case, manifest)

    def test_output_collision_lock_and_interruption_are_transactional(self):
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
                        case["candidate_output"] = case["revision_output"]
                    elif mutation == "output":
                        case["candidate_output"].mkdir()
                    elif mutation == "lock":
                        (
                            root
                            / ".replacement-candidate-packet.replacement-candidate.lock"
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
                        exception_type = (
                            RuntimeError if mutation == "interrupt" else ValueError
                        )
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation not in {"output", "protected"}:
                        self.assertFalse(case["candidate_output"].exists())
                    self.assertEqual(
                        list(root.glob(".replacement-candidate-packet.staging-*")), []
                    )
                    self.assertEqual(
                        list(root.glob(".replacement-candidate-packet.candidate-*")), []
                    )

    def test_input_race_and_post_publication_failure_roll_back(self):
        for mutation, expected in (
            ("audit_race", "sha256 mismatch"),
            ("post_publish", "synthetic post-publish failure"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "audit_race":
                        original_rename = builder.os.rename
                        rename_count = 0

                        def rename_then_change(source, destination):
                            nonlocal rename_count
                            original_rename(source, destination)
                            rename_count += 1
                            if rename_count == 1:
                                case["revision_output"].write_text(
                                    "changed\n", encoding="utf-8"
                                )

                        rename_patch = mock.patch.object(
                            builder.os, "rename", side_effect=rename_then_change
                        )
                        verify_patch = mock.patch.object(
                            builder, "verify_packet", wraps=builder.verify_packet
                        )
                    else:
                        rename_patch = mock.patch.object(
                            builder.os, "rename", wraps=builder.os.rename
                        )
                        original_verify = builder.verify_packet
                        verify_count = 0

                        def fail_final_verify(*args, **kwargs):
                            nonlocal verify_count
                            verify_count += 1
                            if verify_count == 3:
                                raise ValueError("synthetic post-publish failure")
                            return original_verify(*args, **kwargs)

                        verify_patch = mock.patch.object(
                            builder, "verify_packet", side_effect=fail_final_verify
                        )
                    with (
                        mock.patch.object(
                            builder, "require_heavy_worker", return_value=64 * 1024**3
                        ),
                        rename_patch,
                        verify_patch,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["candidate_output"].exists())

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "external_action_queue_replacement_candidate_builder_source_pins_v1.json"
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
