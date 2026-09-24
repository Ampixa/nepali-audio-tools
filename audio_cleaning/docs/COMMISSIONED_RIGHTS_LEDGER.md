# Commissioned Speaker Rights Ledger

## Purpose

Before any recording intake can pass, maintain one no-PII JSONL row per
pseudonymous commissioned speaker. The row resolves an executed release and
legal review to explicit recording, model-training, TTS/synthetic-voice,
derivative, evaluation, retention, commercial-use, and distribution terms.

## Required Evidence

- Stable speaker and release identity: `speaker_id`,
  `speaker_identity_scope=collection_global_pseudonymous`,
  `speaker_release_id`, `speaker_release_revision`, and the signed
  `release_document_sha256`. Store the signed document and identity mapping in
  the restricted rights system, not this ledger.
- Execution: timezone-aware `release_executed_at`, `release_status=executed`,
  `adult_age_verified=true`, and stable age, compensation, withdrawal, deletion,
  privacy, identity-mapping, vendor-chain, jurisdiction, and storage/transfer
  references.
- Explicit authorization booleans: `recording_authorized`,
  `model_training_authorized`, `tts_and_synthetic_voice_authorized`,
  `derivative_audio_authorized`, `evaluation_authorized`,
  `retention_authorized`, and `commercial_use_authorized` must all be true.
- Rights state: `rights_status` is `redistributable` or `research_only`.
  `redistributable` also requires `redistribution_authorized=true`; research-only
  material may explicitly set it false.
- Legal decision: `rights_decision_id`, `legal_review_id`, pseudonymous
  `legal_reviewer_id`, and timezone-aware `legal_reviewed_at`. Legal review
  cannot predate release execution.

Do not put names, signatures, identity documents, contact details, payment
details, or other participant PII in this ledger.

## Audit

```bash
python3 audio_cleaning/scripts/audit_commissioned_rights_ledger.py \
  --ledger commissioned_speaker_rights.jsonl \
  --output commissioned_speaker_rights.audit.json
```

Pass the exact rights-ledger path and SHA-256 to the commissioned intake audit.
A passed rights ledger validates metadata and explicit authorizations only; it
does not count audio hours.
