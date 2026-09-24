from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
AUDITOR_SPEC = importlib.util.spec_from_file_location(
    "audit_queryable_corpus_contract", SCRIPTS / "audit_queryable_corpus_contract.py"
)
auditor = importlib.util.module_from_spec(AUDITOR_SPEC)
assert AUDITOR_SPEC.loader is not None
AUDITOR_SPEC.loader.exec_module(auditor)
publisher = auditor.publisher

POLICIES = {
    "test_source": {
        "license": "CC-BY-4.0",
        "rights_status": "redistributable",
        "rights_evidence_url": "https://example.test/rights",
        "source_url": "https://example.test/source",
    }
}


def final_row(**overrides):
    row = {
        "id": "segment-1",
        "source": "test_source",
        "tier": "clean_tts",
        "who_quality": "upstream-id",
        "audio_available": True,
        "audio_ref": "audio/segment-1.wav",
        "text": "test",
        "duration_sec": 5.0,
        "speaker_global_id": "speaker-1",
        "gender": "F",
        "genre": "read_speech",
        "music_score": 0.0,
        "music_heavy": False,
        "snr_proxy_db": 25.0,
        "cleanliness": "clean",
        "source_url": "https://example.test/source",
        "channel_id": "public:test",
        "video_id": "public:segment-1",
        "retrieval_id": "retrieval:segment-1",
        "retrieved_at": "2026-07-15T00:00:00Z",
        "transcript_source": "upstream",
        "transcript_language": "ne",
        "transcript_status": "source_verified",
        "speaker_identity_quality": "upstream_id",
        "audio_resolved_available": True,
        "audio_resolved_ref": "audio/segment-1.wav",
        "sample_rate": 16000,
        "channels": 1,
        "audio_fingerprint": "sha256:segment-1",
        "license": "CC-BY-4.0",
        "rights_status": "redistributable",
        "rights_evidence_url": "https://example.test/rights",
        "quality_cleanliness": "clean",
        "quality_snr_proxy_db": 25.0,
        "quality_music_score": 0.0,
        "noise_score": 0.0,
        "clipping_fraction": 0.0,
        "silence_fraction": 0.01,
        "pipeline_version": "test-v1",
        "source_manifest_revision": "sha256:manifest",
        "review_status": "human_pass",
        "acceptance_status": "final_accepted",
        "final_accepted": True,
        "contract_version": publisher.CONTRACT_VERSION,
        "contract_complete": True,
        "contract_missing_fields": "",
        "source_policy_revision": "",
        "publisher_version": publisher.PUBLISHER_VERSION,
        "published_at": "2026-07-15T00:00:00Z",
    }
    row.update(overrides)
    return row


class ContractAuditorTests(unittest.TestCase):
    def write_package(self, root: Path, segment_rows, speaker_rows):
        policy = root / "policy.json"
        policy.write_text(
            json.dumps({"version": "test-policy", "sources": POLICIES}), encoding="utf-8"
        )
        policy_sha = publisher.sha256_file(policy)
        normalized = []
        for row in segment_rows:
            row = dict(row)
            row["source_policy_revision"] = policy_sha
            normalized.append(row)
        segments = root / "segments.parquet"
        speakers = root / "speakers.parquet"
        pq.write_table(pa.Table.from_pylist(normalized), segments)
        pq.write_table(pa.Table.from_pylist(speaker_rows), speakers)
        return segments, speakers, policy

    def test_valid_package_passes_and_reconciles_scorecard(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, speakers, policy = self.write_package(
                root,
                [final_row()],
                [
                    {
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "final_accepted_hours": 5.0 / 3600.0,
                        "final_accepted_segments": 1,
                    }
                ],
            )
            report = auditor.audit(segments, speakers, policy, batch_size=1)
            self.assertTrue(report["ready_for_counting"])
            self.assertEqual(report["final_accepted_rows"], 1)
            self.assertEqual(report["unique_final_audio_fingerprints"], 1)
            self.assertEqual(report["issue_count"], 0)
            self.assertEqual(
                report["final_quality_policy_version"], "tts_final_quality_v1"
            )
            self.assertFalse(report["legacy_schema_compatibility_applied"])
            self.assertEqual(report["legacy_missing_contract_columns"], [])

    def test_legacy_incomplete_package_may_omit_later_contract_columns(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            row = final_row(
                acceptance_status="machine_gated",
                final_accepted=False,
                contract_version="legacy_v6",
                contract_complete=False,
                contract_missing_fields=(
                    "retrieval_lineage,audio_fingerprint,resolved_audio,channels,"
                    "quality_contract,human_review"
                ),
            )
            for column in ("channels", "retrieval_id", "review_status"):
                row.pop(column)
            segments, speakers, policy = self.write_package(
                root,
                [row],
                [
                    {
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "final_accepted_hours": 0.0,
                        "final_accepted_segments": 0,
                    }
                ],
            )

            report = auditor.audit(segments, speakers, policy, batch_size=1)

            self.assertTrue(report["ready_for_counting"])
            self.assertEqual(report["final_accepted_rows"], 0)
            self.assertTrue(report["legacy_schema_compatibility_applied"])
            self.assertEqual(
                report["legacy_missing_contract_columns"],
                ["channels", "retrieval_id", "review_status"],
            )

    def test_final_row_cannot_use_legacy_schema_compatibility(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            row = final_row()
            row.pop("channels")
            segments, speakers, policy = self.write_package(
                root,
                [row],
                [
                    {
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "final_accepted_hours": 5.0 / 3600.0,
                        "final_accepted_segments": 1,
                    }
                ],
            )

            with self.assertRaisesRegex(
                ValueError,
                "has final or contract-complete rows but is missing contract columns",
            ):
                auditor.audit(segments, speakers, policy, batch_size=1)

    def test_final_row_above_music_threshold_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, speakers, policy = self.write_package(
                root,
                [final_row(quality_music_score=0.5)],
                [
                    {
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "final_accepted_hours": 5.0 / 3600.0,
                        "final_accepted_segments": 1,
                    }
                ],
            )
            report = auditor.audit(segments, speakers, policy, batch_size=1)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["invalid_complete_contract"], 1)

    def test_duplicate_final_fingerprint_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, speakers, policy = self.write_package(
                root,
                [final_row(), final_row(id="segment-2", video_id="public:segment-2")],
                [
                    {
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "final_accepted_hours": 10.0 / 3600.0,
                        "final_accepted_segments": 2,
                    }
                ],
            )
            report = auditor.audit(segments, speakers, policy)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["invalid_complete_contract"], 1)

    def test_prior_accepted_fingerprint_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, speakers, policy = self.write_package(
                root,
                [final_row()],
                [
                    {
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "final_accepted_hours": 5.0 / 3600.0,
                        "final_accepted_segments": 1,
                    }
                ],
            )
            reference = root / "prior_fingerprints.jsonl"
            reference.write_text(
                json.dumps({"audio_fingerprint": "sha256:segment-1"}) + "\n",
                encoding="utf-8",
            )
            report = auditor.audit(
                segments,
                speakers,
                policy,
                reference_fingerprint_paths=[reference],
            )
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["reference_audio_fingerprints"], 1)
            self.assertEqual(report["issue_counts"]["invalid_complete_contract"], 1)

    def test_missing_speaker_and_accounting_mismatch_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, speakers, policy = self.write_package(
                root,
                [final_row()],
                [
                    {
                        "speaker_global_id": "different-speaker",
                        "gender": None,
                        "final_accepted_hours": 1.0,
                        "final_accepted_segments": 1,
                    }
                ],
            )
            report = auditor.audit(segments, speakers, policy)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["unresolved_final_speaker_id"], 1)
            self.assertEqual(report["issue_counts"]["speaker_hours_mismatch"], 1)
            self.assertEqual(report["issue_counts"]["speaker_segments_mismatch"], 1)


if __name__ == "__main__":
    unittest.main()
