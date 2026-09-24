from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_emotion_asr_inventory.py"
)
SPEC = importlib.util.spec_from_file_location("audit_emotion_asr_inventory", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {SCRIPT}")
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
FROZEN_MANIFEST = (
    REPOSITORY_ROOT
    / "audio_cleaning"
    / "sources"
    / "nepali_emotion_asr_frozen_v6_manifest_v1.json"
)
PARENT_POLICY = (
    REPOSITORY_ROOT / "audio_cleaning" / "sources" / "queryable_source_policy_v7.json"
)
ASR_POLICY = (
    REPOSITORY_ROOT
    / "audio_cleaning"
    / "sources"
    / "nepali_emotion_asr_source_policy_v1.json"
)


CAPABILITY_FIELDS = [
    "training_permitted_research",
    "training_permitted_production",
    "emotion_processing_permitted",
    "model_distribution_permitted",
    "data_redistribution_permitted",
]
POLICY_MAPPING_RULES = {
    "redistributable": {
        "program_rights_tier": "redistributable",
        "training_permitted_research": True,
        "training_permitted_production": True,
        "emotion_processing_permitted": False,
        "model_distribution_permitted": False,
        "data_redistribution_permitted": True,
        "rule": "test redistributable mapping",
    },
    "research_only": {
        "program_rights_tier": "research_only",
        "training_permitted_research": True,
        "training_permitted_production": False,
        "emotion_processing_permitted": False,
        "model_distribution_permitted": False,
        "data_redistribution_permitted": False,
        "rule": "test research mapping",
    },
    "permission_required": {
        "program_rights_tier": "excluded",
        "training_permitted_research": False,
        "training_permitted_production": False,
        "emotion_processing_permitted": False,
        "model_distribution_permitted": False,
        "data_redistribution_permitted": False,
        "rule": "test blocked mapping",
    },
    "unknown_do_not_train": {
        "program_rights_tier": "excluded",
        "training_permitted_research": False,
        "training_permitted_production": False,
        "emotion_processing_permitted": False,
        "model_distribution_permitted": False,
        "data_redistribution_permitted": False,
        "rule": "test excluded mapping",
    },
}
POLICY_GLOBAL_RULES = {
    "public_availability_is_permission": False,
    "missing_source_is_excluded": True,
    "missing_capability_is_false": True,
    "parent_hash_mismatch_is_fatal": True,
    "emotion_processing_requires_explicit_source_evidence": True,
    "model_distribution_requires_explicit_review": True,
    "publication_requires_program_tier": "redistributable",
    "publication_requires_data_redistribution_permitted": True,
}


def write_policy(root: Path) -> tuple[Path, Path]:
    parent = root / "parent-policy.json"
    overlay = root / "asr-policy.json"
    parent.write_text(
        json.dumps(
            {
                "version": "parent-v1",
                "sources": {
                    "openslr54": {
                        "rights_status": "redistributable",
                        "license": "CC-BY-SA-4.0",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    overlay.write_text(
        json.dumps(
            {
                "version": "nepali_emotion_asr_source_policy_v1",
                "parent_policy": {
                    "path": str(parent),
                    "version": "parent-v1",
                    "sha256": auditor.sha256_file(parent),
                },
                "policy_mode": "fail_closed",
                "capability_fields": CAPABILITY_FIELDS,
                "mapping_rules": POLICY_MAPPING_RULES,
                "global_rules": POLICY_GLOBAL_RULES,
                "sources": {
                    "openslr54": {
                        "source_rights_status": "redistributable",
                        "program_rights_tier": "redistributable",
                        "training_permitted_research": True,
                        "training_permitted_production": True,
                        "emotion_processing_permitted": False,
                        "model_distribution_permitted": False,
                        "data_redistribution_permitted": True,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    return parent, overlay


def write_parquets(root: Path) -> tuple[Path, Path]:
    segments = root / "segments.parquet"
    speakers = root / "speakers.parquet"
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "id": "segment-1",
                    "source": "openslr54",
                    "text": "नमस्ते",
                    "duration_sec": 1_800.0,
                    "speaker_global_id": "speaker-1",
                    "tier": "clean_tts",
                    "acceptance_status": "final_accepted",
                },
                {
                    "id": "segment-2",
                    "source": "openslr54",
                    "text": "नेपाल",
                    "duration_sec": 1_800.0,
                    "speaker_global_id": None,
                    "tier": "asr",
                    "acceptance_status": "asr_only",
                },
            ]
        ),
        segments,
    )
    pq.write_table(
        pa.Table.from_pylist(
            [
                {"speaker_global_id": "speaker-1"},
                {"speaker_global_id": "speaker-2"},
            ]
        ),
        speakers,
    )
    return segments, speakers


class EmotionAsrInventoryAuditorTests(unittest.TestCase):
    def test_repository_frozen_manifest_pins_data_policy_and_implementation(self):
        manifest, digest = auditor.validate_frozen_manifest(
            FROZEN_MANIFEST,
            auditor.sha256_file(FROZEN_MANIFEST),
            auditor.FROZEN_V6_SEGMENTS_SHA256,
            auditor.FROZEN_V6_SPEAKERS_SHA256,
            PARENT_POLICY,
            ASR_POLICY,
        )
        self.assertEqual(
            manifest["version"], "nepali_emotion_asr_frozen_v6_manifest_v1"
        )
        self.assertEqual(len(digest), 64)

    def test_streaming_audit_reports_inventory_without_tts_acceptance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent, overlay = write_policy(root)
            segments, speakers = write_parquets(root)
            policies, overlay_value = auditor.validate_policy_overlay(parent, overlay)
            segment_summary = auditor.audit_segments(segments, policies, batch_size=1)
            speaker_summary = auditor.audit_speakers(speakers, batch_size=1)
            receipt = auditor.build_receipt(
                segments,
                speakers,
                auditor.sha256_file(segments),
                auditor.sha256_file(speakers),
                parent,
                overlay,
                segment_summary,
                speaker_summary,
                overlay_value,
                "none",
                None,
            )
            self.assertEqual(receipt["status"], "self_consistent_inventory_scan")
            self.assertEqual(receipt["inventory_rows"], 2)
            self.assertEqual(receipt["raw_segment_duration_sum_hours"], 1.0)
            self.assertIsNone(receipt["hour_ledgers"]["inventory_hours"])
            self.assertEqual(receipt["hour_ledgers"]["asr_eligible_hours"], 0.0)
            self.assertFalse(receipt["validations"]["pinned_data_hashes"])
            self.assertEqual(
                receipt["speaker_integrity"],
                {
                    "segment_distinct_speaker_ids": 1,
                    "speaker_index_rows": 2,
                    "segment_speaker_ids_resolved_in_index": 1,
                    "segment_speaker_ids_unresolved": 0,
                    "speaker_index_ids_unreferenced_by_segments": 1,
                    "segment_rows_without_speaker_id": 1,
                },
            )
            self.assertEqual(
                receipt["asr_acceptance_status"],
                "pending_audio_transcript_rights_reaudit",
            )
            self.assertEqual(
                receipt["legacy_tts_semantic_columns_ignored"],
                ["acceptance_status", "tier"],
            )

    def test_duplicate_segment_id_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent, overlay = write_policy(root)
            segments = root / "segments.parquet"
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "id": "duplicate",
                            "source": "openslr54",
                            "text": "एक",
                            "duration_sec": 1.0,
                            "speaker_global_id": None,
                        },
                        {
                            "id": "duplicate",
                            "source": "openslr54",
                            "text": "दुई",
                            "duration_sec": 1.0,
                            "speaker_global_id": None,
                        },
                    ]
                ),
                segments,
            )
            policies, _ = auditor.validate_policy_overlay(parent, overlay)
            with self.assertRaisesRegex(ValueError, "duplicate segment ID"):
                auditor.audit_segments(segments, policies, batch_size=10)

    def test_source_without_policy_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent, overlay = write_policy(root)
            segments = root / "segments.parquet"
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "id": "unknown-1",
                            "source": "unknown-source",
                            "text": "पाठ",
                            "duration_sec": 1.0,
                            "speaker_global_id": None,
                        }
                    ]
                ),
                segments,
            )
            policies, _ = auditor.validate_policy_overlay(parent, overlay)
            with self.assertRaisesRegex(ValueError, "no ASR source policy"):
                auditor.audit_segments(segments, policies, batch_size=10)

    def test_blank_transcript_is_reported_and_frozen_baseline_rejects_it(self):
        summary = {
            "rows": auditor.FROZEN_V6_ROWS,
            "unique_ids": auditor.FROZEN_V6_ROWS,
            "segment_duration_sum_hours": auditor.FROZEN_V6_SEGMENT_DURATION_SUM_HOURS,
            "sources": len(auditor.FROZEN_V6_BY_SOURCE),
            "blank_text_rows": 1,
            "by_source": {
                source: {
                    "rows": row["rows"],
                    "segment_duration_sum_hours": row["hours"],
                    "source_rights_status": "redistributable",
                    "program_rights_tier": "redistributable",
                }
                for source, row in auditor.FROZEN_V6_BY_SOURCE.items()
            },
        }
        speakers = {
            "rows": auditor.FROZEN_V6_SPEAKERS,
            "unique_ids": auditor.FROZEN_V6_SPEAKERS,
        }
        parent_rights = [
            {
                "source_rights_status": status,
                "rows": value["rows"],
                "segment_duration_sum_hours": value["hours"],
            }
            for status, value in auditor.FROZEN_V6_BY_PARENT_RIGHTS.items()
        ]
        speaker_integrity = {
            "segment_distinct_speaker_ids": auditor.FROZEN_V6_SEGMENT_SPEAKER_IDS,
            "speaker_index_rows": auditor.FROZEN_V6_SPEAKERS,
            "segment_speaker_ids_resolved_in_index": auditor.FROZEN_V6_RESOLVED_SEGMENT_SPEAKER_IDS,
            "segment_speaker_ids_unresolved": auditor.FROZEN_V6_UNRESOLVED_SEGMENT_SPEAKER_IDS,
            "speaker_index_ids_unreferenced_by_segments": auditor.FROZEN_V6_ORPHAN_SPEAKER_INDEX_IDS,
            "segment_rows_without_speaker_id": auditor.FROZEN_V6_NULL_SPEAKER_ROWS,
        }
        with self.assertRaisesRegex(ValueError, "blank transcript rows"):
            auditor.verify_frozen_v6(
                summary, speakers, speaker_integrity, parent_rights
            )

    def test_frozen_baseline_rejects_wrong_hours(self):
        summary = {
            "rows": auditor.FROZEN_V6_ROWS,
            "unique_ids": auditor.FROZEN_V6_ROWS,
            "segment_duration_sum_hours": auditor.FROZEN_V6_SEGMENT_DURATION_SUM_HOURS
            + 1.0,
            "sources": len(auditor.FROZEN_V6_BY_SOURCE),
            "blank_text_rows": 0,
            "by_source": {},
        }
        speakers = {
            "rows": auditor.FROZEN_V6_SPEAKERS,
            "unique_ids": auditor.FROZEN_V6_SPEAKERS,
        }
        with self.assertRaisesRegex(ValueError, "segment-duration sum hours mismatch"):
            auditor.verify_frozen_v6(summary, speakers, {}, [])

    def test_cli_writes_pinned_receipt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent, overlay = write_policy(root)
            segments, speakers = write_parquets(root)
            output = root / "receipt.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--segments",
                    str(segments),
                    "--segments-sha256",
                    auditor.sha256_file(segments),
                    "--speakers",
                    str(speakers),
                    "--speakers-sha256",
                    auditor.sha256_file(speakers),
                    "--parent-source-policy",
                    str(parent),
                    "--source-policy",
                    str(overlay),
                    "--baseline",
                    "none",
                    "--batch-size",
                    "1",
                    "--output",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            receipt = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "self_consistent_inventory_scan")
            self.assertEqual(receipt["raw_segment_duration_sum_hours"], 1.0)
            self.assertIsNone(receipt["hour_ledgers"]["inventory_hours"])
            self.assertIn("self_consistent_inventory_scan", completed.stdout)

    def test_cli_rejects_wrong_input_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent, overlay = write_policy(root)
            segments, speakers = write_parquets(root)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--segments",
                    str(segments),
                    "--segments-sha256",
                    "0" * 64,
                    "--speakers",
                    str(speakers),
                    "--speakers-sha256",
                    auditor.sha256_file(speakers),
                    "--parent-source-policy",
                    str(parent),
                    "--source-policy",
                    str(overlay),
                    "--baseline",
                    "none",
                    "--output",
                    str(root / "receipt.json"),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("SHA-256 mismatch", completed.stderr)


if __name__ == "__main__":
    unittest.main()
