# Paralinguistic Pipeline — Handoff Doc

## What this is

A modular pipeline for Nepali speech audio that produces time-aligned transcripts, speaker labels, and paralinguistic event annotations (pauses, laughter, fillers, overlaps, backchannels, etc.).

Repo: `Ampixa/nepali-audio-tools`  
Pipeline root: `paralinguistic_pipeline/`

## Current architecture

```
raw audio (.wav)
       │
       ├───► 01_diarize_and_align.py        # ASR transcription (NeMo/WhisperX) + pyannote diarization
       │
       └───► 01b_force_align_transcript.py   # Force-align existing transcripts + diarization
       │
       ▼
data/interim/aligned_segments.jsonl
       │
       ▼
02_extract_events.py
  ├── pause_detection          # rule-based silence detector
  ├── audioset_detection       # AudioSet AST zero-shot NVV detector (laughter, cough, sigh, ...)
  └── paralinguistic_detection # text-based overlap / backchannel / filler / repetition detector
       │
       ▼
data/interim/events.jsonl
       │
       ▼
03_merge_annotations.py        # merges segments + events into final_annotations.jsonl
       │
       ▼
data/annotations/final_annotations.jsonl
```

Also available:

- `scripts/dashboard.py` — Streamlit dashboard to inspect waveforms, segments, words, and events.
- `scripts/run_pipeline.py` — batch runner to process many files or skip stages.
- `training/train_nvv_classifier.py` + `training/model.py` — WavLM-based classifier training skeleton.

## Key files

| File | Purpose |
|---|---|
| `config/default.yaml` | Default pipeline config (Nepali models, event detectors enabled) |
| `config/smoke_test.yaml` | CPU-friendly config with shorter pauses |
| `scripts/01_diarize_and_align.py` | Stage 1: ASR + diarization (default backend: NeMo FastConformer) |
| `scripts/asr_nemo.py` | Standalone NeMo ASR helper, runs in `.venv_nemo` |
| `scripts/01b_force_align_transcript.py` | Stage 1b: force-align transcripts with wav2vec2 + diarization |
| `scripts/02_extract_events.py` | Stage 2: pause + AudioSet + text-based paralinguistic detectors |
| `scripts/event_detectors/audioset.py` | AudioSet AST laughter/cough/breath/etc. detector |
| `scripts/event_detectors/paralinguistic.py` | Overlap / backchannel / filler / repetition detectors |
| `scripts/03_merge_annotations.py` | Stage 3: merge segments and events |
| `scripts/dashboard.py` | Streamlit inspection dashboard |
| `scripts/run_pipeline.py` | Batch / stage-select runner |
| `schemas/annotation.schema.json` | JSON schema for final annotations |
| `tests/test_schema.py` | Schema validation tests |
| `data/manifests/k2_samples_manifest.jsonl` | 5-sample manifest from K2 podcast-ASR dataset |
| `data/manifests/nvv_samples_manifest.jsonl` | Demo manifest for a public-domain laugh sample |

## Virtual environments

- Main pipeline venv: `paralinguistic_pipeline/.venv`
- NeMo ASR venv (used only by `asr_nemo.py`): `paralinguistic_pipeline/.venv_nemo`

To activate the main venv:

```bash
cd paralinguistic_pipeline
source .venv/bin/activate
```

## Common commands

Run full pipeline on a single audio file:

```bash
python scripts/01_diarize_and_align.py --audio data/raw/smoke_test.wav --device cpu
python scripts/02_extract_events.py --config config/default.yaml --device cpu
python scripts/03_merge_annotations.py --config config/default.yaml
```

Run force-alignment path on a manifest:

```bash
python scripts/run_pipeline.py \
  --config config/default.yaml \
  --stages 1b 2 3 \
  --manifest data/manifests/k2_samples_manifest.jsonl \
  --device cpu
```

Batch process everything in a directory:

```bash
python scripts/run_pipeline.py \
  --config config/default.yaml \
  --audio-dir data/raw/k2_samples_clean \
  --audio-pattern '*.wav' \
  --device cpu
```

Launch dashboard:

```bash
streamlit run scripts/dashboard.py --server.port 8501
```

Run tests:

```bash
pytest tests/ -v
```

Train WavLM classifier (CPU smoke test):

```bash
python training/train_nvv_classifier.py \
  --config training/configs/wavlm_cpu.yaml \
  --annotations data/annotations/final_annotations.jsonl \
  --device cpu
```

## What has been verified

- Stage 1 NeMo ASR works on `smoke_test.wav`.
- Stage 1b force-alignment works on K2 samples and a laugh sample.
- Stage 2 detects Pause, Overlap, Backchannel, Filler, Repetition, and (with AudioSet) Laughter, Breath, Sigh, Gasp, CoughSneezeSniff, ThroatClear.
- Stage 3 merge produces valid `final_annotations.jsonl` that passes `tests/test_schema.py`.
- Dashboard loads and displays waveforms/segments/events.
- A WavLM classifier can be trained on CPU with frozen encoder (smoke-test only; labels are currently just `Pause`).
- A real laugh sample produces a `Laughter` event (confidence ~0.71).

## Current limitations / known issues

1. **Labeled data is thin.** The only training labels available are `Pause` from rule-based detection. A real classifier needs human annotations for Laughter, Filler, Backchannel, etc.
2. **AudioSet detector is English-biased.** It works for laughter but may miss Nepali-specific fillers and backchannels. It is also sensitive to thresholds (see `audioset_detection.threshold`).
3. **Backchannel detector is conservative.** It flags only whole short segments that exactly match the lexicon (e.g., `हुन्छ`, `uh-huh`, `hmm`). It will miss backchannels embedded in longer turns.
4. **Overlap detector produces many events** because pyannote diarization sometimes emits many short overlapping segments. You may want to merge or filter these.
5. **NeMo checkpoint patching.** `asr_nemo.py` patches the `.nemo` checkpoint on first download to fix a NeMo 2.7 compatibility issue. The patched file is cached in `~/.cache/paralinguistic_pipeline/nemo_patched/`.
6. **CPU is slow for diarization/AST.** The pipeline runs on CPU but is much faster on CUDA.

## Open next steps

1. **Collect / label real Nepali paralinguistic data.** Priority classes:
   - Laughter
   - Filler (`अ`, `uh`, `um`, ...)
   - Backchannel (`हुन्छ`, `uh-huh`, ...)
   - Sigh / Gasp / Breath
   - Cut-off / Restart / Repetition
   - Code-switching markers
2. **Train a real WavLM classifier** using the labeled data (replace the `Pause`-only smoke-test model).
3. **Evaluate AudioSet threshold** on a larger labeled set and possibly tune the label map.
4. **Add emotion recognition** (e.g., arousal/valence from `audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim`).
5. **Improve overlap handling** — merge overlapping diarization segments or classify overlaps as turn-taking events.
6. **Scale batch processing** — resume, progress bars, parallel diarization, etc.

## Quick start for the next agent

1. `cd paralinguistic_pipeline && source .venv/bin/activate`
2. `pytest tests/ -v` should pass.
3. Pick a sample manifest and run:
   ```bash
   python scripts/run_pipeline.py --stages 1b 2 3 \
     --manifest data/manifests/k2_samples_manifest.jsonl --device cpu
   ```
4. Inspect outputs:
   ```bash
   cat data/interim/events.jsonl
   cat data/annotations/final_annotations.jsonl
   ```
5. For visualization: `streamlit run scripts/dashboard.py`.

## Contact / context

This work was driven by the goal of moving from raw Nepali audio to a structured, searchable annotation format for paralinguistic analysis. The default language is Nepali (`ne`) and the default ASR/alignment models are Nepali-specific.
