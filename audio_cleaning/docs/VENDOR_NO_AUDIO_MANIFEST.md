# Vendor No-Audio Manifest Contract

## Purpose

Before requesting or purchasing bulk Nepali speech audio, request one JSONL row
per proposed single-speaker segment. The manifest contains identifiers, hashes,
timing, speaker-depth metadata, transcript coverage, format, rights, consent,
privacy, and withdrawal references, but no audio or transcript text.

This is a diligence artifact, not an acceptance artifact. Claimed and manifest
hours remain zero for the 10,000-hour target.

## Required Row Fields

- `segment_id`: stable unique vendor segment ID.
- `recording_id`: stable parent recording ID.
- `start_sec`, `end_sec`, `duration_sec`: authoritative segment timing.
- `language`: `ne` or `ne-NP` for this request.
- `speaker_id`: dataset-global pseudonymous speaker ID.
- `speaker_identity_scope`: `dataset_global_pseudonymous`.
- `gender_self_reported`: `F`, `M`, `X`, `undisclosed`, or `unknown`.
- `transcript_status`: `included_human`, `included_machine`, or `unavailable`.
- `transcript_source_id`: stable provenance ID when a transcript is included.
- `transcript_text_sha256`: SHA-256 of normalized transcript text, without text.
- `sample_rate`, `channels`, `bit_depth`, `channel_index`: source audio format.
- `segment_audio_fingerprint`: stable segment content/PCM fingerprint.
- `parent_object_sha256`: lowercase SHA-256 of the parent audio object.
- `single_speaker`: true only for one-speaker material.
- `overlap_status`: `none`, `overlap`, or `unknown`.
- `rights_package_id`: ID of the proposed data-license package.
- `consent_or_lawful_basis_id`: ID of collection/recording authority evidence.
- `pii_status`: `none`, `redacted`, `contains_pii`, or `unknown`.
- `withdrawal_policy_id`: ID of deletion and withdrawal terms.
- `source_manifest_revision`: immutable vendor manifest revision.

Do not include names, phone numbers, account IDs, raw transcript text, or other
participant PII. Private identity mappings must stay outside this exchange.

## Audit

```bash
python3 audio_cleaning/scripts/audit_vendor_no_audio_manifest.py \
  --manifest vendor_nepali_segments.jsonl \
  --output vendor_nepali_segments.audit.json
```

The audit rejects duplicate IDs/fingerprints, inconsistent timing, local-only
speaker identities, unresolved overlap or PII, unavailable transcripts, missing
governance references, and invalid hashes. A pass only permits license review
and bounded-sample diligence. It does not authorize retrieval or counting.
