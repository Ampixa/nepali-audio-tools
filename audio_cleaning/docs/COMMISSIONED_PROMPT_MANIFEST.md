# Commissioned Prompt Manifest Contract

## Purpose

Every text prompt must pass an immutable metadata gate before it can be assigned
for commissioned recording. The gate proves exact and normalized text identity,
prompt-set revision, rights evidence, human Nepali/PII/content review, and
train/dev/test isolation. It does not prove that any audio was recorded.

## Required Fields

- Stable identity: `prompt_id`, `prompt_revision`, and `prompt_set_revision`.
- Text identity: `language`, `text`, `text_sha256`, and
  `normalized_text_sha256`. Normalization is Unicode NFC plus collapsed
  whitespace; both declared hashes must match the manifest text.
- Leakage control: `prompt_family_id`, `split_group_id`, and `intended_split`.
  Related prompts sharing a split group cannot cross train, dev, and test.
- Source and rights: `source_type`, `source_locator`, `source_revision`,
  `license`, `rights_status`, `rights_evidence_id`, `rights_policy_version`, and
  `attribution`. Source type must be commissioned original, owned, public
  domain, or explicitly licensed. Only `redistributable` and `research_only`
  prompt rights can pass this gate.
- Human gates: `text_language_review_status`, `pii_review_status`, and
  `content_safety_review_status` must each be `human_pass`. Do not infer these
  decisions from a language model or other machine score. Each row also requires
  `prompt_review_id`, `prompt_reviewer_id`, timezone-aware
  `prompt_reviewed_at`, `prompt_review_protocol_version`, and
  `prompt_review_protocol_sha256`.
- Planning only: `estimated_duration_sec` must be between 1 and 30 seconds by
  default. Estimated duration is never recorded or accepted audio.

Exact and normalized duplicate prompts fail. Keep contracts, source documents,
and reviewer identity records outside the prompt text manifest; reference them
by stable evidence IDs.

## Audit

Run the metadata audit before creating recording assignments:

```bash
python3 audio_cleaning/scripts/audit_commissioned_prompt_manifest.py \
  --manifest commissioned_prompts.jsonl \
  --review-protocol audio_cleaning/sources/commissioned_prompt_review_protocol_v1.json \
  --output commissioned_prompts.audit.json
```

A pass means the prompt set is eligible for bounded recording assignment only.
Recorded segments must then pass the commissioned intake manifest and every
physical object, quality, transcript, listening, speaker, fingerprint, dedupe,
source-policy, publisher, and benchmark gate. Prompt estimates, assignments,
contracts, and raw recordings all count zero until final publication succeeds.
