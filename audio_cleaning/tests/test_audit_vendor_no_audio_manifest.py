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
    / "audit_vendor_no_audio_manifest.py"
)
SPEC = importlib.util.spec_from_file_location("audit_vendor_no_audio_manifest", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


def row(**overrides):
    value = {
        "segment_id": "segment-1",
        "recording_id": "recording-1",
        "start_sec": 0.0,
        "end_sec": 10.0,
        "duration_sec": 10.0,
        "language": "ne-NP",
        "speaker_id": "speaker-1",
        "speaker_identity_scope": "dataset_global_pseudonymous",
        "gender_self_reported": "F",
        "transcript_status": "included_human",
        "transcript_source_id": "transcript-source-1",
        "transcript_text_sha256": hashlib.sha256(b"text").hexdigest(),
        "sample_rate": 48000,
        "channels": 1,
        "bit_depth": 24,
        "channel_index": 0,
        "segment_audio_fingerprint": "pcm-sha256:segment-1",
        "parent_object_sha256": hashlib.sha256(b"audio").hexdigest(),
        "single_speaker": True,
        "overlap_status": "none",
        "rights_package_id": "rights-1",
        "consent_or_lawful_basis_id": "consent-1",
        "pii_status": "none",
        "withdrawal_policy_id": "withdrawal-1",
        "source_manifest_revision": "vendor-manifest-v1",
    }
    value.update(overrides)
    return value


class VendorManifestAuditorTests(unittest.TestCase):
    def write_manifest(self, root: Path, rows) -> Path:
        path = root / "manifest.jsonl"
        path.write_text(
            "".join(json.dumps(value, sort_keys=True) + "\n" for value in rows),
            encoding="utf-8",
        )
        return path

    def test_valid_manifest_passes_without_counting_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = self.write_manifest(Path(temp_dir), [row()])
            report = auditor.audit(manifest)
        self.assertTrue(report["ready_for_bounded_sample_diligence"])
        self.assertEqual(report["gross_manifest_hours"], round(10.0 / 3600.0, 6))
        self.assertEqual(report["candidate_hours"], 0.0)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_duplicate_fingerprint_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = self.write_manifest(
                Path(temp_dir),
                [
                    row(),
                    row(
                        segment_id="segment-2",
                        recording_id="recording-2",
                    ),
                ],
            )
            report = auditor.audit(manifest)
        self.assertFalse(report["ready_for_bounded_sample_diligence"])
        self.assertEqual(report["issue_counts"]["duplicate_segment_fingerprint"], 1)

    def test_local_speaker_identity_and_unresolved_pii_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = self.write_manifest(
                Path(temp_dir),
                [
                    row(
                        speaker_identity_scope="recording_local",
                        pii_status="unknown",
                    )
                ],
            )
            report = auditor.audit(manifest)
        self.assertFalse(report["ready_for_bounded_sample_diligence"])
        self.assertEqual(
            report["issue_counts"]["insufficient_speaker_identity_scope"], 1
        )
        self.assertEqual(report["issue_counts"]["pii_unresolved"], 1)

    def test_duration_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = self.write_manifest(
                Path(temp_dir), [row(duration_sec=9.0)]
            )
            report = auditor.audit(manifest)
        self.assertFalse(report["ready_for_bounded_sample_diligence"])
        self.assertEqual(report["issue_counts"]["duration_mismatch"], 1)


if __name__ == "__main__":
    unittest.main()
