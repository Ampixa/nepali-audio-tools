# Nepali TTS Vendor RFI

Status: draft, not sent. This document is a diligence request, not a purchase
order, license acceptance, or authorization to transfer audio.

## Intended Use

We are evaluating Nepali speech for a private, queryable clean-TTS corpus. The
intended processing includes speech-model training, evaluation, deduplication,
quality analysis, and retention of trained models and reproducibility records.
No vendor data will be redistributed unless a dataset-specific agreement
explicitly permits it.

## Initial Request

Please provide the following before sharing audio or raw transcript text:

1. A completed dataset-specific license or term sheet covering the exact
   proposed inventory and intended use.
2. A no-audio, no-text JSONL manifest conforming to
   `VENDOR_NO_AUDIO_MANIFEST.md`, one row per proposed single-speaker segment.
3. A field dictionary and immutable manifest revision identifier.
4. Aggregate hours and segment counts by language, channel configuration,
   transcript status, pseudonymous speaker, and self-reported gender when
   collection policy permits that field.
5. Collection, consent or lawful-basis, privacy, PII-redaction, withdrawal,
   deletion, subcontractor, and chain-of-custody documentation.
6. A description of transcript provenance, annotation process, language
   verification, quality controls, and prompt-text rights where applicable.
7. Recording-level and segment-level fingerprints that can be used to evaluate
   overlap with other offers without exchanging participant PII.

Do not include names, phone numbers, account identifiers, raw transcript text,
participant identity mappings, or audio in the initial response.

## Rights Questions

Please answer each question for the proposed dataset and identify the governing
agreement section:

- Is commercial and noncommercial speech-model training permitted?
- May trained model weights, checkpoints, and derived embeddings be retained
  and distributed without the source audio or transcripts?
- Are TTS, voice-cloning, speaker-embedding, ASR, and benchmark uses treated
  differently? List prohibited architectures or outputs.
- Is internal reproduction, quality review, fingerprinting, deduplication,
  transcription, alignment, and format conversion permitted?
- What data-retention, deletion, withdrawal, audit, and breach obligations can
  affect trained models or reproducibility records?
- Are generated voices or other outputs restricted by contributor
  recognizability? If so, provide the required test, threshold, review process,
  and remedy.
- Are dataset redistribution, bounded reviewer access, encrypted backups, and
  transfer between controlled workers permitted?
- What attribution, reporting, geographic-storage, governing-law, and
  subcontractor requirements apply?

Silence or a generic marketplace license is not treated as permission. Any
material ambiguity keeps the source at `permission_required` and zero counted
hours.

## Technical Questions

For each proposed inventory, provide:

- exact gross duration and the method used to compute it;
- sample rates, bit depths, codecs, channel layouts, and lossless-master
  availability;
- the clean single-speaker duration distribution before and after excluding
  overlap, crosstalk, music, clipping, long silence, PII, and non-Nepali speech;
- dataset-global pseudonymous speaker or call-party identifiers and per-speaker
  duration distributions;
- transcript inclusion, timing granularity, human-versus-machine origin, and
  expected word or character error measurements;
- known duplicates, derivative datasets, resampled copies, and relationships
  to other Nepali commercial or public offerings;
- proposed delivery mechanism, immutable revisions, checksums, replacement
  policy, and withdrawn-record signaling;
- pricing for a bounded evaluation sample separately from any bulk license.

## Bounded Sample Gate

A sample is requested only after the license, privacy package, and no-audio
manifest pass review. The sample must be stratified by speaker depth, gender
where available, channel configuration, transcript status, and estimated
quality. It must be small enough for an end-to-end quality, listening,
fingerprint, transcript, and overlap pilot on omac. Sample or claimed hours
remain zero until every final-acceptance gate passes.

## Lead-Specific Addenda

### InfoBay

Provide a recording-level crosswalk between the single-channel and dual-channel
offers and explain whether both 235,410-hour claims describe the same calls.
Separate sample-repository terms from the proposed full-data enterprise license.

### Defined.ai

Provide the dataset-specific Exhibit A and the transcript scope and price.
Explain how the generic DLA restriction on recognizable contributor TTS voices
applies to the intended use, and propose a contract-approved recognizability
test and threshold before any sample transfer.

### LDC-IL

Confirm in writing that speech-model training, retained trained models,
benchmarking, and intended model distribution are permitted for this specific
resource. Explain how resource removal and breach-related derivative-work
destruction obligations apply to trained models and reproducibility records.

### Pangeanic

Quote the existing 23-hour inventory separately from a rights-cleared custom
collection. For a custom collection, respond against the 48 kHz, 24-bit, mono,
lossless-master and 385-speaker plan, including female-speaker recruitment,
participant releases, prompt rights, pilot yield, and bounded production lots.

## Decision Record

For each response, pin the received documents and manifest by SHA-256, record
the reviewer and decision date, and issue a new source-policy revision. Do not
change a source from `permission_required` based on sales correspondence alone;
the executed dataset-specific terms and supporting rights evidence must control.
