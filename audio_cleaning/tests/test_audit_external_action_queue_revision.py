from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
TESTS = ROOT / "audio_cleaning" / "tests"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_module(
    "audit_external_action_queue_revision",
    SCRIPTS / "audit_external_action_queue_revision.py",
)
completion_tests = load_module(
    "completion_auditor_test_fixtures",
    TESTS / "test_audit_external_action_completion_evidence.py",
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionQueueRevisionAuditorTest(unittest.TestCase):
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

    def write_completion(self, root: Path, base: dict, action_id: str) -> dict:
        queue = json.loads(base["queue"].read_text(encoding="utf-8"))
        action = next(row for row in queue["actions"] if row["action_id"] == action_id)
        artifact_hash = hashlib.sha256(f"artifact:{action_id}".encode()).hexdigest()
        completion = {
            "version": auditor.completion_auditor.COMPLETION_VERSION,
            "completion_id": f"external-action-completion-{action_id}",
            "created_at": "2026-07-21T00:00:00+00:00",
            "queue": {
                "path": str(base["queue"].resolve()),
                "sha256": sha256_file(base["queue"]),
            },
            "action_id": action_id,
            "owner_role": action["owner_role"],
            "action_class": action["action_class"],
            "prior_status": action["status"],
            "completion_evidence": self.completion_fixture.completion_values(
                action, artifact_hash
            ),
            "custody_artifacts": [
                {
                    "artifact_id": f"artifact-{action_id}",
                    "custody_reference": f"custody-{action_id}",
                    "sha256": artifact_hash,
                    "captured_at": "2026-07-20T00:00:00+00:00",
                    "access_control_class": auditor.completion_auditor.ACCESS_CONTROL_CLASSES[
                        action["action_class"]
                    ],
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
        completion_path = self.write_json(
            root / f"completion-{action_id}.json", completion
        )
        case = {
            **base,
            "completion": completion_path,
            "output": root / f"completion-{action_id}.audit.json",
        }
        self.completion_fixture.run_case(case)
        return {
            "action_id": action_id,
            "completion": completion_path,
            "audit": case["output"],
        }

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
        base = self.completion_fixture.write_case(root / "base", action_ids[0])
        completions = [self.write_completion(root, base, action_id) for action_id in action_ids]
        queue = json.loads(base["queue"].read_text(encoding="utf-8"))
        completed_ids = sorted(action_ids)
        completed_by_id = {row["action_id"]: row for row in completions}
        created_at = datetime.now(timezone.utc).isoformat()
        revision = {
            "version": auditor.REVISION_VERSION,
            "revision_id": "external-action-queue-revision-test-001",
            "created_at": created_at,
            "prior_queue": {
                "path": str(base["queue"].resolve()),
                "sha256": sha256_file(base["queue"]),
            },
            "completed_actions": [
                {
                    "action_id": action_id,
                    "completion_audit": {
                        "path": str(completed_by_id[action_id]["audit"].resolve()),
                        "sha256": sha256_file(completed_by_id[action_id]["audit"]),
                    },
                }
                for action_id in completed_ids
            ],
            "open_actions": [
                {
                    **action,
                    "dependencies": [
                        dependency
                        for dependency in action["dependencies"]
                        if dependency not in set(completed_ids)
                    ],
                }
                for action in queue["actions"]
                if action["action_id"] not in set(completed_ids)
            ],
            "open_action_count": len(queue["actions"]) - len(completed_ids),
            "owner_authorization": {
                "authorized_at": datetime.now(timezone.utc).isoformat(),
                "owner_role": "program_operations_owner",
                "authorization_reference": "queue-revision-approval-001",
                "queue_replacement_authorized": True,
                "sensitive_payload_reviewed_absent": True,
            },
            "automatic_replacement_authorized": False,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return {
            **base,
            "completions": completions,
            "revision": self.write_json(root / "revision.json", revision),
            "revision_source_pins": self.write_source_pins(
                root / "revision-source-pins.json"
            ),
            "revision_output": root / "revision.audit.json",
        }

    def call(
        self,
        case: dict,
        *,
        revision_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return auditor.build(
            case["revision"],
            revision_hash or sha256_file(case["revision"]),
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["revision_source_pins"],
            source_pins_hash or sha256_file(case["revision_source_pins"]),
            case["revision_output"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action queue revision audit"
        )
        return result

    def mutate_revision(self, case: dict, mutation) -> None:
        value = json.loads(case["revision"].read_text(encoding="utf-8"))
        mutation(value)
        self.write_json(case["revision"], value)

    def test_one_completion_produces_manual_replacement_readiness_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            queue_hash = sha256_file(case["queue"])
            result = self.run_case(case)
            persisted = json.loads(case["revision_output"].read_text(encoding="utf-8"))

            self.assertEqual(result, persisted)
            self.assertEqual(result["prior_open_action_count"], 8)
            self.assertEqual(result["completed_action_count"], 1)
            self.assertEqual(result["revised_open_action_count"], 7)
            self.assertTrue(result["exact_prior_action_partition_verified"])
            self.assertTrue(result["ready_for_manual_queue_replacement"])
            self.assertFalse(result["queue_automatically_replaced"])
            self.assertFalse(result["actions_automatically_closed"])
            self.assertFalse(result["substantive_external_facts_machine_verified"])
            self.assertFalse(result["sensitive_payload_included"])
            self.assertFalse(result["ready_for_counting"])
            self.assertEqual(result["counted_hours"], 0.0)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertEqual(sha256_file(case["queue"]), queue_hash)

    def test_multiple_completions_preserve_prior_action_order(self):
        action_ids = (
            "send_prompt_authoring_rfi",
            "authorize_omac_hf_for_rasa",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), action_ids)
            result = self.run_case(case)
            revision = json.loads(case["revision"].read_text(encoding="utf-8"))
            queue = json.loads(case["queue"].read_text(encoding="utf-8"))
            replacement = {
                **queue,
                "actions": revision["open_actions"],
                "open_action_count": revision["open_action_count"],
            }
            replacement_path = self.write_json(
                Path(temp_dir) / "replacement.json", replacement
            )
            replacement_report = auditor.completion_auditor.queue_auditor.audit(
                replacement_path, case["repo_root"]
            )

        self.assertEqual(result["completed_action_ids"], sorted(action_ids))
        self.assertEqual(result["revised_open_action_count"], 6)
        self.assertTrue(result["only_audited_completed_dependencies_removed"])
        self.assertEqual(
            result["revised_open_action_ids"],
            [
                "send_vendor_no_audio_rfi",
                "approve_commissioned_rights_terms",
                "approve_commissioned_budget_envelope",
                "staff_twenty_hour_listening_pilot",
                "contract_two_hour_prompt_pilot",
                "contract_twenty_hour_recording_pilot",
            ],
        )
        contract = next(
            row
            for row in revision["open_actions"]
            if row["action_id"] == "contract_two_hour_prompt_pilot"
        )
        self.assertEqual(contract["dependencies"], [])
        self.assertEqual(replacement_report["status"], "passed")
        self.assertEqual(replacement_report["issue_count"], 0)

    def test_partition_and_completion_identity_tampering_fail(self):
        mutations = (
            (
                "alter_open_row",
                lambda value: value["open_actions"][0].__setitem__(
                    "required_action", "changed"
                ),
                "exact partition",
            ),
            (
                "omit_open_row",
                lambda value: value["open_actions"].pop(),
                "exact partition",
            ),
            (
                "reorder_open_rows",
                lambda value: value["open_actions"].reverse(),
                "exact partition",
            ),
            (
                "remove_unaudited_dependency",
                lambda value: next(
                    row
                    for row in value["open_actions"]
                    if row["action_id"] == "contract_two_hour_prompt_pilot"
                )["dependencies"].clear(),
                "exact partition",
            ),
            (
                "wrong_open_count",
                lambda value: value.__setitem__("open_action_count", 99),
                "open action count",
            ),
            (
                "empty_completed",
                lambda value: value.__setitem__("completed_actions", []),
                "nonempty array",
            ),
            (
                "wrong_action_id",
                lambda value: value["completed_actions"][0].__setitem__(
                    "action_id", "send_vendor_no_audio_rfi"
                ),
                "identity mismatch",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.mutate_revision(case, mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["revision_output"].exists())

        for label, mutation, expected in (
            (
                "unsorted_completed",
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
        ):
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(
                        Path(temp_dir),
                        ("authorize_omac_hf_for_rasa", "send_vendor_no_audio_rfi"),
                    )
                    self.mutate_revision(case, mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_authorization_timing_and_zero_hour_guards_fail_closed(self):
        mutations = (
            (
                "wrong_role",
                lambda value: value["owner_authorization"].__setitem__(
                    "owner_role", "procurement_owner"
                ),
                "owner role mismatch",
            ),
            (
                "replacement_not_authorized",
                lambda value: value["owner_authorization"].__setitem__(
                    "queue_replacement_authorized", False
                ),
                "must be true",
            ),
            (
                "sensitive_review_not_confirmed",
                lambda value: value["owner_authorization"].__setitem__(
                    "sensitive_payload_reviewed_absent", False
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
                "accepted_hours",
                lambda value: value.__setitem__("final_accepted_hours", 1.0),
                "must be exactly zero",
            ),
            (
                "created_future",
                lambda value: value.__setitem__(
                    "created_at", "2100-01-01T00:00:00+00:00"
                ),
                "creation time is in the future",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.mutate_revision(case, mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_forged_completion_audit_reports_fail_replay(self):
        mutations = (
            (
                "readiness",
                lambda report: report.__setitem__(
                    "ready_for_owner_queue_revision", False
                ),
                "identity mismatch",
            ),
            (
                "action_id",
                lambda report: report.__setitem__(
                    "action_id", "send_vendor_no_audio_rfi"
                ),
                "identity mismatch",
            ),
            (
                "output",
                lambda report: report.__setitem__("output", "/tmp/forged.json"),
                "identity mismatch",
            ),
            (
                "hours",
                lambda report: report.__setitem__("candidate_audio_hours", 1.0),
                "must be exactly zero",
            ),
            (
                "source_hash",
                lambda report: report["sources"][
                    "external_action_queue_auditor"
                ].__setitem__("sha256", "0" * 64),
                "sha256 mismatch",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    audit_path = case["completions"][0]["audit"]
                    report = json.loads(audit_path.read_text(encoding="utf-8"))
                    mutation(report)
                    self.write_json(audit_path, report)
                    self.mutate_revision(
                        case,
                        lambda value: value["completed_actions"][0][
                            "completion_audit"
                        ].__setitem__("sha256", sha256_file(audit_path)),
                    )
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_hashes_and_changed_underlying_evidence_fail(self):
        cases = (
            ("revision_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("completion_record", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        )
        for mutation, expected in cases:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation in {"revision_hash", "queue_hash", "source_pins_hash"}:
                        kwargs[mutation] = "0" * 64
                    elif mutation == "completion_record":
                        case["completions"][0]["completion"].write_text(
                            "{}\n", encoding="utf-8"
                        )
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["revision_output"].exists())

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
                        case["revision_output"] = case["revision"]
                    elif mutation == "output":
                        case["revision_output"].write_text(
                            "existing\n", encoding="utf-8"
                        )
                    elif mutation == "lock":
                        (root / ".revision.audit.json.queue-revision-audit.lock").mkdir()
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
                        exception_type = RuntimeError if mutation == "interrupt" else ValueError
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation not in {"output", "protected"}:
                        self.assertFalse(case["revision_output"].exists())
                    self.assertEqual(
                        list(root.glob(".revision.audit.json.staging-*")), []
                    )

    def test_evidence_change_during_publication_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            original_rename = auditor.os.rename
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
                    auditor, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(auditor.os, "rename", side_effect=rename_then_change),
            ):
                with self.assertRaisesRegex(ValueError, "completion_record changed"):
                    self.call(case)

            self.assertFalse(case["revision_output"].exists())
            self.assertEqual(list(root.glob(".revision.audit.json.candidate-*")), [])

    def test_checked_in_source_registry_is_exact(self):
        path = SOURCES / "external_action_queue_revision_auditor_source_pins_v1.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], auditor.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(auditor.SOURCE_PATHS))
        for label, source_path in auditor.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
