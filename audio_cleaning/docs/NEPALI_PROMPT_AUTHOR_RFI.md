# Nepali Prompt Authoring RFI

Status: draft for owner/legal/procurement review. Not sent. This document does
not authorize a purchase, contract, text delivery, or recording.

## Request

Provide a proposal to author and human-review an original Nepali (`ne-NP`)
prompt corpus for commissioned clean-TTS recording. The machine-audited
assignment plan contains 93.75 unique gross prompt hours:

| Phase | Unique prompt hours | Intended recording assignment |
| --- | ---: | --- |
| Pilot subset | 2.00 | Ten speakers, 20 gross speaker-hours |
| Base tier | 25.00 total | All 385 planned speakers |
| Core extension | 18.75 | 80 core plus 20 anchor speakers |
| Anchor extension | 50.00 | 20 anchor speakers |

Durations are planning targets, not accepted deliverables. Recalibrate from
measured speaking time and final acceptance after the 20-hour and 400-hour
recording pilots. Do not begin a later authoring phase automatically.

## Proposal Response

Return a no-text proposal first, covering:

- legal entity, direct authors, subcontractors, and review organization;
- author and reviewer Nepali proficiency, dialect coverage, and capacity;
- price and schedule by pilot, base, core-extension, and anchor-extension phase;
- originality process and every text source class;
- all machine-generation, translation, rewriting, or other automated assistance;
- duplicate, paraphrase-family, PII, safety, and train/dev/test leakage controls;
- rights chain, author compensation, confidentiality, deletion, and incident terms;
- delivery security, versioning, correction, rejection, and replacement process;
- conflicts or restrictions affecting recording, model training, TTS or synthetic
  voice, derivatives, evaluation, retention, commercial use, or distribution.

Do not send prompt text, personal data, identity documents, signed contracts, or
other sensitive material with the first response.

## Rights Terms

The final agreement and evidence package must explicitly cover:

- authorship or lawful source rights for every prompt and derivative;
- project ownership or a sufficiently broad written license for prompt copying,
  revision, recording, model training, TTS/synthetic-voice output, derivatives,
  evaluation, retention, commercial use, and intended distribution;
- author moral-right and attribution handling where applicable;
- warranties against undisclosed scraping, copied contemporary works, restricted
  government text, personal data, confidential material, and third-party claims;
- subcontractor flow-down and an auditable rights-evidence ID per prompt;
- correction, takedown, withdrawal, indemnity, and surviving model/artifact terms;
- governing law, storage and cross-border transfer terms, and legal review before
  any prompt receives a countable rights state.

Public accessibility is not permission. Nepal-government-prepared text remains
permission-required under the current rights audit. Court judgments,
administrative decisions, traditional expressions, news, and general data may
not be used merely because the Copyright Act contains a category-level
exclusion; each item still requires source, privacy, cultural, suitability, and
legal review.

## Delivery Contract

Every delivered prompt row must pass
`audio_cleaning/scripts/audit_commissioned_prompt_manifest.py` under
`audio_cleaning/docs/COMMISSIONED_PROMPT_MANIFEST.md`. Required evidence
includes exact and normalized text hashes, stable prompt/set/source revisions,
source and license references, `split_group_id`, a preassigned train/dev/test
split, and provenance-bearing human Nepali/PII/content review under the pinned
prompt-review protocol.

Exact and normalized duplicates fail. All recordings of one prompt or split
group must remain in one split, and benchmark speakers must also remain
disjoint. Delivery acceptance does not accept audio or count hours.

## Pilot Gate

The first contracted delivery is an immutable two-hour estimated subset only.
Before expanding to the 25-hour base tier, require:

- zero prompt-manifest audit issues and exact evidence hashes;
- independent legal approval of the executed authoring rights package;
- completed human language, PII, and content reviews with no machine prefill;
- a successful 10-speaker / 20-gross-hour recording pilot through rights,
  intake, physical object, transcript, quality, listening, fingerprint, dedupe,
  publisher, and benchmark audits;
- recalibrated prompt duration, rejection reasons, and final-acceptance yield.

All proposals, contracts, prompt estimates, delivered text, assignments, and
raw recordings count zero toward the 10,000-hour target until final publication
and independent audits pass.
