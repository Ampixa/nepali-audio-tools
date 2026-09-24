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


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "publish_queryable_corpus.py"
SOURCE_POLICY_V2 = Path(__file__).resolve().parents[1] / "sources" / "queryable_source_policy_v2.json"
SOURCE_POLICY_V3 = Path(__file__).resolve().parents[1] / "sources" / "queryable_source_policy_v3.json"
SOURCE_POLICY_V4 = Path(__file__).resolve().parents[1] / "sources" / "queryable_source_policy_v4.json"
SOURCE_POLICY_V5 = Path(__file__).resolve().parents[1] / "sources" / "queryable_source_policy_v5.json"
SOURCE_POLICY_V6 = Path(__file__).resolve().parents[1] / "sources" / "queryable_source_policy_v6.json"
SOURCE_POLICY_V7 = Path(__file__).resolve().parents[1] / "sources" / "queryable_source_policy_v7.json"
SPEC = importlib.util.spec_from_file_location("publish_queryable_corpus", SCRIPT)
publisher = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(publisher)


POLICIES = {
    "youtube": {
        "license": None,
        "rights_status": "permission_required",
        "rights_evidence_url": None,
        "source_url": None,
    },
    "openslr54": {
        "license": "CC-BY-SA-4.0",
        "rights_status": "redistributable",
        "rights_evidence_url": "https://openslr.org/54/",
        "source_url": "https://openslr.org/54/",
    },
}


def addition(**overrides):
    row = {
        "id": "new1",
        "source": "openslr54",
        "tier": "clean_tts",
        "who_quality": "upstream-id",
        "audio_available": True,
        "audio_ref": "new/audio",
        "text": "text",
        "duration_sec": 5.0,
        "speaker_global_id": "spk",
        "gender": "F",
        "genre": "read_speech",
        "music_score": 0.0,
        "music_heavy": False,
        "snr_proxy_db": 25.0,
        "cleanliness": "clean",
        "source_url": "https://openslr.org/54/",
        "channel_id": "public:openslr54",
        "video_id": "public:new1",
        "retrieval_id": "test:openslr54:new1",
        "retrieved_at": "2026-07-15T00:00:00Z",
        "transcript_source": "upstream",
        "transcript_language": "ne",
        "transcript_status": "source_verified",
        "speaker_identity_quality": "upstream_id",
        "audio_resolved_available": True,
        "audio_resolved_ref": "new/audio",
        "sample_rate": 16000,
        "channels": 1,
        "audio_fingerprint": "sha256:new1",
        "license": "CC-BY-SA-4.0",
        "rights_status": "redistributable",
        "rights_evidence_url": "https://openslr.org/54/",
        "quality_cleanliness": "clean",
        "quality_snr_proxy_db": 25.0,
        "quality_music_score": 0.0,
        "noise_score": 0.0,
        "clipping_fraction": 0.0,
        "silence_fraction": 0.01,
        "pipeline_version": "test",
        "source_manifest_revision": "sha256:test",
        "review_status": "human_pass",
        "acceptance_status": "final_accepted",
    }
    row.update(overrides)
    return row


def base_segments():
    row = addition(id="base1")
    return pa.Table.from_pylist(
        [
            {
                key: row[key]
                for key in (
                    "id",
                    "source",
                    "tier",
                    "who_quality",
                    "audio_available",
                    "audio_ref",
                    "text",
                    "duration_sec",
                    "speaker_global_id",
                    "gender",
                    "genre",
                    "music_score",
                    "music_heavy",
                    "snr_proxy_db",
                    "cleanliness",
                )
            }
        ]
    )


def enrichment(**overrides):
    source = addition(id="base1")
    row = {key: source[key] for key in publisher.ENRICHMENT_REQUIRED_KEYS}
    row.update(overrides)
    return row


class PublisherTests(unittest.TestCase):
    def test_source_policy_v7_blocks_new_procurement_leads(self):
        policies, version, digest = publisher.read_policy(SOURCE_POLICY_V7)
        self.assertEqual(version, "queryable_source_policy_v7")
        self.assertEqual(len(digest), 64)
        self.assertEqual(
            {
                source: policies[source]["rights_status"]
                for source in (
                    "defined_ai_nepali_call_center",
                    "ldcil_nepali_sentence_aligned",
                    "pangeanic_nepali_multilingual_speech",
                )
            },
            {
                "defined_ai_nepali_call_center": "permission_required",
                "ldcil_nepali_sentence_aligned": "permission_required",
                "pangeanic_nepali_multilingual_speech": "permission_required",
            },
        )
        self.assertIn(
            "recognizable contributor TTS voices",
            policies["defined_ai_nepali_call_center"]["policy_note"],
        )

    def test_source_policy_v6_blocks_unresolved_large_leads(self):
        policies, version, digest = publisher.read_policy(SOURCE_POLICY_V6)
        self.assertEqual(version, "queryable_source_policy_v6")
        self.assertEqual(len(digest), 64)
        self.assertEqual(
            {
                source: policies[source]["rights_status"]
                for source in (
                    "aadarsh17_nepali_asr_public",
                    "commissioned_nepali_recordings",
                    "infobay_call_center_full",
                    "voidash_nepali_speech_corpus_v4",
                )
            },
            {
                "aadarsh17_nepali_asr_public": "unknown_do_not_train",
                "commissioned_nepali_recordings": "permission_required",
                "infobay_call_center_full": "permission_required",
                "voidash_nepali_speech_corpus_v4": "unknown_do_not_train",
            },
        )

    def test_source_policy_v5_adds_revision_pinned_rasa(self):
        policies, version, digest = publisher.read_policy(SOURCE_POLICY_V5)
        self.assertEqual(version, "queryable_source_policy_v5")
        self.assertEqual(len(digest), 64)
        self.assertEqual(policies["rasa_nepali"]["license"], "CC-BY-4.0")
        self.assertEqual(
            policies["rasa_nepali"]["rights_status"], "redistributable"
        )
        self.assertEqual(
            policies["rasa_nepali"]["access_status"],
            "authorized_local_orchestration_host_only",
        )
        self.assertIn(
            "632f55c7ac590219d41cd7adffce5b440e4604f5",
            policies["rasa_nepali"]["rights_evidence_url"],
        )

    def test_source_policy_v4_closes_common_voice_redistribution(self):
        policies, version, digest = publisher.read_policy(SOURCE_POLICY_V4)
        self.assertEqual(version, "queryable_source_policy_v4")
        self.assertEqual(len(digest), 64)
        self.assertEqual(policies["common_voice_ne_np"]["license"], "CC0-1.0")
        self.assertEqual(
            policies["common_voice_ne_np"]["rights_status"], "research_only"
        )
        self.assertFalse(
            policies["common_voice_ne_np"]["archive_redistribution_permitted"]
        )
        self.assertFalse(
            policies["common_voice_ne_np"]["speaker_reidentification_permitted"]
        )

    def test_source_policy_v3_adds_canonical_rights_defined_sources(self):
        policies, version, digest = publisher.read_policy(SOURCE_POLICY_V3)
        self.assertEqual(version, "queryable_source_policy_v3")
        self.assertEqual(len(digest), 64)
        self.assertEqual(
            {
                source: (policies[source]["license"], policies[source]["rights_status"])
                for source in ("common_voice_ne_np", "google_fleurs_ne_np", "openslr143")
            },
            {
                "common_voice_ne_np": ("CC0-1.0", "redistributable"),
                "google_fleurs_ne_np": ("CC-BY-4.0", "redistributable"),
                "openslr143": ("CC-BY-NC-SA-4.0", "research_only"),
            },
        )

    def test_source_policy_v2_adds_authoritative_openslr43(self):
        policies, version, digest = publisher.read_policy(SOURCE_POLICY_V2)
        self.assertEqual(version, "queryable_source_policy_v2")
        self.assertEqual(len(digest), 64)
        self.assertEqual(
            policies["openslr43"],
            {
                "license": "CC-BY-SA-4.0",
                "rights_evidence_url": "https://www.openslr.org/43/",
                "rights_status": "redistributable",
                "source_url": "https://www.openslr.org/43/",
            },
        )

    def test_legacy_contract_preserves_base_columns(self):
        base = pa.Table.from_pylist(
            [
                {
                    "id": "a",
                    "source": "youtube",
                    "tier": "clean_tts",
                    "who_quality": "real-clustered",
                    "audio_available": True,
                    "audio_ref": "clean_tts_v1",
                    "text": "x",
                    "duration_sec": 3.0,
                    "speaker_global_id": "s1",
                    "gender": "F",
                    "genre": "story",
                    "music_score": 0.0,
                    "music_heavy": False,
                    "snr_proxy_db": 20.0,
                    "cleanliness": "clean",
                }
            ]
        )
        output = publisher.append_legacy_contract(
            base, POLICIES, "base-sha", "policy-sha", "2026-07-15T00:00:00Z"
        )
        self.assertTrue(output.select(base.column_names).equals(base))
        self.assertEqual(output["rights_status"].to_pylist(), ["permission_required"])
        self.assertEqual(output["acceptance_status"].to_pylist(), ["machine_gated"])
        self.assertEqual(output["contract_complete"].to_pylist(), [False])
        self.assertEqual(output["review_status"].to_pylist(), ["not_reviewed"])
        self.assertEqual(output["channels"].to_pylist(), [None])

    def test_valid_final_addition_passes(self):
        publisher.validate_additions([addition()], POLICIES, {"base1"}, set())

    def test_final_addition_requires_clean_quality_status(self):
        with self.assertRaisesRegex(ValueError, "disallowed quality cleanliness"):
            publisher.validate_additions(
                [addition(quality_cleanliness="needs_review")], POLICIES, set(), set()
            )

    def test_final_addition_rejects_low_snr(self):
        with self.assertRaisesRegex(ValueError, "minimum SNR proxy"):
            publisher.validate_additions(
                [addition(quality_snr_proxy_db=9.99)], POLICIES, set(), set()
            )

    def test_final_addition_rejects_music_threshold(self):
        with self.assertRaisesRegex(ValueError, "music-score ceiling"):
            publisher.validate_additions(
                [addition(quality_music_score=0.5)], POLICIES, set(), set()
            )

    def test_final_addition_rejects_noise_threshold(self):
        with self.assertRaisesRegex(ValueError, "noise-score ceiling"):
            publisher.validate_additions(
                [addition(noise_score=0.5)], POLICIES, set(), set()
            )

    def test_final_addition_rejects_clipping_threshold(self):
        with self.assertRaisesRegex(ValueError, "clipping ceiling"):
            publisher.validate_additions(
                [addition(clipping_fraction=0.001001)], POLICIES, set(), set()
            )

    def test_final_addition_rejects_silence_threshold(self):
        with self.assertRaisesRegex(ValueError, "silence ceiling"):
            publisher.validate_additions(
                [addition(silence_fraction=0.600001)], POLICIES, set(), set()
            )

    def test_final_quality_inclusive_boundaries_pass(self):
        publisher.validate_additions(
            [
                addition(
                    quality_snr_proxy_db=10.0,
                    quality_music_score=0.499999,
                    noise_score=0.499999,
                    clipping_fraction=0.001,
                    silence_fraction=0.60,
                )
            ],
            POLICIES,
            set(),
            set(),
        )

    def test_final_addition_requires_human_pass_review(self):
        with self.assertRaisesRegex(ValueError, "lacks human_pass"):
            publisher.validate_additions(
                [addition(review_status="not_reviewed")], POLICIES, set(), set()
            )

    def test_resolved_audio_requires_channel_count(self):
        with self.assertRaisesRegex(ValueError, "invalid channels"):
            publisher.validate_additions(
                [addition(channels=0)], POLICIES, set(), set()
            )

    def test_id_collision_fails(self):
        with self.assertRaisesRegex(ValueError, "collision"):
            publisher.validate_additions([addition(id="base1")], POLICIES, {"base1"}, set())

    def test_blocked_final_rights_fail(self):
        row = addition(
            id="yt1",
            source="youtube",
            rights_status="permission_required",
            license=None,
            rights_evidence_url=None,
        )
        with self.assertRaisesRegex(ValueError, "blocked rights"):
            publisher.validate_additions([row], POLICIES, set(), set())

    def test_duplicate_final_audio_fingerprint_fails(self):
        with self.assertRaisesRegex(ValueError, "duplicate audio fingerprint"):
            publisher.validate_additions(
                [addition()], POLICIES, set(), {"sha256:new1"}
            )

    def test_enrichment_promotes_existing_row_without_changing_base_payload(self):
        base = base_segments()
        used_fingerprints: set[str] = set()
        rows = publisher.validate_enrichments(
            [enrichment()], base, POLICIES, used_fingerprints
        )
        segments = publisher.append_legacy_contract(
            base, POLICIES, "base-sha", "policy-sha", "2026-07-15T00:00:00Z"
        )
        output = publisher.apply_enrichments(
            segments, rows, "policy-sha", "2026-07-15T00:00:00Z"
        )
        self.assertTrue(output.select(base.column_names).equals(base))
        self.assertEqual(output["acceptance_status"].to_pylist(), ["final_accepted"])
        self.assertEqual(output["final_accepted"].to_pylist(), [True])
        self.assertEqual(output["contract_complete"].to_pylist(), [True])
        self.assertEqual(used_fingerprints, {"sha256:new1"})

    def test_enrichment_can_resolve_external_audio_without_rewriting_v6(self):
        base = base_segments()
        audio_available_index = base.schema.get_field_index("audio_available")
        base = base.set_column(audio_available_index, "audio_available", pa.array([False]))
        rows = publisher.validate_enrichments([enrichment()], base, POLICIES, set())
        output = publisher.apply_enrichments(
            publisher.append_legacy_contract(
                base, POLICIES, "base-sha", "policy-sha", "2026-07-15T00:00:00Z"
            ),
            rows,
            "policy-sha",
            "2026-07-15T00:00:00Z",
        )
        self.assertEqual(output["audio_available"].to_pylist(), [False])
        self.assertEqual(output["audio_resolved_available"].to_pylist(), [True])
        self.assertEqual(output["final_accepted"].to_pylist(), [True])

    def test_enrichment_cannot_change_frozen_base_field(self):
        with self.assertRaisesRegex(ValueError, "frozen base field text"):
            publisher.validate_enrichments(
                [enrichment(text="changed")], base_segments(), POLICIES, set()
            )

    def test_enrichment_id_must_exist(self):
        with self.assertRaisesRegex(ValueError, "absent from base"):
            publisher.validate_enrichments(
                [enrichment(id="missing")], base_segments(), POLICIES, set()
            )

    def test_fingerprint_is_unique_across_enrichments_and_additions(self):
        used_fingerprints: set[str] = set()
        publisher.validate_enrichments(
            [enrichment()], base_segments(), POLICIES, used_fingerprints
        )
        with self.assertRaisesRegex(ValueError, "duplicate audio fingerprint"):
            publisher.validate_additions(
                [addition(id="new2")], POLICIES, {"base1"}, used_fingerprints
            )

    def test_contract_requires_channel_and_video_identifiers(self):
        with self.assertRaisesRegex(ValueError, "empty channel_id"):
            publisher.validate_additions(
                [addition(channel_id="")], POLICIES, set(), set()
            )

    def test_addition_audio_resolution_must_match_payload(self):
        with self.assertRaisesRegex(ValueError, "inconsistent audio availability"):
            publisher.validate_additions(
                [addition(audio_available=False)], POLICIES, set(), set()
            )

    def test_speaker_index_tracks_final_accepted_hours_separately(self):
        base = base_segments()
        rows = publisher.validate_enrichments([enrichment()], base, POLICIES, set())
        segments = publisher.apply_enrichments(
            publisher.append_legacy_contract(
                base, POLICIES, "base-sha", "policy-sha", "2026-07-15T00:00:00Z"
            ),
            rows,
            "policy-sha",
            "2026-07-15T00:00:00Z",
        )
        speakers = pa.Table.from_pylist(
            [
                {
                    "speaker_global_id": "spk",
                    "tier": "clean_tts",
                    "source": "openslr54",
                    "who_quality": "upstream-id",
                    "gender": "F",
                    "total_hours": 12.0,
                    "n_segs": 100,
                    "genre": "read_speech",
                }
            ]
        )
        output = publisher.append_final_speaker_accounting(speakers, segments)
        self.assertEqual(output["total_hours"].to_pylist(), [12.0])
        self.assertAlmostEqual(output["final_accepted_hours"][0].as_py(), 5.0 / 3600.0)
        self.assertEqual(output["final_accepted_segments"].to_pylist(), [1])

    def test_final_speaker_must_exist_in_speaker_index(self):
        base = base_segments()
        rows = publisher.validate_enrichments([enrichment()], base, POLICIES, set())
        segments = publisher.apply_enrichments(
            publisher.append_legacy_contract(
                base, POLICIES, "base-sha", "policy-sha", "2026-07-15T00:00:00Z"
            ),
            rows,
            "policy-sha",
            "2026-07-15T00:00:00Z",
        )
        speakers = pa.Table.from_pylist(
            [
                {
                    "speaker_global_id": "different-speaker",
                    "tier": "clean_tts",
                    "source": "openslr54",
                    "who_quality": "upstream-id",
                    "gender": None,
                    "total_hours": 1.0,
                    "n_segs": 1,
                    "genre": "read_speech",
                }
            ]
        )
        with self.assertRaisesRegex(ValueError, "absent from the speaker index"):
            publisher.append_final_speaker_accounting(speakers, segments)

    def test_speaker_update_preserves_base_order(self):
        speakers = pa.Table.from_pylist(
            [
                {
                    "speaker_global_id": "z",
                    "tier": "clean_tts",
                    "source": "openslr54",
                    "who_quality": "upstream-id",
                    "gender": None,
                    "total_hours": 1.0,
                    "n_segs": 1,
                    "genre": "read_speech",
                },
                {
                    "speaker_global_id": "a",
                    "tier": "clean_tts",
                    "source": "openslr54",
                    "who_quality": "upstream-id",
                    "gender": "F",
                    "total_hours": 2.0,
                    "n_segs": 2,
                    "genre": "read_speech",
                },
            ]
        )
        self.assertTrue(publisher.update_speakers(speakers, []).equals(speakers))

    def test_speaker_depth_summary_includes_50_hour_targets(self):
        rows = [
            {"gender": "F", "final_accepted_hours": 50.0, "total_hours": 60.0},
            {"gender": "F", "final_accepted_hours": 20.0, "total_hours": 40.0},
            {"gender": "M", "final_accepted_hours": 10.0, "total_hours": 55.0},
            {"gender": "F", "final_accepted_hours": 9.9, "total_hours": 9.9},
        ]
        final = publisher.speaker_depth_summary(rows, "final_accepted_hours")
        self.assertEqual(final["speakers_ge_10h"], 3)
        self.assertEqual(final["speakers_ge_20h"], 2)
        self.assertEqual(final["speakers_ge_50h"], 1)
        self.assertEqual(final["female_speakers_ge_10h"], 2)
        self.assertEqual(final["female_speakers_ge_20h"], 2)
        self.assertEqual(final["female_speakers_ge_50h"], 1)

        all_corpus = publisher.speaker_depth_summary(rows, "total_hours", "all_corpus_")
        self.assertEqual(all_corpus["all_corpus_speakers_ge_50h"], 2)
        self.assertEqual(all_corpus["all_corpus_female_speakers_ge_50h"], 1)

    def test_enrichment_cli_end_to_end(self):
        base = base_segments()
        speakers = pa.Table.from_pylist(
            [
                {
                    "speaker_global_id": "spk",
                    "tier": "clean_tts",
                    "source": "openslr54",
                    "who_quality": "upstream-id",
                    "gender": "F",
                    "total_hours": 12.0,
                    "n_segs": 100,
                    "genre": "read_speech",
                }
            ]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            base_path = root / "base.parquet"
            speakers_path = root / "speakers.parquet"
            policy_path = root / "policy.json"
            enrichment_path = root / "enrichment.jsonl"
            out_segments = root / "out_segments.parquet"
            out_speakers = root / "out_speakers.parquet"
            summary_path = root / "summary.json"
            pq.write_table(base, base_path)
            pq.write_table(speakers, speakers_path)
            policy_path.write_text(
                json.dumps({"version": "test", "sources": POLICIES}), encoding="utf-8"
            )
            enrichment_path.write_text(
                json.dumps(enrichment()) + "\n", encoding="utf-8"
            )
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--base-segments",
                    str(base_path),
                    "--base-segments-sha256",
                    publisher.sha256_file(base_path),
                    "--base-speakers",
                    str(speakers_path),
                    "--base-speakers-sha256",
                    publisher.sha256_file(speakers_path),
                    "--source-policy",
                    str(policy_path),
                    "--enrichment",
                    str(enrichment_path),
                    "--out-segments",
                    str(out_segments),
                    "--out-speakers",
                    str(out_speakers),
                    "--summary",
                    str(summary_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            published_segments = pq.read_table(out_segments)
            published_speakers = pq.read_table(out_speakers)
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertTrue(published_segments.select(base.column_names).equals(base))
            self.assertTrue(published_speakers.select(speakers.column_names).equals(speakers))
            self.assertEqual(summary["enriched_rows"], 1)
            self.assertEqual(summary["contract_complete_rows"], 1)
            self.assertEqual(summary["speakers_ge_50h"], 0)
            self.assertEqual(summary["female_speakers_ge_50h"], 0)
            self.assertAlmostEqual(summary["final_accepted_hours"], round(5.0 / 3600.0, 6))
            self.assertAlmostEqual(
                published_speakers["final_accepted_hours"][0].as_py(), 5.0 / 3600.0
            )


if __name__ == "__main__":
    unittest.main()
