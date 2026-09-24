from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_commissioned_rights_ledger.py"
)
SPEC = importlib.util.spec_from_file_location("audit_commissioned_rights_ledger", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def row(**overrides):
    value = {
        "speaker_id": "speaker-1",
        "speaker_identity_scope": "collection_global_pseudonymous",
        "speaker_release_id": "release-1",
        "speaker_release_revision": "release-v1",
        "release_document_sha256": digest("signed-release-1"),
        "release_executed_at": "2026-07-15T09:00:00+05:45",
        "release_status": "executed",
        "adult_age_verified": True,
        "age_verification_record_id": "age-check-1",
        "compensation_record_id": "compensation-1",
        "withdrawal_policy_id": "withdrawal-v1",
        "deletion_request_channel_id": "deletion-channel-v1",
        "rights_package_id": "rights-v1",
        "rights_status": "redistributable",
        "recording_authorized": True,
        "model_training_authorized": True,
        "tts_and_synthetic_voice_authorized": True,
        "derivative_audio_authorized": True,
        "evaluation_authorized": True,
        "retention_authorized": True,
        "commercial_use_authorized": True,
        "redistribution_authorized": True,
        "privacy_notice_id": "privacy-v1",
        "private_identity_mapping_policy_id": "identity-map-v1",
        "vendor_chain_id": "direct-collection-v1",
        "recording_jurisdiction": "NP",
        "storage_and_transfer_terms_id": "storage-transfer-v1",
        "withdrawal_effect_summary": "Prospective deletion process is defined.",
        "rights_decision_id": "rights-decision-1",
        "legal_review_id": "legal-review-1",
        "legal_reviewer_id": "legal-reviewer-1",
        "legal_reviewed_at": "2026-07-15T10:00:00+05:45",
    }
    value.update(overrides)
    return value


class CommissionedRightsLedgerAuditorTests(unittest.TestCase):
    def write_ledger(self, root: Path, rows) -> Path:
        path = root / "rights.jsonl"
        path.write_text(
            "".join(json.dumps(value, sort_keys=True) + "\n" for value in rows),
            encoding="utf-8",
        )
        return path

    def test_valid_release_passes_without_counting_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(self.write_ledger(Path(temp_dir), [row()]))
        self.assertTrue(report["ready_for_commissioned_intake"])
        self.assertEqual(report["unique_speakers"], 1)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_tts_and_training_authorization_are_required(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(
                self.write_ledger(
                    Path(temp_dir),
                    [row(model_training_authorized=False, tts_and_synthetic_voice_authorized=False)],
                )
            )
        self.assertFalse(report["ready_for_commissioned_intake"])
        self.assertEqual(report["issue_counts"]["required_authorization_missing"], 2)

    def test_redistributable_requires_explicit_redistribution(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(
                self.write_ledger(Path(temp_dir), [row(redistribution_authorized=False)])
            )
        self.assertFalse(report["ready_for_commissioned_intake"])
        self.assertEqual(
            report["issue_counts"]["redistributable_without_authorization"], 1
        )

    def test_legal_review_cannot_precede_execution(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(
                self.write_ledger(
                    Path(temp_dir),
                    [row(legal_reviewed_at="2026-07-15T08:00:00+05:45")],
                )
            )
        self.assertFalse(report["ready_for_commissioned_intake"])
        self.assertEqual(report["issue_counts"]["legal_review_precedes_release"], 1)


if __name__ == "__main__":
    unittest.main()
