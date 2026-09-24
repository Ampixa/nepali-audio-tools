#!/usr/bin/env python3
"""Contracts and counting helpers for the Nepali emotion-aware ASR corpus."""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError


SCHEMA_VERSION = "emotion_asr_segment_v1"
SCHEMA_PATH = Path(__file__).resolve().parent / "schemas" / f"{SCHEMA_VERSION}.schema.json"
NEW_ID_VERSION = "neasr1"
LEGACY_ID_VERSION = "legacy_v6"
PROGRAM_RIGHTS_TIERS = {
    "redistributable",
    "permissioned_private",
    "research_only",
    "excluded",
}
PARENT_RIGHTS_STATUSES = {
    "redistributable",
    "research_only",
    "permission_required",
    "unknown_do_not_train",
}
TRANSCRIPT_TIERS = {
    "gold_human_verified",
    "silver_calibrated",
    "review_required",
    "machine_unverified",
    "rejected",
}
ACCEPTANCE_STATUSES = {
    "inventory_only",
    "rights_blocked",
    "audio_failed",
    "transcript_review",
    "accepted_silver",
    "accepted_gold",
    "rejected",
    "withdrawn",
}
ACCEPTED_STATUSES = {"accepted_silver", "accepted_gold"}
ACCEPTANCE_GATE_NAMES = (
    "rights",
    "provenance",
    "audio_integrity",
    "language_scope",
    "transcript_quality",
    "deduplication",
    "counting_representative",
    "split_safety",
)
LANGUAGE_PRIMARY_VALUES = {"ne", "ne-mixed", "en", "hi", "other", "uncertain"}
CODE_SWITCH_LANGUAGE_VALUES = {"en", "hi", "other"}
MIN_NEPALI_SPEECH_FRACTION = {"ne": 0.90, "ne-mixed": 0.50}
QUALITY_BANDS = {"clean", "moderate", "noisy", "telephone", "far_field", "unusable"}
COUNTING_MODES = {"channel", "wall_clock_multichannel"}
PUBLICATION_STATUSES = {"not_published", "published_metadata", "published_audio"}
EMOTION_CATEGORIES = (
    "neutral",
    "joy_amusement",
    "anger_frustration",
    "sadness",
    "fear_anxiety",
    "surprise",
    "disgust",
    "other_mixed",
    "uncertain",
)
EMOTION_WEAK_STATUSES = {"not_run", "complete", "abstained", "failed", "quarantined"}
EMOTION_GOLD_STATUSES = {"not_annotated", "in_progress", "adjudicated", "rejected"}
EVENT_TYPES = {
    "Laughter",
    "CrySob",
    "Breath",
    "Sigh",
    "Gasp",
    "Cough",
    "Sneeze",
    "Sniff",
    "ThroatClear",
    "Filler",
    "Backchannel",
    "Pause",
    "Overlap",
    "CutOff",
    "Restart",
    "Repetition",
    "OtherVocalEvent",
}
EVENT_SOURCES = {"human", "ast", "ssl", "rms_rule", "text_rule"}
LEGACY_INVALID_EMOTION_MODEL = "superb/wav2vec2-base-superb-er"
LEGACY_INVALID_EMOTION_LABELS = {
    "neutral",
    "happy",
    "angry",
    "fearful",
    "disgusted",
    "sad",
    "surprised",
    "excited",
}
CAPABILITY_FIELDS = (
    "training_permitted_research",
    "training_permitted_production",
    "emotion_processing_permitted",
    "model_distribution_permitted",
    "data_redistribution_permitted",
)


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a regular file."""
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"expected a regular non-symlink file: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
    """Write one JSON object atomically and reject a symlink destination."""
    if path.is_symlink():
        raise ValueError(f"output path must not be a symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("x", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json_object(path: Path) -> dict[str, Any]:
    """Read a JSON object with explicit shape validation."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read JSON object from {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


@lru_cache(maxsize=1)
def segment_schema_validator() -> Draft202012Validator:
    """Load and validate the canonical structural schema once per process."""
    schema = read_json_object(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def validate_segment_structure(row: Mapping[str, Any]) -> None:
    """Apply strict JSON types, required fields, and unknown-field rejection."""
    try:
        segment_schema_validator().validate(dict(row))
    except ValidationError as exc:
        location = ".".join(str(part) for part in exc.absolute_path)
        label = f" at {location}" if location else ""
        raise ValueError(f"segment schema validation failed{label}: {exc.message}") from exc


def require_nonempty_text(value: Any, label: str) -> str:
    """Normalize a required string value."""
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} must be nonempty")
    return text


def require_json_bool(value: Any, label: str) -> bool:
    """Require a real JSON boolean rather than an integer-like value."""
    if type(value) is not bool:
        raise ValueError(f"{label} must be a boolean")
    return value


def require_nonnegative_int(value: Any, label: str) -> int:
    """Require a nonnegative integer and reject booleans."""
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def require_positive_int(value: Any, label: str) -> int:
    """Require a positive integer and reject booleans."""
    result = require_nonnegative_int(value, label)
    if result == 0:
        raise ValueError(f"{label} must be positive")
    return result


def require_finite_number(value: Any, label: str) -> float:
    """Require a finite numeric value and reject booleans."""
    if isinstance(value, bool):
        raise ValueError(f"{label} must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def deterministic_segment_id(
    source: str,
    source_recording_id: str,
    channel_index: int,
    start_sample: int,
    end_sample: int,
) -> str:
    """Build a stable ID from immutable source coordinates."""
    source_value = require_nonempty_text(source, "source")
    recording_value = require_nonempty_text(source_recording_id, "source_recording_id")
    channel_value = require_nonnegative_int(channel_index, "channel_index")
    start_value = require_nonnegative_int(start_sample, "start_sample")
    end_value = require_positive_int(end_sample, "end_sample")
    if end_value <= start_value:
        raise ValueError("end_sample must be greater than start_sample")
    payload = "\0".join(
        (
            source_value,
            recording_value,
            str(channel_value),
            str(start_value),
            str(end_value),
        )
    ).encode("utf-8")
    return f"{NEW_ID_VERSION}_{hashlib.sha256(payload).hexdigest()[:32]}"


def expected_program_tier(parent_rights_status: str) -> str:
    """Map the historical source status to the conservative ASR program tier."""
    if parent_rights_status == "redistributable":
        return "redistributable"
    if parent_rights_status == "research_only":
        return "research_only"
    if parent_rights_status in {"permission_required", "unknown_do_not_train"}:
        return "excluded"
    raise ValueError(f"unsupported parent rights status: {parent_rights_status}")


def validate_policy_overlay(
    parent_path: Path,
    overlay_path: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Validate a complete, fail-closed ASR rights overlay against its pinned parent."""
    parent = read_json_object(parent_path)
    overlay = read_json_object(overlay_path)
    parent_version = require_nonempty_text(parent.get("version"), "parent policy version")
    if overlay.get("version") != "nepali_emotion_asr_source_policy_v1":
        raise ValueError("ASR source policy version mismatch")
    parent_pin = overlay.get("parent_policy")
    if not isinstance(parent_pin, dict):
        raise ValueError("ASR source policy has no parent_policy object")
    if parent_pin.get("version") != parent_version:
        raise ValueError("ASR source policy parent version mismatch")
    actual_parent_sha256 = sha256_file(parent_path)
    if parent_pin.get("sha256") != actual_parent_sha256:
        raise ValueError("ASR source policy parent SHA-256 mismatch")
    if overlay.get("policy_mode") != "fail_closed":
        raise ValueError("ASR source policy is not fail closed")
    if overlay.get("capability_fields") != list(CAPABILITY_FIELDS):
        raise ValueError("ASR source policy capability field list mismatch")
    expected_global_rules = {
        "public_availability_is_permission": False,
        "missing_source_is_excluded": True,
        "missing_capability_is_false": True,
        "parent_hash_mismatch_is_fatal": True,
        "emotion_processing_requires_explicit_source_evidence": True,
        "model_distribution_requires_explicit_review": True,
        "publication_requires_program_tier": "redistributable",
        "publication_requires_data_redistribution_permitted": True,
    }
    if overlay.get("global_rules") != expected_global_rules:
        raise ValueError("ASR source policy global rules mismatch")
    mapping_rules = overlay.get("mapping_rules")
    if not isinstance(mapping_rules, dict) or set(mapping_rules) != PARENT_RIGHTS_STATUSES:
        raise ValueError("ASR source policy mapping rules are incomplete")
    for parent_status, rule in mapping_rules.items():
        if not isinstance(rule, dict):
            raise ValueError(f"ASR source policy mapping rule is invalid: {parent_status}")
        if rule.get("program_rights_tier") != expected_program_tier(parent_status):
            raise ValueError(f"ASR source policy mapping tier is invalid: {parent_status}")
        for field in CAPABILITY_FIELDS:
            require_json_bool(rule.get(field), f"mapping_rules.{parent_status}.{field}")
        require_nonempty_text(rule.get("rule"), f"mapping_rules.{parent_status}.rule")

    parent_sources = parent.get("sources")
    overlay_sources = overlay.get("sources")
    if not isinstance(parent_sources, dict) or not parent_sources:
        raise ValueError("parent source policy has no sources")
    if not isinstance(overlay_sources, dict):
        raise ValueError("ASR source policy has no sources")
    if set(overlay_sources) != set(parent_sources):
        missing = sorted(set(parent_sources) - set(overlay_sources))
        unexpected = sorted(set(overlay_sources) - set(parent_sources))
        raise ValueError(
            f"ASR source policy coverage mismatch: missing={missing}, unexpected={unexpected}"
        )

    validated: dict[str, dict[str, Any]] = {}
    for source in sorted(parent_sources):
        parent_row = parent_sources[source]
        overlay_row = overlay_sources[source]
        if not isinstance(parent_row, dict) or not isinstance(overlay_row, dict):
            raise ValueError(f"source policy row must be an object: {source}")
        parent_status = require_nonempty_text(
            parent_row.get("rights_status"), f"{source}.parent_rights_status"
        )
        if parent_status not in PARENT_RIGHTS_STATUSES:
            raise ValueError(f"invalid parent rights status for {source}: {parent_status}")
        if overlay_row.get("source_rights_status") != parent_status:
            raise ValueError(f"ASR source policy changes parent rights status for {source}")
        program_tier = require_nonempty_text(
            overlay_row.get("program_rights_tier"), f"{source}.program_rights_tier"
        )
        if program_tier not in PROGRAM_RIGHTS_TIERS:
            raise ValueError(f"invalid ASR program rights tier for {source}: {program_tier}")
        expected_tier = expected_program_tier(parent_status)
        if program_tier != expected_tier:
            raise ValueError(
                f"ASR source policy weakens {source}: expected {expected_tier}, got {program_tier}"
            )
        capabilities = {
            field: require_json_bool(overlay_row.get(field), f"{source}.{field}")
            for field in CAPABILITY_FIELDS
        }
        expected_capabilities = {
            field: mapping_rules[parent_status][field] for field in CAPABILITY_FIELDS
        }
        if capabilities != expected_capabilities:
            raise ValueError(f"ASR source policy capability vector mismatch: {source}")
        validated[source] = dict(overlay_row)
    return validated, overlay


def validate_probability(value: Any, label: str) -> float:
    """Require a probability in the closed unit interval."""
    result = require_finite_number(value, label)
    if not 0.0 <= result <= 1.0:
        raise ValueError(f"{label} must be in [0, 1]")
    return result


def validate_vad_value(value: Any, label: str) -> float:
    """Require a normalized VAD value in [-1, 1]."""
    result = require_finite_number(value, label)
    if not -1.0 <= result <= 1.0:
        raise ValueError(f"{label} must be in [-1, 1]")
    return result


def validate_emotion_weak(value: Any, row_id: str) -> None:
    """Validate weak perceived-vocal-affect output or an explicit abstention."""
    if not isinstance(value, dict):
        raise ValueError(f"{row_id}.emotion_weak must be an object")
    status = require_nonempty_text(value.get("status"), f"{row_id}.emotion_weak.status")
    if status not in EMOTION_WEAK_STATUSES:
        raise ValueError(f"{row_id}.emotion_weak has invalid status: {status}")
    if status in {"not_run", "failed", "quarantined"}:
        return
    require_nonempty_text(value.get("model_revision"), f"{row_id}.emotion_weak.model_revision")
    require_nonempty_text(
        value.get("calibration_revision"), f"{row_id}.emotion_weak.calibration_revision"
    )
    if status == "abstained":
        require_nonempty_text(
            value.get("abstention_reason"), f"{row_id}.emotion_weak.abstention_reason"
        )
        return

    probabilities = value.get("categorical_probs")
    if not isinstance(probabilities, dict) or set(probabilities) != set(EMOTION_CATEGORIES):
        raise ValueError(f"{row_id}.emotion_weak categorical probabilities have wrong labels")
    total = sum(
        validate_probability(probabilities[label], f"{row_id}.emotion_weak.{label}")
        for label in EMOTION_CATEGORIES
    )
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=0.01):
        raise ValueError(f"{row_id}.emotion_weak probabilities must sum to 1")
    category_top = require_nonempty_text(
        value.get("category_top"), f"{row_id}.emotion_weak.category_top"
    )
    if category_top not in EMOTION_CATEGORIES:
        raise ValueError(f"{row_id}.emotion_weak category_top is invalid")
    validate_probability(
        value.get("category_confidence"), f"{row_id}.emotion_weak.category_confidence"
    )
    for dimension in ("valence", "arousal", "dominance"):
        validate_vad_value(value.get(dimension), f"{row_id}.emotion_weak.{dimension}")
    validate_probability(value.get("vad_uncertainty"), f"{row_id}.emotion_weak.vad_uncertainty")


def validate_emotion_gold(value: Any, row_id: str) -> None:
    """Validate adjudicated human labels and reject legacy machine output as gold."""
    if not isinstance(value, dict):
        raise ValueError(f"{row_id}.emotion_gold must be an object")
    status = require_nonempty_text(value.get("status"), f"{row_id}.emotion_gold.status")
    if status not in EMOTION_GOLD_STATUSES:
        raise ValueError(f"{row_id}.emotion_gold has invalid status: {status}")
    if status != "adjudicated":
        return
    if value.get("model_name") == LEGACY_INVALID_EMOTION_MODEL:
        raise ValueError(f"{row_id}.emotion_gold cannot use the quarantined legacy model")
    labels = value.get("labels") or []
    if not isinstance(labels, list) or any(not isinstance(label, str) for label in labels):
        raise ValueError(f"{row_id}.emotion_gold.labels must be a list of strings")
    legacy_labels = set(labels).intersection(LEGACY_INVALID_EMOTION_LABELS)
    if legacy_labels:
        raise ValueError(
            f"{row_id}.emotion_gold contains quarantined legacy labels: "
            f"{sorted(legacy_labels)}"
        )
    if value.get("annotation_source") != "human_adjudicated":
        raise ValueError(f"{row_id}.emotion_gold must be human adjudicated")
    require_nonempty_text(
        value.get("annotation_protocol_revision"),
        f"{row_id}.emotion_gold.annotation_protocol_revision",
    )
    annotators = value.get("annotators")
    if not isinstance(annotators, list) or len(annotators) < 2:
        raise ValueError(f"{row_id}.emotion_gold requires at least two annotators")
    annotator_ids: set[str] = set()
    for index, annotator in enumerate(annotators):
        if not isinstance(annotator, dict):
            raise ValueError(f"{row_id}.emotion_gold.annotators[{index}] must be an object")
        annotator_id = require_nonempty_text(
            annotator.get("annotator_id"),
            f"{row_id}.emotion_gold.annotators[{index}].annotator_id",
        )
        if annotator_id in annotator_ids:
            raise ValueError(f"{row_id}.emotion_gold has duplicate annotator IDs")
        annotator_ids.add(annotator_id)
    category = require_nonempty_text(
        value.get("primary_category"), f"{row_id}.emotion_gold.primary_category"
    )
    if category not in EMOTION_CATEGORIES:
        raise ValueError(f"{row_id}.emotion_gold primary category is invalid")
    for dimension in ("valence", "arousal", "dominance"):
        validate_vad_value(value.get(dimension), f"{row_id}.emotion_gold.{dimension}")
    validate_probability(value.get("disagreement"), f"{row_id}.emotion_gold.disagreement")


def validate_events(value: Any, row_id: str, segment_frames: int) -> None:
    """Validate event spans relative to the containing segment."""
    if not isinstance(value, list):
        raise ValueError(f"{row_id}.events must be a list")
    event_ids: set[str] = set()
    for index, event in enumerate(value):
        label = f"{row_id}.events[{index}]"
        if not isinstance(event, dict):
            raise ValueError(f"{label} must be an object")
        event_id = require_nonempty_text(event.get("event_id"), f"{label}.event_id")
        if event_id in event_ids:
            raise ValueError(f"{row_id} has duplicate event ID: {event_id}")
        event_ids.add(event_id)
        event_type = require_nonempty_text(event.get("type"), f"{label}.type")
        if event_type not in EVENT_TYPES:
            raise ValueError(f"{label} has unsupported event type: {event_type}")
        start = require_nonnegative_int(event.get("start_sample"), f"{label}.start_sample")
        end = require_positive_int(event.get("end_sample"), f"{label}.end_sample")
        if end <= start or end > segment_frames:
            raise ValueError(f"{label} event boundary is outside the segment")
        validate_probability(event.get("confidence"), f"{label}.confidence")
        source = require_nonempty_text(event.get("source"), f"{label}.source")
        if source not in EVENT_SOURCES:
            raise ValueError(f"{label} has unsupported source: {source}")
        require_nonempty_text(event.get("model_revision"), f"{label}.model_revision")
        require_nonempty_text(
            event.get("calibration_revision"), f"{label}.calibration_revision"
        )
        require_nonempty_text(
            event.get("adjudication_status"), f"{label}.adjudication_status"
        )


def validate_transcript_and_language(
    row: Mapping[str, Any],
    row_id: str,
    segment_frames: int,
    acceptance: str,
    transcript_tier: str,
    language: str,
) -> None:
    """Validate transcript evidence and sample-bounded language metadata."""
    text_verbatim = require_nonempty_text(
        row.get("text_verbatim"), f"{row_id}.text_verbatim"
    )
    text_normalized = require_nonempty_text(
        row.get("text_normalized"), f"{row_id}.text_normalized"
    )
    if not text_verbatim or not text_normalized:
        raise ValueError(f"{row_id} has an empty transcript")
    for field in (
        "normalization_version",
        "transcript_source",
        "transcript_revision",
        "transcript_review_status",
    ):
        require_nonempty_text(row.get(field), f"{row_id}.{field}")

    code_switch_languages = row.get("code_switch_languages")
    if not isinstance(code_switch_languages, list):
        raise ValueError(f"{row_id}.code_switch_languages must be a list")
    normalized_languages = [str(value) for value in code_switch_languages]
    if len(normalized_languages) != len(set(normalized_languages)):
        raise ValueError(f"{row_id}.code_switch_languages contains duplicates")
    invalid_languages = set(normalized_languages) - CODE_SWITCH_LANGUAGE_VALUES
    if invalid_languages:
        raise ValueError(
            f"{row_id}.code_switch_languages contains invalid values: {sorted(invalid_languages)}"
        )
    if language == "ne-mixed" and not normalized_languages:
        raise ValueError(f"{row_id} is ne-mixed without a switched language")
    if language == "ne" and normalized_languages:
        raise ValueError(f"{row_id} has code-switch languages but language_primary is ne")
    nepali_speech_fraction = validate_probability(
        row.get("nepali_speech_fraction"), f"{row_id}.nepali_speech_fraction"
    )
    require_nonempty_text(
        row.get("language_gate_revision"), f"{row_id}.language_gate_revision"
    )
    if acceptance in ACCEPTED_STATUSES:
        if language not in {"ne", "ne-mixed"}:
            raise ValueError(f"{row_id} is accepted outside the Nepali target")
        minimum_fraction = MIN_NEPALI_SPEECH_FRACTION[language]
        if nepali_speech_fraction < minimum_fraction:
            raise ValueError(
                f"{row_id} is not Nepali-centered: {nepali_speech_fraction} "
                f"< {minimum_fraction}"
            )

    language_spans = row.get("language_spans")
    if not isinstance(language_spans, list):
        raise ValueError(f"{row_id}.language_spans must be a list")
    for index, span in enumerate(language_spans):
        label = f"{row_id}.language_spans[{index}]"
        if not isinstance(span, dict):
            raise ValueError(f"{label} must be an object")
        start = require_nonnegative_int(span.get("start_sample"), f"{label}.start_sample")
        end = require_positive_int(span.get("end_sample"), f"{label}.end_sample")
        if end <= start or end > segment_frames:
            raise ValueError(f"{label} boundary is outside the segment")
        require_nonempty_text(span.get("text"), f"{label}.text")
        span_language = require_nonempty_text(span.get("language"), f"{label}.language")
        if span_language not in LANGUAGE_PRIMARY_VALUES - {"ne-mixed"}:
            raise ValueError(f"{label} has invalid language: {span_language}")
        require_nonempty_text(span.get("script"), f"{label}.script")
        validate_probability(span.get("confidence"), f"{label}.confidence")
        require_nonempty_text(
            span.get("detector_revision"), f"{label}.detector_revision"
        )

    if acceptance == "accepted_silver" and transcript_tier == "silver_calibrated":
        require_nonempty_text(
            row.get("independent_asr_model_revision"),
            f"{row_id}.independent_asr_model_revision",
        )
        require_nonempty_text(
            row.get("independent_asr_hypothesis"),
            f"{row_id}.independent_asr_hypothesis",
        )
        validate_probability(row.get("alignment_coverage"), f"{row_id}.alignment_coverage")
        validate_probability(
            row.get("transcript_confidence"), f"{row_id}.transcript_confidence"
        )
        for metric in ("cer", "wer"):
            score = require_finite_number(row.get(metric), f"{row_id}.{metric}")
            if score < 0.0:
                raise ValueError(f"{row_id}.{metric} must be nonnegative")


def validate_accepted_audio(row: Mapping[str, Any], row_id: str) -> None:
    """Require physical audio and ASR-oriented quality evidence for accepted rows."""
    if require_json_bool(row.get("audio_available"), f"{row_id}.audio_available") is not True:
        raise ValueError(f"{row_id} accepted row has unavailable audio")
    require_nonempty_text(row.get("audio_ref"), f"{row_id}.audio_ref")
    if row.get("decode_status") != "ok":
        raise ValueError(f"{row_id} accepted row has not passed audio decoding")
    container_sha256 = require_nonempty_text(
        row.get("container_sha256"), f"{row_id}.container_sha256"
    )
    if len(container_sha256) != 64 or any(
        character not in "0123456789abcdef" for character in container_sha256
    ):
        raise ValueError(f"{row_id}.container_sha256 is invalid")
    require_nonempty_text(row.get("pcm_fingerprint"), f"{row_id}.pcm_fingerprint")
    require_positive_int(row.get("channels"), f"{row_id}.channels")
    require_positive_int(row.get("frames"), f"{row_id}.frames")
    for field in (
        "speech_fraction",
        "silence_fraction",
        "clipping_fraction",
        "music_score",
        "noise_score",
    ):
        validate_probability(row.get(field), f"{row_id}.{field}")
    require_finite_number(row.get("snr_proxy_db"), f"{row_id}.snr_proxy_db")
    quality_band = require_nonempty_text(row.get("quality_band"), f"{row_id}.quality_band")
    if quality_band not in QUALITY_BANDS:
        raise ValueError(f"{row_id} has invalid quality_band: {quality_band}")
    if quality_band == "unusable":
        raise ValueError(f"{row_id} accepted row has unusable audio")


def validate_acceptance_gates(
    row: Mapping[str, Any], row_id: str, acceptance: str
) -> None:
    """Require explicit independent gate results and reasons."""
    gate_results = row.get("gate_results")
    if not isinstance(gate_results, dict):
        raise ValueError(f"{row_id}.gate_results must be an object")
    for gate in ACCEPTANCE_GATE_NAMES:
        passed = require_json_bool(gate_results.get(gate), f"{row_id}.gate_results.{gate}")
        if acceptance in ACCEPTED_STATUSES and not passed:
            raise ValueError(f"{row_id} is accepted while gate {gate} failed")
    reasons = row.get("acceptance_reasons")
    if not isinstance(reasons, list) or any(
        not isinstance(reason, str) or not reason.strip() for reason in reasons
    ):
        raise ValueError(f"{row_id}.acceptance_reasons must contain nonempty strings")


def validate_segment_row(
    row: Mapping[str, Any],
    source_policy: Mapping[str, Mapping[str, Any]],
    policy_revision: str,
) -> None:
    """Validate one fully materialized row against structure, semantics, and rights."""
    validate_segment_structure(row)
    row_id = require_nonempty_text(row.get("segment_id"), "segment_id")
    if row.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{row_id} has unsupported schema_version")
    id_version = require_nonempty_text(row.get("id_version"), f"{row_id}.id_version")
    if id_version not in {LEGACY_ID_VERSION, NEW_ID_VERSION}:
        raise ValueError(f"{row_id} has unsupported id_version: {id_version}")
    source = require_nonempty_text(row.get("source"), f"{row_id}.source")
    policy = source_policy.get(source)
    if not isinstance(policy, Mapping):
        raise ValueError(f"{row_id} has no source policy: {source}")
    require_nonempty_text(row.get("source_revision"), f"{row_id}.source_revision")
    recording_id = require_nonempty_text(
        row.get("source_recording_id"), f"{row_id}.source_recording_id"
    )
    require_nonempty_text(row.get("source_row_id"), f"{row_id}.source_row_id")
    require_nonempty_text(row.get("retrieval_id"), f"{row_id}.retrieval_id")
    require_nonempty_text(row.get("pipeline_version"), f"{row_id}.pipeline_version")
    channel = require_nonnegative_int(row.get("channel_index"), f"{row_id}.channel_index")
    start = require_nonnegative_int(row.get("start_sample"), f"{row_id}.start_sample")
    end = require_positive_int(row.get("end_sample"), f"{row_id}.end_sample")
    sample_rate = require_positive_int(row.get("sample_rate"), f"{row_id}.sample_rate")
    if end <= start:
        raise ValueError(f"{row_id}.end_sample must be greater than start_sample")
    duration = require_finite_number(row.get("duration_sec"), f"{row_id}.duration_sec")
    expected_duration = (end - start) / sample_rate
    if duration <= 0.0 or not math.isclose(
        duration, expected_duration, rel_tol=1e-6, abs_tol=0.001
    ):
        raise ValueError(f"{row_id}.duration_sec does not match sample boundaries")
    segment_frames = end - start
    if id_version == NEW_ID_VERSION:
        expected_id = deterministic_segment_id(source, recording_id, channel, start, end)
        if row_id != expected_id:
            raise ValueError(f"{row_id} does not match deterministic source coordinates")

    language = require_nonempty_text(row.get("language_primary"), f"{row_id}.language_primary")
    if language not in LANGUAGE_PRIMARY_VALUES:
        raise ValueError(f"{row_id} has invalid language_primary: {language}")
    transcript_tier = require_nonempty_text(
        row.get("transcript_tier"), f"{row_id}.transcript_tier"
    )
    if transcript_tier not in TRANSCRIPT_TIERS:
        raise ValueError(f"{row_id} has invalid transcript_tier: {transcript_tier}")
    acceptance = require_nonempty_text(
        row.get("acceptance_status"), f"{row_id}.acceptance_status"
    )
    if acceptance not in ACCEPTANCE_STATUSES:
        raise ValueError(f"{row_id} has invalid acceptance_status: {acceptance}")
    if acceptance == "accepted_silver":
        if transcript_tier not in {"silver_calibrated", "gold_human_verified"}:
            raise ValueError(f"{row_id} accepted_silver lacks a calibrated transcript")
        if transcript_tier == "silver_calibrated":
            require_nonempty_text(
                row.get("transcript_calibration_revision"),
                f"{row_id}.transcript_calibration_revision",
            )
    if acceptance == "accepted_gold" and transcript_tier != "gold_human_verified":
        raise ValueError(f"{row_id} accepted_gold lacks a gold transcript")
    validate_transcript_and_language(
        row,
        row_id,
        segment_frames,
        acceptance,
        transcript_tier,
        language,
    )
    require_nonempty_text(
        row.get("speaker_identity_quality"), f"{row_id}.speaker_identity_quality"
    )
    if acceptance in ACCEPTED_STATUSES:
        require_nonempty_text(
            row.get("split_component_id"), f"{row_id}.split_component_id"
        )

    source_rights_status = require_nonempty_text(
        row.get("source_rights_status"), f"{row_id}.source_rights_status"
    )
    if source_rights_status != policy.get("source_rights_status"):
        raise ValueError(f"{row_id} source rights do not match the pinned policy")
    rights_tier = require_nonempty_text(
        row.get("program_rights_tier"), f"{row_id}.program_rights_tier"
    )
    if rights_tier not in PROGRAM_RIGHTS_TIERS:
        raise ValueError(f"{row_id} has invalid program_rights_tier: {rights_tier}")
    if rights_tier != policy.get("program_rights_tier"):
        raise ValueError(f"{row_id} program rights do not match the pinned policy")
    policy_revision_value = require_nonempty_text(policy_revision, "policy_revision")
    if row.get("rights_decision_revision") != policy_revision_value:
        raise ValueError(f"{row_id} rights decision revision does not match the pinned policy")
    if acceptance in ACCEPTED_STATUSES and rights_tier == "excluded":
        raise ValueError(f"{row_id} is accepted with excluded rights")

    representative = require_nonempty_text(
        row.get("counting_representative_id"), f"{row_id}.counting_representative_id"
    )
    counting_mode = require_nonempty_text(row.get("counting_mode"), f"{row_id}.counting_mode")
    if counting_mode not in COUNTING_MODES:
        raise ValueError(f"{row_id} has invalid counting_mode: {counting_mode}")
    require_nonempty_text(row.get("duplicate_group_id"), f"{row_id}.duplicate_group_id")
    require_nonempty_text(
        row.get("duplicate_decision_revision"), f"{row_id}.duplicate_decision_revision"
    )
    if acceptance in ACCEPTED_STATUSES and representative != row_id:
        raise ValueError(f"{row_id} is accepted but is not the counting representative")
    validate_acceptance_gates(row, row_id, acceptance)
    if acceptance in ACCEPTED_STATUSES:
        validate_accepted_audio(row, row_id)

    publication = require_nonempty_text(
        row.get("publication_status"), f"{row_id}.publication_status"
    )
    if publication not in PUBLICATION_STATUSES:
        raise ValueError(f"{row_id} has invalid publication_status: {publication}")
    if publication != "not_published":
        if acceptance not in ACCEPTED_STATUSES or rights_tier != "redistributable":
            raise ValueError(f"{row_id} is published without accepted redistributable rights")

    if "emotion_weak" not in row or "emotion_gold" not in row or "events" not in row:
        raise ValueError(f"{row_id} is missing emotion or event contract fields")
    validate_emotion_weak(row["emotion_weak"], row_id)
    validate_emotion_gold(row["emotion_gold"], row_id)
    validate_events(row["events"], row_id, segment_frames)
    if not require_json_bool(
        policy.get("emotion_processing_permitted"),
        f"{source}.emotion_processing_permitted",
    ):
        weak_status = row["emotion_weak"].get("status")
        gold_status = row["emotion_gold"].get("status")
        if weak_status not in {"not_run", "quarantined"}:
            raise ValueError(f"{row_id} has weak affect processing forbidden by source policy")
        if gold_status != "not_annotated":
            raise ValueError(f"{row_id} has gold affect processing forbidden by source policy")


def is_nepali_target(row: Mapping[str, Any]) -> bool:
    """Return whether a row belongs in the Nepali or Nepali-centered mixed target."""
    return str(row.get("language_primary") or "") in {"ne", "ne-mixed"}


def is_counting_representative(row: Mapping[str, Any]) -> bool:
    """Return whether a row is the selected representative of its duplicate group."""
    row_id = str(row.get("segment_id") or "")
    representative = str(row.get("counting_representative_id") or row_id)
    return bool(row_id) and representative == row_id


def counting_group(row: Mapping[str, Any]) -> tuple[str, int | str]:
    """Return an interval-union key without cross-source recording collisions."""
    source = require_nonempty_text(row.get("source"), "source")
    explicit_recording = str(row.get("counting_recording_id") or "").strip()
    if explicit_recording:
        recording_key = f"source:{source}\0canonical:{explicit_recording}"
    else:
        source_recording = require_nonempty_text(
            row.get("source_recording_id"), "source_recording_id"
        )
        recording_key = f"source:{source}\0source-recording:{source_recording}"
    mode = require_nonempty_text(row.get("counting_mode"), "counting_mode")
    if mode == "wall_clock_multichannel":
        return recording_key, "wall_clock"
    if mode != "channel":
        raise ValueError(f"unsupported counting mode: {mode}")
    return recording_key, require_nonnegative_int(
        row.get("channel_index"), "channel_index"
    )


def union_interval_seconds(
    rows: Iterable[Mapping[str, Any]],
    predicate: Callable[[Mapping[str, Any]], bool],
) -> float:
    """Count exact interval unions for selected duplicate representatives."""
    grouped: dict[tuple[str, int | str], list[tuple[Fraction, Fraction]]] = defaultdict(list)
    for row in rows:
        if not predicate(row) or not is_counting_representative(row):
            continue
        start = require_nonnegative_int(row.get("start_sample"), "start_sample")
        end = require_positive_int(row.get("end_sample"), "end_sample")
        sample_rate = require_positive_int(row.get("sample_rate"), "sample_rate")
        if end <= start:
            raise ValueError("end_sample must be greater than start_sample")
        grouped[counting_group(row)].append(
            (Fraction(start, sample_rate), Fraction(end, sample_rate))
        )

    total = Fraction(0, 1)
    for intervals in grouped.values():
        intervals.sort()
        current_start: Fraction | None = None
        current_end: Fraction | None = None
        for start, end in intervals:
            if current_start is None or current_end is None:
                current_start, current_end = start, end
                continue
            if start <= current_end:
                current_end = max(current_end, end)
                continue
            total += current_end - current_start
            current_start, current_end = start, end
        if current_start is not None and current_end is not None:
            total += current_end - current_start
    return float(total)


def weak_enrichment_complete(row: Mapping[str, Any]) -> bool:
    """Return whether weak enrichment produced a usable non-abstained prediction."""
    value = row.get("emotion_weak")
    return isinstance(value, Mapping) and value.get("status") == "complete"


def emotion_decision_complete(row: Mapping[str, Any]) -> bool:
    """Return whether inference produced a prediction or explicit abstention."""
    value = row.get("emotion_weak")
    return isinstance(value, Mapping) and value.get("status") in {"complete", "abstained"}


def emotion_abstained(row: Mapping[str, Any]) -> bool:
    """Return whether weak inference explicitly abstained."""
    value = row.get("emotion_weak")
    return isinstance(value, Mapping) and value.get("status") == "abstained"


def gold_emotion_complete(row: Mapping[str, Any]) -> bool:
    """Return whether human emotion annotation is adjudicated."""
    value = row.get("emotion_gold")
    return isinstance(value, Mapping) and value.get("status") == "adjudicated"


def compute_hour_ledgers(
    rows: Sequence[Mapping[str, Any]],
    source_policy: Mapping[str, Mapping[str, Any]],
) -> dict[str, float]:
    """Compute policy-bound, independent, non-additive hour ledgers."""

    def inventory(row: Mapping[str, Any]) -> bool:
        return (
            row.get("acceptance_status") not in {"rejected", "withdrawn"}
            and is_nepali_target(row)
        )

    def accepted(row: Mapping[str, Any]) -> bool:
        return row.get("acceptance_status") in ACCEPTED_STATUSES and is_nepali_target(row)

    def emotion_permitted(row: Mapping[str, Any]) -> bool:
        source = require_nonempty_text(row.get("source"), "source")
        policy = source_policy.get(source)
        if not isinstance(policy, Mapping):
            raise ValueError(f"no source policy while computing ledgers: {source}")
        return require_json_bool(
            policy.get("emotion_processing_permitted"),
            f"{source}.emotion_processing_permitted",
        )

    def emotion_rights_eligible(row: Mapping[str, Any]) -> bool:
        return accepted(row) and emotion_permitted(row)

    def emotion_rights_blocked(row: Mapping[str, Any]) -> bool:
        return accepted(row) and not emotion_permitted(row)

    def decision_coverage(row: Mapping[str, Any]) -> bool:
        return emotion_rights_eligible(row) and emotion_decision_complete(row)

    def enriched(row: Mapping[str, Any]) -> bool:
        return accepted(row) and emotion_permitted(row) and weak_enrichment_complete(row)

    def abstained(row: Mapping[str, Any]) -> bool:
        return accepted(row) and emotion_permitted(row) and emotion_abstained(row)

    def gold(row: Mapping[str, Any]) -> bool:
        return accepted(row) and emotion_permitted(row) and gold_emotion_complete(row)

    def published(row: Mapping[str, Any]) -> bool:
        return (
            accepted(row)
            and row.get("program_rights_tier") == "redistributable"
            and row.get("publication_status")
            in {"published_metadata", "published_audio"}
        )

    def published_audio(row: Mapping[str, Any]) -> bool:
        return published(row) and row.get("publication_status") == "published_audio"

    seconds = {
        "inventory_hours": union_interval_seconds(rows, inventory),
        "asr_eligible_hours": union_interval_seconds(rows, accepted),
        "emotion_rights_eligible_hours": union_interval_seconds(
            rows, emotion_rights_eligible
        ),
        "emotion_rights_blocked_hours": union_interval_seconds(
            rows, emotion_rights_blocked
        ),
        "emotion_decision_coverage_hours": union_interval_seconds(rows, decision_coverage),
        "emotion_enriched_hours": union_interval_seconds(rows, enriched),
        "emotion_abstained_hours": union_interval_seconds(rows, abstained),
        "emotion_gold_hours": union_interval_seconds(rows, gold),
        "published_hours": union_interval_seconds(rows, published),
        "published_metadata_hours": union_interval_seconds(rows, published),
        "published_audio_hours": union_interval_seconds(rows, published_audio),
    }
    return {key: round(value / 3600.0, 6) for key, value in seconds.items()}
