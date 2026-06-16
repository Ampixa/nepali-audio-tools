# Nepali Audio Tools

Monorepo for Nepali audio processing tooling.

## Packages

### `audio_cleaning/`

Scripts and dashboards for building and auditing Nepali clean-speech datasets,
plus the original noise-removal evaluation recipes.

- `scripts/` — hundreds of audit/build/materialize/upload helpers for the
  Nepali clean-audio inventory.
- `sources/` — source lists (YouTube channels, HF candidates, etc.).
- `listen_dashboard/` — small Flask app for reviewing audio samples.
- `noise_remover_evaluation.md` — original Mini-BS-RoFormer + DeepFilterNet3
  evaluation write-up.

### `paralinguistic_pipeline/`

Audio-only pipeline for detecting non-verbal vocalizations (NVVs) and
paralinguistic events in Nepali speech: laughter, filled pauses, sighs, gasps,
cut-offs, restarts, throat clears, breaths, backchannels, and silent pauses.

- `scripts/01_diarize_and_align.py` — WhisperX ASR + pyannote speaker diarization.
- `scripts/02_extract_events.py` — SSL classifier inference + rule-based pause detection.
- `scripts/03_merge_annotations.py` — merge words/segments/events into final JSONL.
- `training/` — WavLM / wav2vec2-BERT fine-tuning skeleton for event detection.
- `schemas/annotation.schema.json` — JSON Schema for final annotation records.

See `paralinguistic_pipeline/README.md` for detailed usage.

## Repository history

This repo was renamed from `Ampixa/nepal-audio-cleaning` to
`Ampixa/nepali-audio-tools` to hold both the original cleaning tooling and the
new paralinguistic event pipeline.
