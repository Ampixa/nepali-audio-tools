from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError


MODULE = Path(__file__).resolve().parents[1] / "asr_contract.py"
SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "emotion_asr_segment_v1.schema.json"
PARENT_POLICY = (
    Path(__file__).resolve().parents[1] / "sources" / "queryable_source_policy_v7.json"
)
PROGRAM_POLICY = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "nepali_emotion_asr_source_policy_v1.json"
)
PROGRAM_CONFIG = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "nepali_emotion_asr_program_v1.json"
)
SPEC = importlib.util.spec_from_file_location("asr_contract", MODULE)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {MODULE}")
contract = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(contract)


def weak_abstention() -> dict:
    return {
        "status": "abstained",
        "model_revision": "emotion-model@abc",
        "calibration_revision": "ne-calibration-v1",
        "abstention_reason": "uncertainty_above_threshold",
    }


def weak_prediction() -> dict:
    probabilities = {category: 0.0 for category in contract.EMOTION_CATEGORIES}
    probabilities["neutral"] = 1.0
    return {
        "status": "complete",
        "categorical_probs": probabilities,
        "category_top": "neutral",
        "category_confidence": 1.0,
        "valence": 0.0,
        "arousal": 0.0,
        "dominance": 0.0,
        "vad_uncertainty": 0.1,
        "model_revision": "emotion-model@abc",
        "calibration_revision": "ne-calibration-v1",
    }


def gold_emotion() -> dict:
    return {
        "status": "adjudicated",
        "annotation_source": "human_adjudicated",
        "annotation_protocol_revision": "ne-emotion-protocol-v1",
        "annotators": [
            {"annotator_id": "a1"},
            {"annotator_id": "a2"},
            {"annotator_id": "a3"},
        ],
        "primary_category": "neutral",
        "valence": 0.0,
        "arousal": 0.0,
        "dominance": 0.0,
        "disagreement": 0.1,
    }


def segment_row(
    *,
    source_recording_id: str = "recording-1",
    channel_index: int = 0,
    start_sample: int = 0,
    end_sample: int = 3_600,
    sample_rate: int = 3_600,
    **overrides,
) -> dict:
    segment_id = contract.deterministic_segment_id(
        "openslr54",
        source_recording_id,
        channel_index,
        start_sample,
        end_sample,
    )
    row = {
        "schema_version": contract.SCHEMA_VERSION,
        "segment_id": segment_id,
        "id_version": contract.NEW_ID_VERSION,
        "source": "openslr54",
        "source_revision": "openslr54@v1",
        "source_recording_id": source_recording_id,
        "source_row_id": f"row-{start_sample}-{end_sample}-{channel_index}",
        "retrieval_id": "retrieval-v1",
        "channel_index": channel_index,
        "start_sample": start_sample,
        "end_sample": end_sample,
        "sample_rate": sample_rate,
        "duration_sec": (end_sample - start_sample) / sample_rate,
        "pipeline_version": "test-pipeline-v1",
        "audio_available": True,
        "audio_ref": "audio/recording-1.flac",
        "decode_status": "ok",
        "container_sha256": "a" * 64,
        "pcm_fingerprint": "pcm-sha256:" + "b" * 64,
        "channels": 1,
        "frames": end_sample - start_sample,
        "speech_fraction": 0.9,
        "silence_fraction": 0.1,
        "clipping_fraction": 0.0,
        "snr_proxy_db": 20.0,
        "music_score": 0.0,
        "noise_score": 0.1,
        "quality_band": "clean",
        "text_verbatim": "नमस्ते नेपाल",
        "text_normalized": "नमस्ते नेपाल",
        "normalization_version": "ne-text-v1",
        "transcript_source": "human_caption",
        "transcript_revision": "caption-v1",
        "transcript_tier": "silver_calibrated",
        "transcript_review_status": "machine_calibrated",
        "transcript_calibration_revision": "ne-asr-calibration-v1",
        "alignment_coverage": 0.98,
        "independent_asr_model_revision": "fastconformer@v1",
        "independent_asr_hypothesis": "नमस्ते नेपाल",
        "cer": 0.0,
        "wer": 0.0,
        "transcript_confidence": 0.95,
        "language_primary": "ne",
        "nepali_speech_fraction": 1.0,
        "language_gate_revision": "ne-language-gate-v1",
        "language_spans": [],
        "code_switch_languages": [],
        "speaker_global_id": None,
        "speaker_identity_quality": "upstream_id",
        "recording_group_id": source_recording_id,
        "series_or_channel_group_id": None,
        "split_component_id": f"component:{source_recording_id}",
        "split": "unassigned",
        "acceptance_status": "accepted_silver",
        "source_rights_status": "redistributable",
        "program_rights_tier": "redistributable",
        "rights_decision_revision": "test-policy-v1",
        "rights_evidence_url": "https://openslr.org/54/",
        "rights_evidence_sha256": "c" * 64,
        "rights_expiry": None,
        "withdrawal_process": None,
        "counting_recording_id": source_recording_id,
        "counting_representative_id": segment_id,
        "counting_mode": "channel",
        "duplicate_group_id": f"dup:{segment_id}",
        "duplicate_reason": "singleton",
        "duplicate_decision_revision": "dedupe-v1",
        "gate_results": {gate: True for gate in contract.ACCEPTANCE_GATE_NAMES},
        "acceptance_reasons": [],
        "publication_status": "not_published",
        "emotion_weak": {"status": "not_run"},
        "emotion_gold": {"status": "not_annotated"},
        "events": [],
    }
    row.update(overrides)
    return row


def policy_row(parent_status: str) -> dict:
    tier = contract.expected_program_tier(parent_status)
    if tier == "redistributable":
        capabilities = {
            "training_permitted_research": True,
            "training_permitted_production": True,
            "emotion_processing_permitted": False,
            "model_distribution_permitted": False,
            "data_redistribution_permitted": True,
        }
    elif tier == "research_only":
        capabilities = {
            "training_permitted_research": True,
            "training_permitted_production": False,
            "emotion_processing_permitted": False,
            "model_distribution_permitted": False,
            "data_redistribution_permitted": False,
        }
    else:
        capabilities = {field: False for field in contract.CAPABILITY_FIELDS}
    return {
        "source_rights_status": parent_status,
        "program_rights_tier": tier,
        **capabilities,
    }


def policy_mapping_rules() -> dict:
    return {
        status: {**policy_row(status), "rule": f"test mapping for {status}"}
        for status in contract.PARENT_RIGHTS_STATUSES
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


TEST_POLICY_REVISION = "test-policy-v1"
TEST_SOURCE_POLICY = {"openslr54": policy_row("redistributable")}
EMOTION_PERMITTED_POLICY = {
    "openslr54": {
        **TEST_SOURCE_POLICY["openslr54"],
        "emotion_processing_permitted": True,
    }
}


def validate_row(row: dict, source_policy: dict | None = None) -> None:
    contract.validate_segment_row(
        row,
        source_policy or TEST_SOURCE_POLICY,
        TEST_POLICY_REVISION,
    )


class AsrContractTests(unittest.TestCase):
    def test_schema_is_valid_json_with_expected_version(self):
        value = json.loads(SCHEMA.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(value)
        Draft202012Validator(value).validate(segment_row())
        self.assertEqual(value["properties"]["schema_version"]["const"], contract.SCHEMA_VERSION)
        self.assertIn("emotion_weak", value["properties"])
        self.assertIn("events", value["properties"])

    def test_program_config_matches_contract_taxonomy_and_gates(self):
        value = json.loads(PROGRAM_CONFIG.read_text(encoding="utf-8"))
        language_scope = value["objective"]["language_scope"]
        self.assertEqual(
            set(language_scope["language_primary_values"]),
            contract.LANGUAGE_PRIMARY_VALUES,
        )
        self.assertEqual(
            set(language_scope["code_switch_languages"]),
            contract.CODE_SWITCH_LANGUAGE_VALUES,
        )
        self.assertEqual(
            language_scope["minimum_nepali_speech_fraction"],
            contract.MIN_NEPALI_SPEECH_FRACTION,
        )
        self.assertEqual(
            value["acceptance"]["required_gates"],
            list(contract.ACCEPTANCE_GATE_NAMES),
        )
        self.assertEqual(value["targets"]["emotion_decision_coverage_hours"], 10_000)
        self.assertIsNone(value["targets"]["emotion_enriched_hours_minimum"])
        self.assertEqual(
            value["rights_policy"]["emotion_processing_enabled_source_count"], 0
        )

    def test_python_validator_enforces_schema_types_and_unknown_fields(self):
        schema_validator = Draft202012Validator(
            json.loads(SCHEMA.read_text(encoding="utf-8"))
        )
        extra = segment_row()
        extra["unexpected"] = True
        with self.assertRaises(ValidationError):
            schema_validator.validate(extra)
        with self.assertRaisesRegex(ValueError, "Additional properties"):
            validate_row(extra)

        wrong_type = segment_row(duration_sec="1.0")
        with self.assertRaises(ValidationError):
            schema_validator.validate(wrong_type)
        with self.assertRaisesRegex(ValueError, "not of type 'number'"):
            validate_row(wrong_type)

    def test_deterministic_id_ignores_transcript_and_changes_with_boundaries(self):
        original = contract.deterministic_segment_id("youtube", "video", 0, 0, 16_000)
        same_coordinates = contract.deterministic_segment_id("youtube", "video", 0, 0, 16_000)
        changed_boundary = contract.deterministic_segment_id("youtube", "video", 0, 0, 16_001)
        self.assertEqual(original, same_coordinates)
        self.assertNotEqual(original, changed_boundary)

    def test_valid_segment_passes(self):
        validate_row(segment_row())

    def test_accepted_segment_requires_every_gate(self):
        row = segment_row()
        row["gate_results"]["transcript_quality"] = False
        with self.assertRaisesRegex(ValueError, "gate transcript_quality failed"):
            validate_row(row)

    def test_ne_mixed_requires_language_and_nepali_dominance_evidence(self):
        with self.assertRaisesRegex(ValueError, "without a switched language"):
            validate_row(segment_row(language_primary="ne-mixed"))
        with self.assertRaisesRegex(ValueError, "not Nepali-centered"):
            validate_row(
                segment_row(
                    language_primary="ne-mixed",
                    code_switch_languages=["en"],
                    nepali_speech_fraction=0.49,
                )
            )
        validate_row(
            segment_row(
                language_primary="ne-mixed",
                code_switch_languages=["en"],
                nepali_speech_fraction=0.50,
            )
        )

    def test_code_switch_language_enum_excludes_nepali_and_uncertain(self):
        with self.assertRaisesRegex(ValueError, "is not one of"):
            validate_row(segment_row(code_switch_languages=["ne"]))

    def test_transcript_correction_does_not_change_id(self):
        row = segment_row()
        original_id = row["segment_id"]
        row["text_verbatim"] = "पहिलो पाठ"
        row["text_normalized"] = "पहिलो पाठ"
        row["text_verbatim"] = "सच्याइएको पाठ"
        self.assertEqual(row["segment_id"], original_id)
        validate_row(row)

    def test_boundary_change_requires_new_deterministic_id(self):
        row = segment_row()
        row["end_sample"] += 1
        row["duration_sec"] = (row["end_sample"] - row["start_sample"]) / row["sample_rate"]
        with self.assertRaisesRegex(ValueError, "deterministic source coordinates"):
            validate_row(row)

    def test_uncalibrated_machine_transcript_cannot_be_accepted(self):
        row = segment_row(transcript_tier="machine_unverified")
        with self.assertRaisesRegex(ValueError, "lacks a calibrated transcript"):
            validate_row(row)

    def test_excluded_rights_cannot_be_accepted(self):
        row = segment_row(
            source_rights_status="unknown_do_not_train",
            program_rights_tier="excluded",
        )
        with self.assertRaisesRegex(ValueError, "accepted with excluded rights"):
            validate_row(row, {"openslr54": policy_row("unknown_do_not_train")})

    def test_publication_requires_accepted_redistributable_row(self):
        validate_row(segment_row(publication_status="published_metadata"))
        with self.assertRaisesRegex(ValueError, "published without accepted redistributable"):
            validate_row(
                segment_row(
                    source_rights_status="research_only",
                    program_rights_tier="research_only",
                    publication_status="published_metadata",
                ),
                {"openslr54": policy_row("research_only")},
            )

    def test_affect_processing_requires_explicit_source_permission(self):
        row = segment_row(emotion_weak=weak_abstention())
        with self.assertRaisesRegex(ValueError, "affect processing forbidden"):
            validate_row(row)
        validate_row(row, EMOTION_PERMITTED_POLICY)
        self.assertTrue(contract.emotion_decision_complete(row))
        self.assertTrue(contract.emotion_abstained(row))
        self.assertFalse(contract.weak_enrichment_complete(row))
        ledgers = contract.compute_hour_ledgers([row], EMOTION_PERMITTED_POLICY)
        expected = round(1.0 / 3600.0, 6)
        self.assertEqual(ledgers["emotion_decision_coverage_hours"], expected)
        self.assertEqual(ledgers["emotion_enriched_hours"], 0.0)
        self.assertEqual(ledgers["emotion_abstained_hours"], expected)

    def test_legacy_machine_emotion_cannot_be_gold(self):
        value = {
            **gold_emotion(),
            "model_name": contract.LEGACY_INVALID_EMOTION_MODEL,
            "labels": sorted(contract.LEGACY_INVALID_EMOTION_LABELS),
        }
        with self.assertRaisesRegex(ValueError, "quarantined legacy model"):
            contract.validate_emotion_gold(value, "segment")

    def test_malformed_gold_labels_raise_contextual_value_error(self):
        value = {**gold_emotion(), "labels": 1}
        with self.assertRaisesRegex(ValueError, "labels must be a list of strings"):
            contract.validate_emotion_gold(value, "segment")

    def test_duplicate_gold_annotators_are_rejected(self):
        value = gold_emotion()
        value["annotators"] = [
            {"annotator_id": "same"},
            {"annotator_id": "same"},
        ]
        with self.assertRaisesRegex(ValueError, "duplicate annotator IDs"):
            contract.validate_emotion_gold(value, "segment")

    def test_event_must_stay_inside_segment(self):
        row = segment_row(
            events=[
                {
                    "event_id": "e1",
                    "type": "Laughter",
                    "start_sample": 0,
                    "end_sample": 3_601,
                    "confidence": 0.9,
                    "source": "human",
                    "model_revision": "human-v1",
                    "calibration_revision": "protocol-v1",
                    "adjudication_status": "adjudicated",
                }
            ]
        )
        with self.assertRaisesRegex(ValueError, "outside the segment"):
            validate_row(row)

    def test_interval_union_prevents_overlap_and_duplicate_inflation(self):
        first = segment_row(start_sample=0, end_sample=3_600)
        second = segment_row(start_sample=1_800, end_sample=5_400)
        duplicate = segment_row(source_recording_id="duplicate-copy")
        duplicate["counting_representative_id"] = first["segment_id"]
        ledgers = contract.compute_hour_ledgers(
            [first, second, duplicate], TEST_SOURCE_POLICY
        )
        self.assertAlmostEqual(ledgers["inventory_hours"], 1.5 / 3600.0, places=6)
        self.assertEqual(ledgers["inventory_hours"], ledgers["asr_eligible_hours"])

    def test_source_local_recording_ids_do_not_merge_across_sources(self):
        first = segment_row(counting_recording_id=None)
        second = segment_row(counting_recording_id=None)
        second["source"] = "other-source"
        second_id = contract.deterministic_segment_id(
            "other-source",
            second["source_recording_id"],
            second["channel_index"],
            second["start_sample"],
            second["end_sample"],
        )
        second["segment_id"] = second_id
        second["counting_representative_id"] = second_id
        second["duplicate_group_id"] = f"dup:{second_id}"
        policies = {
            "openslr54": TEST_SOURCE_POLICY["openslr54"],
            "other-source": TEST_SOURCE_POLICY["openslr54"],
        }
        ledgers = contract.compute_hour_ledgers([first, second], policies)
        self.assertAlmostEqual(ledgers["inventory_hours"], 2.0 / 3600.0, places=6)

    def test_dual_channel_call_counts_wall_clock_once(self):
        first = segment_row(channel_index=0, counting_mode="wall_clock_multichannel")
        second = segment_row(channel_index=1, counting_mode="wall_clock_multichannel")
        ledgers = contract.compute_hour_ledgers([first, second], TEST_SOURCE_POLICY)
        self.assertAlmostEqual(ledgers["asr_eligible_hours"], 1.0 / 3600.0, places=6)

    def test_six_ledgers_remain_non_additive(self):
        row = segment_row(
            emotion_weak=weak_prediction(),
            emotion_gold=gold_emotion(),
            publication_status="published_audio",
        )
        validate_row(row, EMOTION_PERMITTED_POLICY)
        ledgers = contract.compute_hour_ledgers([row], EMOTION_PERMITTED_POLICY)
        expected = round(1.0 / 3600.0, 6)
        self.assertEqual(ledgers["inventory_hours"], expected)
        self.assertEqual(ledgers["asr_eligible_hours"], expected)
        self.assertEqual(ledgers["emotion_decision_coverage_hours"], expected)
        self.assertEqual(ledgers["emotion_enriched_hours"], expected)
        self.assertEqual(ledgers["emotion_abstained_hours"], 0.0)
        self.assertEqual(ledgers["emotion_gold_hours"], expected)
        self.assertEqual(ledgers["published_hours"], expected)
        self.assertEqual(ledgers["published_metadata_hours"], expected)
        self.assertEqual(ledgers["published_audio_hours"], expected)

    def test_pure_english_does_not_count_toward_nepali_target(self):
        ledgers = contract.compute_hour_ledgers(
            [segment_row(language_primary="en")], TEST_SOURCE_POLICY
        )
        self.assertEqual(ledgers["inventory_hours"], 0.0)
        self.assertEqual(ledgers["asr_eligible_hours"], 0.0)

    def test_repository_policy_overlay_is_complete_and_fail_closed(self):
        policies, overlay = contract.validate_policy_overlay(PARENT_POLICY, PROGRAM_POLICY)
        self.assertEqual(overlay["version"], "nepali_emotion_asr_source_policy_v1")
        self.assertEqual(len(policies), 22)
        self.assertEqual(policies["youtube"]["program_rights_tier"], "excluded")
        self.assertFalse(policies["youtube"]["training_permitted_research"])
        self.assertFalse(policies["openslr54"]["emotion_processing_permitted"])

    def test_policy_overlay_is_complete_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            parent_path = root / "parent.json"
            overlay_path = root / "overlay.json"
            parent_sources = {
                "public": {"rights_status": "redistributable"},
                "research": {"rights_status": "research_only"},
                "blocked": {"rights_status": "permission_required"},
                "unknown": {"rights_status": "unknown_do_not_train"},
            }
            parent_path.write_text(
                json.dumps({"version": "parent-v1", "sources": parent_sources}),
                encoding="utf-8",
            )
            overlay_path.write_text(
                json.dumps(
                    {
                        "version": "nepali_emotion_asr_source_policy_v1",
                        "parent_policy": {
                            "version": "parent-v1",
                            "sha256": contract.sha256_file(parent_path),
                        },
                        "policy_mode": "fail_closed",
                        "capability_fields": list(contract.CAPABILITY_FIELDS),
                        "mapping_rules": policy_mapping_rules(),
                        "global_rules": POLICY_GLOBAL_RULES,
                        "sources": {
                            source: policy_row(value["rights_status"])
                            for source, value in parent_sources.items()
                        },
                    }
                ),
                encoding="utf-8",
            )
            policies, _ = contract.validate_policy_overlay(parent_path, overlay_path)
            self.assertEqual(policies["blocked"]["program_rights_tier"], "excluded")
            self.assertFalse(policies["blocked"]["training_permitted_research"])

            value = json.loads(overlay_path.read_text(encoding="utf-8"))
            value["sources"]["public"]["emotion_processing_permitted"] = True
            overlay_path.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "capability vector mismatch"):
                contract.validate_policy_overlay(parent_path, overlay_path)

            value["sources"]["public"]["emotion_processing_permitted"] = False
            value["sources"]["blocked"]["program_rights_tier"] = "permissioned_private"
            overlay_path.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "weakens blocked"):
                contract.validate_policy_overlay(parent_path, overlay_path)


if __name__ == "__main__":
    unittest.main()
