from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import (
    test_build_external_action_queue_replacement_candidate,
)


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
candidate_tests = test_build_external_action_queue_replacement_candidate


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_script("audit_external_action_queue_replacement_candidate")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionQueueReplacementCandidateAuditorTest(unittest.TestCase):
    def setUp(self):
        self.candidate_fixture = (
            candidate_tests.ExternalActionQueueReplacementCandidateBuilderTest()
        )
        self.candidate_fixture.setUp()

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

    def write_case(
        self,
        root: Path,
        action_ids: tuple[str, ...] = ("authorize_omac_hf_for_rasa",),
    ) -> dict:
        case = self.candidate_fixture.write_case(root, action_ids)
        self.candidate_fixture.run_case(case)
        case.update(
            {
                "candidate_manifest": case["candidate_output"] / "manifest.json",
                "candidate_auditor_source_pins": self.write_source_pins(
                    root / "candidate-auditor-source-pins.json"
                ),
                "candidate_audit_output": root / "replacement-candidate.audit.json",
            }
        )
        return case

    def call(
        self,
        case: dict,
        *,
        candidate_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return auditor.audit(
            case["candidate_manifest"],
            candidate_hash or sha256_file(case["candidate_manifest"]),
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["candidate_auditor_source_pins"],
            source_pins_hash or sha256_file(case["candidate_auditor_source_pins"]),
            case["candidate_audit_output"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action queue replacement candidate audit"
        )
        return result

    def verify(self, case: dict, report: dict) -> None:
        queue = json.loads(case["queue"].read_text(encoding="utf-8"))
        auditor.verify_report(
            case["candidate_audit_output"],
            report,
            case["candidate_manifest"],
            sha256_file(case["candidate_manifest"]),
            case["queue"],
            sha256_file(case["queue"]),
            queue,
            case["repo_root"],
            published=True,
        )

    def test_valid_candidate_produces_non_applying_audit_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            prior_bytes = case["queue"].read_bytes()
            report = self.run_case(case)
            persisted = json.loads(
                case["candidate_audit_output"].read_text(encoding="utf-8")
            )

            self.assertEqual(report, persisted)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["completed_action_count"], 1)
            self.assertEqual(report["replacement_open_action_count"], 7)
            self.assertTrue(report["candidate_packet_replayed"])
            self.assertTrue(report["revision_audit_replayed"])
            self.assertTrue(report["replacement_queue_independently_audited"])
            self.assertTrue(report["ready_for_controlled_manual_queue_replacement"])
            self.assertFalse(report["queue_automatically_replaced"])
            self.assertFalse(report["actions_automatically_closed"])
            self.assertEqual(report["final_accepted_hours"], 0.0)
            self.assertEqual(case["queue"].read_bytes(), prior_bytes)
            self.verify(case, report)

    def test_all_six_eligible_completions_replay_to_two_open_contracts(self):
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
            report = self.run_case(case)
        self.assertEqual(report["completed_action_ids"], sorted(action_ids))
        self.assertEqual(report["replacement_open_action_count"], 2)
        self.assertEqual(
            report["replacement_open_action_ids"],
            [
                "contract_two_hour_prompt_pilot",
                "contract_twenty_hour_recording_pilot",
            ],
        )

    def test_stale_packet_queue_sources_and_underlying_chain_fail_closed(self):
        for mutation, expected in (
            ("candidate_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("replacement", "sha256 mismatch"),
            ("revision_audit", "sha256 mismatch"),
            ("completion", "sha256 mismatch"),
            ("candidate_source_pins", "sha256 mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation in {
                        "candidate_hash",
                        "queue_hash",
                        "source_pins_hash",
                    }:
                        kwargs[mutation] = "0" * 64
                    elif mutation == "replacement":
                        (
                            case["candidate_output"] / "replacement_queue.json"
                        ).write_text("{}\n", encoding="utf-8")
                    elif mutation == "revision_audit":
                        case["revision_output"].write_text("{}\n", encoding="utf-8")
                    elif mutation == "completion":
                        case["completions"][0]["completion"].write_text(
                            "{}\n", encoding="utf-8"
                        )
                    else:
                        case["candidate_source_pins"].write_text(
                            "{}\n", encoding="utf-8"
                        )
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["candidate_audit_output"].exists())

    def test_forged_re_signed_candidate_manifest_fails_replay(self):
        for mutation, expected in (
            ("automatic", "safety state mismatch"),
            ("completed_ids", "inventory mismatch"),
            ("output_root", "packet root identity mismatch"),
            ("replacement_path", "queue evidence mismatch"),
            ("source", "evidence identity mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    manifest = json.loads(
                        case["candidate_manifest"].read_text(encoding="utf-8")
                    )
                    if mutation == "automatic":
                        manifest["queue_automatically_replaced"] = True
                    elif mutation == "completed_ids":
                        manifest["completed_action_ids"] = []
                    elif mutation == "output_root":
                        manifest["output_root"] = str(Path(temp_dir).resolve())
                    elif mutation == "replacement_path":
                        manifest["replacement_queue"]["path"] = str(
                            Path(temp_dir).resolve() / "wrong.json"
                        )
                    else:
                        label = next(iter(manifest["sources"]))
                        manifest["sources"][label]["sha256"] = "0" * 64
                    self.write_json(case["candidate_manifest"], manifest)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["candidate_audit_output"].exists())

    def test_standalone_verifier_rejects_report_tampering(self):
        for mutation, expected in (
            ("content", "content mismatch"),
            ("status", "identity mismatch"),
            ("count", "derivation mismatch"),
            ("replacement", "derivation mismatch"),
            ("automatic", "derivation mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    report = self.run_case(case)
                    if mutation == "content":
                        case["candidate_audit_output"].write_text(
                            "{}\n", encoding="utf-8"
                        )
                    elif mutation == "status":
                        report["status"] = "failed"
                        self.write_json(case["candidate_audit_output"], report)
                    elif mutation == "count":
                        report["completed_action_count"] = 0
                        self.write_json(case["candidate_audit_output"], report)
                    elif mutation == "replacement":
                        report["replacement_queue"]["sha256"] = "0" * 64
                        self.write_json(case["candidate_audit_output"], report)
                    else:
                        report["queue_automatically_replaced"] = True
                        self.write_json(case["candidate_audit_output"], report)
                    with self.assertRaisesRegex(ValueError, expected):
                        self.verify(case, report)

    def test_output_protection_collision_lock_and_interruption_are_transactional(self):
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
                        case["candidate_audit_output"] = case["candidate_manifest"]
                    elif mutation == "protected_root":
                        case["candidate_audit_output"] = (
                            case["candidate_output"] / "audit.json"
                        )
                    elif mutation == "output":
                        case["candidate_audit_output"].write_text(
                            "existing\n", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (
                            root
                            / ".replacement-candidate.audit.json.replacement-candidate-audit.lock"
                        ).mkdir()
                    patcher = (
                        mock.patch.object(
                            auditor.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(
                            auditor.os, "rename", wraps=auditor.os.rename
                        )
                    )
                    with (
                        mock.patch.object(
                            auditor, "require_heavy_worker", return_value=64 * 1024**3
                        ),
                        patcher,
                    ):
                        exception_type = (
                            RuntimeError if mutation == "interrupt" else ValueError
                        )
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation not in {"output", "protected", "protected_root"}:
                        self.assertFalse(case["candidate_audit_output"].exists())
                    self.assertEqual(
                        list(root.glob(".replacement-candidate.audit.json.staging-*")),
                        [],
                    )
                    self.assertEqual(
                        list(
                            root.glob(".replacement-candidate.audit.json.candidate-*")
                        ),
                        [],
                    )

    def test_input_race_and_post_publication_failure_roll_back(self):
        for mutation, expected in (
            ("packet_race", "(?:candidate_manifest changed|sha256 mismatch)"),
            ("post_publish", "synthetic post-publish failure"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "packet_race":
                        original_rename = auditor.os.rename
                        rename_count = 0

                        def rename_then_change(source, destination):
                            nonlocal rename_count
                            original_rename(source, destination)
                            rename_count += 1
                            if rename_count == 1:
                                case["candidate_manifest"].write_text(
                                    "changed\n", encoding="utf-8"
                                )

                        rename_patch = mock.patch.object(
                            auditor.os, "rename", side_effect=rename_then_change
                        )
                        verify_patch = mock.patch.object(
                            auditor, "verify_report", wraps=auditor.verify_report
                        )
                    else:
                        rename_patch = mock.patch.object(
                            auditor.os, "rename", wraps=auditor.os.rename
                        )
                        original_verify = auditor.verify_report
                        verify_count = 0

                        def fail_final_verify(*args, **kwargs):
                            nonlocal verify_count
                            verify_count += 1
                            if verify_count == 3:
                                raise ValueError("synthetic post-publish failure")
                            return original_verify(*args, **kwargs)

                        verify_patch = mock.patch.object(
                            auditor, "verify_report", side_effect=fail_final_verify
                        )
                    with (
                        mock.patch.object(
                            auditor, "require_heavy_worker", return_value=64 * 1024**3
                        ),
                        rename_patch,
                        verify_patch,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["candidate_audit_output"].exists())

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "external_action_queue_replacement_candidate_auditor_source_pins_v1.json"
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
