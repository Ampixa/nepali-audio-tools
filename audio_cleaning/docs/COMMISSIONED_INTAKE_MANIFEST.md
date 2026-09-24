# Commissioned Intake Manifest Contract

## Purpose

Every commissioned recording lot must provide one JSONL row per proposed
single-speaker segment before audio quality processing. The manifest links each
recording to a pseudonymous speaker, session, prompt revision, executed release,
rights package, private audio object, and immutable collection revision.

A passed intake audit validates metadata only. It does not verify the physical
audio object and contributes zero candidate or final-accepted hours.

Before recording assignment, the referenced prompt set must independently pass
`audit_commissioned_prompt_manifest.py` under the contract in
`COMMISSIONED_PROMPT_MANIFEST.md`. Intake prompt IDs, revisions, and text hashes
must resolve to that immutable audited prompt set.

Every speaker and release must also resolve to an audited no-PII rights ledger
under `COMMISSIONED_RIGHTS_LEDGER.md`. Intake rejects mismatched releases,
compensation, withdrawal, rights-package, or vendor-chain references and any
recording timestamp that predates release execution.

## Required Fields

- `segment_id`, `collection_lot_id`, `session_id`, and
  `source_manifest_revision`: stable collection identifiers.
- `speaker_id` and `speaker_identity_scope`: use a collection-global
  pseudonymous speaker ID; keep the private identity mapping elsewhere.
- `gender_self_reported`: `F`, `M`, `X`, `undisclosed`, or `unknown`.
- `language` and timezone-aware `recorded_at`.
- `start_sec`, `end_sec`, and `duration_sec`.
- `audio_object_path`: safe relative path beneath the private collection root.
- `audio_object_sha256` and `pcm_sha256`: lowercase object and decoded-PCM
  SHA-256 values.
- `sample_rate`, `channels`, `bit_depth`, and `container`: at least 48 kHz,
  24-bit, mono, lossless FLAC or WAV.
- `single_speaker`: true for every intake segment.
- `transcript_status`: `prompt_exact` or `human_corrected`.
- `transcript_text_sha256` and `prompt_text_sha256`: hashes only; prompt-exact
  rows must match.
- `prompt_id`, `prompt_revision`, `prompt_source`, `prompt_license`, and
  `prompt_rights_evidence_id`.
- `speaker_release_id`, `speaker_release_revision`, `adult_age_verified`,
  `compensation_record_id`, and `withdrawal_policy_id`.
- `rights_package_id`, `recording_authorization_id`,
  `session_environment_log_id`, and `vendor_chain_id`.
- `pii_status`: `none` or `redacted`.

Do not put names, contact details, identity documents, payment details, raw
release documents, or other participant PII in this manifest.

## Audit

Run on omac for real collection manifests:

```bash
nice -n 10 python3 audit_commissioned_intake_manifest.py \
  --manifest commissioned_pilot_intake.jsonl \
  --prompt-manifest commissioned_prompts.jsonl \
  --prompt-manifest-sha256 <prompt-manifest-sha256> \
  --rights-ledger commissioned_speaker_rights.jsonl \
  --rights-ledger-sha256 <rights-ledger-sha256> \
  --output commissioned_pilot_intake.audit.json
```

After a pass, independently verify every physical object and hash, then run the
quality, transcript, listening, exact-dedupe, source-policy, publisher, and
queryable package audits. Only the final published and independently audited
duration may enter the 10,000-hour scorecard.
