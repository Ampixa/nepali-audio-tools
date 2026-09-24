from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auditor = load_script("audit_external_action_completion_evidence")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExternalActionCompletionEvidenceAuditorTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def action(
        self,
        action_id: str,
        action_class: str,
        status: str,
        fields: list[str],
        *,
        dependencies: list[str] | None = None,
    ) -> dict:
        owner_role = {
            "credential_authorization": "infrastructure_security_owner",
            "procurement": "procurement_owner",
            "legal_review": "legal_owner",
            "budget_approval": "program_budget_owner",
            "contracting": "procurement_owner",
            "staffing": "review_operations_owner",
        }[action_class]
        return {
            "action_id": action_id,
            "priority": 2 if dependencies else 1,
            "owner_role": owner_role,
            "action_class": action_class,
            "status": status,
            "blocking_scope": (
                "rasa_nepali_retrieval_only"
                if action_class == "credential_authorization"
                else f"{action_id}_scope"
            ),
            "required_action": f"Complete {action_id}",
            "completion_evidence_fields": fields,
            "unlocks": [f"{action_id} unlock"],
            "dependencies": dependencies or [],
            "evidence_ids": ["program_config_v1", "supporting_evidence_v1"],
            "counted_hours": 0.0,
        }

    def actions(self) -> list[dict]:
        return [
            self.action(
                "authorize_omac_hf_for_rasa",
                "credential_authorization",
                "awaiting_explicit_authorization",
                [
                    "authorized_host_id",
                    "authorization_scope",
                    "authorization_timestamp",
                    "credential_handling_confirmation",
                ],
            ),
            self.action(
                "send_vendor_no_audio_rfi",
                "procurement",
                "draft_not_sent",
                [
                    "recipient_organization_id",
                    "rfi_revision_sha256",
                    "sent_timestamp",
                    "response_due_timestamp",
                ],
            ),
            self.action(
                "send_prompt_authoring_rfi",
                "procurement",
                "draft_not_sent",
                [
                    "recipient_organization_id",
                    "rfi_revision_sha256",
                    "sent_timestamp",
                    "response_due_timestamp",
                ],
            ),
            self.action(
                "approve_commissioned_rights_terms",
                "legal_review",
                "legal_review_not_started",
                [
                    "legal_review_id",
                    "approved_terms_revision_sha256",
                    "reviewer_role",
                    "reviewed_timestamp",
                    "jurisdiction_confirmation",
                ],
            ),
            self.action(
                "approve_commissioned_budget_envelope",
                "budget_approval",
                "budget_not_approved",
                [
                    "budget_approval_id",
                    "approved_stage_ids",
                    "approved_timestamp",
                    "spend_ceiling_reference",
                ],
            ),
            self.action(
                "staff_twenty_hour_listening_pilot",
                "staffing",
                "not_staffed",
                [
                    "staffing_plan_id",
                    "reviewer_capacity_hours",
                    "access_control_review_id",
                    "staffing_approved_timestamp",
                    "assignment_summary_sha256",
                    "review_ui_registry_sha256",
                    "review_handoff_audit_sha256",
                    "maximum_assigned_playback_hours",
                    "actual_assigned_playback_hours",
                ],
            ),
            self.action(
                "contract_two_hour_prompt_pilot",
                "contracting",
                "not_contracted",
                [
                    "contract_id",
                    "contract_revision_sha256",
                    "counterparty_organization_id",
                    "effective_timestamp",
                    "pilot_delivery_due_timestamp",
                ],
                dependencies=["send_prompt_authoring_rfi"],
            ),
            self.action(
                "contract_twenty_hour_recording_pilot",
                "contracting",
                "not_contracted",
                [
                    "contract_id",
                    "contract_revision_sha256",
                    "counterparty_organization_id",
                    "effective_timestamp",
                    "pilot_delivery_due_timestamp",
                ],
                dependencies=["contract_two_hour_prompt_pilot"],
            ),
        ]

    def completion_values(self, action: dict, artifact_hash: str) -> dict:
        values = {
            "authorized_host_id": "omac-worker-01",
            "authorization_scope": action["blocking_scope"],
            "authorization_timestamp": "2026-07-20T00:00:00+00:00",
            "credential_handling_confirmation": True,
            "recipient_organization_id": "organization-001",
            "rfi_revision_sha256": artifact_hash,
            "sent_timestamp": "2026-07-20T00:00:00+00:00",
            "response_due_timestamp": "2026-07-25T00:00:00+00:00",
            "legal_review_id": "legal-review-001",
            "approved_terms_revision_sha256": artifact_hash,
            "reviewer_role": "external-legal-reviewer",
            "reviewed_timestamp": "2026-07-20T00:00:00+00:00",
            "jurisdiction_confirmation": "nepal-confirmed",
            "budget_approval_id": "budget-approval-001",
            "approved_stage_ids": ["prompt-pilot", "recording-pilot"],
            "approved_timestamp": "2026-07-20T00:00:00+00:00",
            "spend_ceiling_reference": "budget-ceiling-001",
            "staffing_plan_id": "staffing-plan-001",
            "reviewer_capacity_hours": 20.0,
            "access_control_review_id": "access-review-001",
            "staffing_approved_timestamp": "2026-07-20T00:00:00+00:00",
            "assignment_summary_sha256": artifact_hash,
            "review_ui_registry_sha256": artifact_hash,
            "review_handoff_audit_sha256": artifact_hash,
            "maximum_assigned_playback_hours": 20.0,
            "actual_assigned_playback_hours": 20.0,
            "contract_id": "contract-001",
            "contract_revision_sha256": artifact_hash,
            "counterparty_organization_id": "organization-001",
            "effective_timestamp": "2026-07-20T00:00:00+00:00",
            "pilot_delivery_due_timestamp": "2026-07-25T00:00:00+00:00",
        }
        return {field: values[field] for field in action["completion_evidence_fields"]}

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
        self, root: Path, action_id: str = "authorize_omac_hf_for_rasa"
    ) -> dict:
        repo_root = root / "repo"
        config = repo_root / "audio_cleaning/sources/nepali_tts_10000h_program_v1.json"
        config.parent.mkdir(parents=True)
        config.write_text("{}\n", encoding="utf-8")
        support = repo_root / "supporting-evidence.txt"
        support.write_text("supporting evidence\n", encoding="utf-8")
        actions = self.actions()
        queue = {
            "version": "test_external_action_queue_v1",
            "program_config_sha256": sha256_file(config),
            "open_action_count": len(actions),
            "counted_hours": 0.0,
            "counting_rule": "external actions count zero audio",
            "evidence": [
                {
                    "evidence_id": "program_config_v1",
                    "path": "audio_cleaning/sources/nepali_tts_10000h_program_v1.json",
                    "sha256": sha256_file(config),
                },
                {
                    "evidence_id": "supporting_evidence_v1",
                    "path": "supporting-evidence.txt",
                    "sha256": sha256_file(support),
                },
            ],
            "actions": actions,
        }
        queue_path = self.write_json(repo_root / "queue.json", queue)
        action = next(row for row in actions if row["action_id"] == action_id)
        artifact_hash = hashlib.sha256(f"artifact:{action_id}".encode()).hexdigest()
        completion = {
            "version": auditor.COMPLETION_VERSION,
            "completion_id": f"external-action-completion-{action_id}",
            "created_at": "2026-07-21T00:00:00+00:00",
            "queue": {
                "path": str(queue_path.resolve()),
                "sha256": sha256_file(queue_path),
            },
            "action_id": action_id,
            "owner_role": action["owner_role"],
            "action_class": action["action_class"],
            "prior_status": action["status"],
            "completion_evidence": self.completion_values(action, artifact_hash),
            "custody_artifacts": [
                {
                    "artifact_id": f"artifact-{action_id}",
                    "custody_reference": f"custody-{action_id}",
                    "sha256": artifact_hash,
                    "captured_at": "2026-07-20T00:00:00+00:00",
                    "access_control_class": auditor.ACCESS_CONTROL_CLASSES[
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
        completion_path = self.write_json(root / "completion.json", completion)
        return {
            "repo_root": repo_root,
            "config": config,
            "support": support,
            "queue": queue_path,
            "completion": completion_path,
            "source_pins": self.write_source_pins(root / "source-pins.json"),
            "output": root / "completion.audit.json",
        }

    def call(
        self,
        case: dict,
        *,
        completion_hash: str | None = None,
        queue_hash: str | None = None,
        source_pins_hash: str | None = None,
    ):
        return auditor.build(
            case["completion"],
            completion_hash or sha256_file(case["completion"]),
            case["queue"],
            queue_hash or sha256_file(case["queue"]),
            case["repo_root"],
            case["source_pins"],
            source_pins_hash or sha256_file(case["source_pins"]),
            case["output"],
        )

    def run_case(self, case: dict, **kwargs):
        with mock.patch.object(
            auditor, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, **kwargs)
        guard.assert_called_once_with(
            "production external action completion evidence audit"
        )
        return result

    def mutate_completion(self, case: dict, mutation) -> None:
        value = json.loads(case["completion"].read_text(encoding="utf-8"))
        mutation(value)
        self.write_json(case["completion"], value)

    def test_valid_package_is_ready_only_for_owner_queue_revision(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            persisted = json.loads(case["output"].read_text(encoding="utf-8"))

        self.assertEqual(result, persisted)
        self.assertEqual(
            result["completion_contract_status"],
            "verified_non_sensitive_evidence_package",
        )
        self.assertTrue(result["ready_for_owner_queue_revision"])
        self.assertFalse(result["external_action_automatically_closed"])
        self.assertFalse(result["substantive_external_facts_machine_verified"])
        self.assertFalse(result["sensitive_payload_included"])
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_all_six_dependency_free_action_shapes_pass(self):
        action_ids = [row["action_id"] for row in self.actions() if not row["dependencies"]]
        for action_id in action_ids:
            with self.subTest(action_id=action_id):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir), action_id)
                    result = self.run_case(case)
                self.assertEqual(result["action_id"], action_id)
                self.assertEqual(result["dependency_count"], 0)

    def test_dependent_actions_require_a_later_queue_revision(self):
        for action_id in (
            "contract_two_hour_prompt_pilot",
            "contract_twenty_hour_recording_pilot",
        ):
            with self.subTest(action_id=action_id):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir), action_id)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, "later prerequisite-bound"):
                            self.call(case)

    def test_evidence_field_types_chronology_limits_and_sensitive_values_fail(self):
        mutations = (
            (
                "missing_field",
                lambda value: value["completion_evidence"].pop("authorized_host_id"),
                "fields do not exactly match",
            ),
            (
                "sensitive_key",
                lambda value: value["completion_evidence"].__setitem__(
                    "api_key", "redacted"
                ),
                "forbidden sensitive key",
            ),
            (
                "sensitive_value",
                lambda value: value["completion_evidence"].__setitem__(
                    "authorized_host_id", "hf_abcdefghijklmnopqrstuvwxyz"
                ),
                "credential-like value",
            ),
            (
                "scope",
                lambda value: value["completion_evidence"].__setitem__(
                    "authorization_scope", "broader_scope"
                ),
                "authorization scope",
            ),
            (
                "confirmation",
                lambda value: value["completion_evidence"].__setitem__(
                    "credential_handling_confirmation", False
                ),
                "must be true",
            ),
            (
                "event_future",
                lambda value: value["completion_evidence"].__setitem__(
                    "authorization_timestamp", "2026-07-21T01:00:00+00:00"
                ),
                "follows record creation",
            ),
            (
                "nonzero_hours",
                lambda value: value.__setitem__("counted_hours", 1.0),
                "must be exactly zero",
            ),
            (
                "completion_id",
                lambda value: value.__setitem__(
                    "completion_id", "external-action-completion-different-action"
                ),
                "ID does not match the action",
            ),
        )
        for label, mutation, expected in mutations:
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.mutate_completion(case, mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

        for label, mutation, expected in (
            (
                "due_before_sent",
                lambda value: value["completion_evidence"].__setitem__(
                    "response_due_timestamp", "2026-07-19T00:00:00+00:00"
                ),
                "due time must follow",
            ),
            (
                "hash_not_custody_bound",
                lambda value: value["completion_evidence"].__setitem__(
                    "rfi_revision_sha256", "0" * 64
                ),
                "not custody-bound",
            ),
        ):
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir), "send_vendor_no_audio_rfi")
                    self.mutate_completion(case, mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

        for label, field, value in (
            ("maximum", "maximum_assigned_playback_hours", 21.0),
            ("actual", "actual_assigned_playback_hours", 21.0),
            ("capacity", "reviewer_capacity_hours", 19.0),
        ):
            with self.subTest(mutation=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(
                        Path(temp_dir), "staff_twenty_hour_listening_pilot"
                    )
                    self.mutate_completion(
                        case,
                        lambda record, field=field, value=value: record[
                            "completion_evidence"
                        ].__setitem__(field, value),
                    )
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, "approved limits"):
                            self.call(case)

    def test_custody_and_independent_review_are_exact(self):
        mutations = (
            (
                "no_artifacts",
                lambda value: value.__setitem__("custody_artifacts", []),
                "nonempty array",
            ),
            (
                "payload",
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
                "artifact_future",
                lambda value: value["custody_artifacts"][0].__setitem__(
                    "captured_at", "2026-07-21T01:00:00+00:00"
                ),
                "capture time follows",
            ),
            (
                "same_reviewer",
                lambda value: value["independent_review"].__setitem__(
                    "reviewer_role", value["owner_role"]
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
                "review_early",
                lambda value: value["independent_review"].__setitem__(
                    "reviewed_at", "2026-07-20T00:00:00+00:00"
                ),
                "predates completion record",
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
                    self.mutate_completion(case, mutation)
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_hashes_queue_evidence_and_source_pins_fail_closed(self):
        for mutation, expected in (
            ("completion_hash", "sha256 mismatch"),
            ("queue_hash", "sha256 mismatch"),
            ("source_pins_hash", "sha256 mismatch"),
            ("queue_evidence", "queue audit did not pass"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    kwargs = {}
                    if mutation == "completion_hash":
                        kwargs["completion_hash"] = "0" * 64
                    elif mutation == "queue_hash":
                        kwargs["queue_hash"] = "0" * 64
                    elif mutation == "source_pins_hash":
                        kwargs["source_pins_hash"] = "0" * 64
                    else:
                        case["support"].write_text("changed\n", encoding="utf-8")
                    with mock.patch.object(
                        auditor, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, **kwargs)
                    self.assertFalse(case["output"].exists())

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
                        case["output"] = case["completion"]
                    elif mutation == "output":
                        case["output"].write_text("existing\n", encoding="utf-8")
                    elif mutation == "lock":
                        (root / ".completion.audit.json.completion-audit.lock").mkdir()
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
                            auditor,
                            "require_heavy_worker",
                            return_value=64 * 1024**3,
                        ),
                        patcher,
                    ):
                        exception_type = (
                            RuntimeError if mutation == "interrupt" else ValueError
                        )
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation not in {"output", "protected"}:
                        self.assertFalse(case["output"].exists())
                    self.assertEqual(
                        list(root.glob(".completion.audit.json.staging-*")), []
                    )

    def test_queue_evidence_change_during_publication_fails_closed(self):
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
                    case["support"].write_text("changed\n", encoding="utf-8")

            with (
                mock.patch.object(
                    auditor, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    auditor.os, "rename", side_effect=rename_then_change
                ),
            ):
                with self.assertRaisesRegex(ValueError, "queue_evidence.*changed"):
                    self.call(case)

            self.assertFalse(case["output"].exists())
            self.assertEqual(list(root.glob(".completion.audit.json.candidate-*")), [])

    def test_checked_in_source_registry_is_exact(self):
        path = SOURCES / "external_action_completion_evidence_auditor_source_pins_v1.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], auditor.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(auditor.SOURCE_PATHS))
        for label, source_path in auditor.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
