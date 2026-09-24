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
    / "audit_commissioned_intake_manifest.py"
)
SPEC = importlib.util.spec_from_file_location("audit_commissioned_intake_manifest", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def row(**overrides):
    prompt_hash = digest("prompt")
    value = {
        "segment_id": "segment-1",
        "collection_lot_id": "pilot-10-speakers-lot-1",
        "session_id": "session-1",
        "speaker_id": "speaker-1",
        "speaker_identity_scope": "collection_global_pseudonymous",
        "gender_self_reported": "F",
        "language": "ne-NP",
        "recorded_at": "2026-07-15T12:00:00+05:45",
        "start_sec": 0.0,
        "end_sec": 10.0,
        "duration_sec": 10.0,
        "audio_object_path": "pilot-1/speaker-1/segment-1.flac",
        "audio_object_sha256": digest("object-1"),
        "pcm_sha256": digest("pcm-1"),
        "sample_rate": 48000,
        "channels": 1,
        "bit_depth": 24,
        "container": "flac",
        "single_speaker": True,
        "transcript_status": "prompt_exact",
        "transcript_text_sha256": prompt_hash,
        "prompt_id": "prompt-1",
        "prompt_revision": "prompt-set-v1",
        "prompt_source": "owned-prompt-set",
        "prompt_license": "proprietary-owned",
        "prompt_rights_evidence_id": "prompt-rights-v1",
        "prompt_text_sha256": prompt_hash,
        "speaker_release_id": "release-1",
        "speaker_release_revision": "release-v1",
        "adult_age_verified": True,
        "compensation_record_id": "compensation-1",
        "withdrawal_policy_id": "withdrawal-v1",
        "rights_package_id": "rights-v1",
        "recording_authorization_id": "recording-auth-1",
        "session_environment_log_id": "environment-1",
        "vendor_chain_id": "direct-collection-v1",
        "pii_status": "none",
        "source_manifest_revision": "commissioned-pilot-v1",
    }
    value.update(overrides)
    return value


class CommissionedIntakeManifestAuditorTests(unittest.TestCase):
    def write_manifest(self, root: Path, rows) -> Path:
        path = root / "manifest.jsonl"
        path.write_text(
            "".join(json.dumps(value, sort_keys=True) + "\n" for value in rows),
            encoding="utf-8",
        )
        return path

    def write_prompt_manifest(self, root: Path) -> Path:
        path = root / "prompts.jsonl"
        value = {
            "prompt_id": "prompt-1",
            "prompt_revision": "prompt-set-v1",
            "text_sha256": digest("prompt"),
            "source_locator": "owned-prompt-set",
            "license": "proprietary-owned",
            "rights_evidence_id": "prompt-rights-v1",
        }
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def write_rights_ledger(self, root: Path) -> Path:
        path = root / "rights.jsonl"
        value = {
            "speaker_id": "speaker-1",
            "speaker_release_id": "release-1",
            "speaker_release_revision": "release-v1",
            "release_executed_at": "2026-07-15T10:00:00+05:45",
            "adult_age_verified": True,
            "compensation_record_id": "compensation-1",
            "withdrawal_policy_id": "withdrawal-v1",
            "rights_package_id": "rights-v1",
            "vendor_chain_id": "direct-collection-v1",
        }
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def audit(self, root: Path, rows):
        manifest = self.write_manifest(root, rows)
        prompts = self.write_prompt_manifest(root)
        rights = self.write_rights_ledger(root)
        return auditor.audit(
            manifest,
            prompts,
            auditor.sha256_file(prompts),
            rights,
            auditor.sha256_file(rights),
        )

    def test_valid_intake_passes_without_counting_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = self.audit(Path(temp_dir), [row()])
        self.assertTrue(report["ready_for_audio_object_and_quality_audit"])
        self.assertEqual(report["gross_recorded_manifest_hours"], round(10 / 3600, 6))
        self.assertEqual(report["verified_audio_object_hours"], 0.0)
        self.assertEqual(report["candidate_hours"], 0.0)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_duplicate_pcm_and_unsafe_path_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = self.audit(
                Path(temp_dir),
                [
                    row(),
                    row(
                        segment_id="segment-2",
                        session_id="session-2",
                        audio_object_path="../segment-2.flac",
                        audio_object_sha256=digest("object-2"),
                    ),
                ],
            )
        self.assertFalse(report["ready_for_audio_object_and_quality_audit"])
        self.assertEqual(report["issue_counts"]["duplicate_pcm_sha256"], 1)
        self.assertEqual(report["issue_counts"]["unsafe_audio_object_path"], 1)

    def test_recording_format_and_rights_preflight_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = self.audit(
                Path(temp_dir),
                [
                    row(
                        sample_rate=16000,
                        channels=2,
                        bit_depth=16,
                        adult_age_verified=False,
                        speaker_release_id="",
                        pii_status="unknown",
                    )
                ],
            )
        self.assertFalse(report["ready_for_audio_object_and_quality_audit"])
        self.assertEqual(report["issue_counts"]["recording_format_below_contract"], 1)
        self.assertEqual(report["issue_counts"]["adult_age_not_verified"], 1)
        self.assertEqual(report["issue_counts"]["pii_unresolved"], 1)
        self.assertEqual(
            report["issue_counts"]["empty_rights_or_provenance_reference"], 1
        )

    def test_prompt_exact_requires_matching_hashes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = self.audit(
                Path(temp_dir), [row(transcript_text_sha256=digest("different transcript"))]
            )
        self.assertFalse(report["ready_for_audio_object_and_quality_audit"])
        self.assertEqual(report["issue_counts"]["prompt_transcript_hash_mismatch"], 1)

    def test_intake_prompt_must_resolve_exactly(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = self.audit(
                Path(temp_dir),
                [row(prompt_revision="untracked-revision")],
            )
        self.assertFalse(report["ready_for_audio_object_and_quality_audit"])
        self.assertEqual(report["issue_counts"]["prompt_manifest_mismatch"], 1)

    def test_intake_release_must_resolve_before_recording(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = self.audit(
                Path(temp_dir),
                [row(recorded_at="2026-07-15T09:00:00+05:45")],
            )
        self.assertFalse(report["ready_for_audio_object_and_quality_audit"])
        self.assertEqual(report["issue_counts"]["rights_ledger_mismatch"], 1)


if __name__ == "__main__":
    unittest.main()
