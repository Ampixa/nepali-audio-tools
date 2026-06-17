# Paralinguistic Event Pipeline

Audio-only pipeline for detecting **non-verbal vocalizations (NVVs)** and **paralinguistic events** in speech: laughter, filled pauses ("uh"/"um"), sighs, gasps, cut-offs, restarts, throat clears, breaths, backchannels, and silent pauses.

Built for Nepali YouTube audio, but the pipeline is language-agnostic and can be fine-tuned on any language.

## What problem this solves

Spoken meaning is not just words. We want to annotate **when** speakers produce extra-linguistic sounds and **what kind** of event it is, so downstream work (prosody, emotion, involvement) has precise timestamps and labels.

## Pipeline overview

```
raw audio (.wav)
       │
       ├───► ┌─────────────────────────────────────┐
       │     │ 01_diarize_and_align.py             │
       │     │  • Nepali FastConformer ASR (NeMo)  │
       │     │  • pyannote speaker diarization     │
       │     │  • WhisperX fallback (optional)     │
       │     └─────────────────────────────────────┘
       │
       └───► ┌─────────────────────────────────────┐
             │ 01b_force_align_transcript.py       │
             │  • existing reference transcript    │
             │  • wav2vec2 CTC forced alignment    │
             │  • pyannote speaker diarization     │
             └─────────────────────────────────────┘
       │
       ▼
aligned_segments.jsonl
       │
       ▼
┌─────────────────────────────────────┐
│ 02_extract_events.py                │
│  • SSL classifier (fine-tuned)      │
│  • Rule-based pause detection       │
└─────────────────────────────────────┘
       │
       ▼
events.jsonl
       │
       ▼
┌─────────────────────────────────────┐
│ 03_merge_annotations.py             │
│  • attach events to segments        │
└─────────────────────────────────────┘
       │
       ▼
final_annotations.jsonl
```

## Repository layout

```
paralinguistic_pipeline/
├── config/default.yaml               # Global pipeline config
├── requirements.txt                  # Python dependencies
├── schemas/
│   └── annotation.schema.json        # JSON Schema for final records
├── data/
│   ├── raw/                          # Input audio
│   ├── manifests/                    # Transcript manifests (JSONL/CSV/TSV)
│   ├── interim/                      # Stage outputs
│   └── annotations/
│       └── example.jsonl             # Example final record
├── scripts/
│   ├── 01_diarize_and_align.py      # ASR transcription + diarization
│   ├── 01b_force_align_transcript.py # Force-align existing transcripts
│   ├── 02_extract_events.py
│   ├── 03_merge_annotations.py
│   └── utils.py
├── training/
│   ├── model.py                      # SSL encoder + classification head
│   ├── dataset.py                    # PyTorch dataset / collator
│   ├── train_nvv_classifier.py
│   └── configs/
│       └── wavlm_base.yaml
└── tests/
    └── test_schema.py                # pytest validation tests
```

## Installation

Requires Python 3.10+ and a CUDA-capable GPU for diarization/SSL training.

```bash
cd paralinguistic_pipeline
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Optional separate venv for the Nepali FastConformer NeMo ASR backend.
# The main pipeline calls this automatically when `asr_backend: nemo`.
python -m venv .venv_nemo
.venv_nemo/bin/pip install 'nemo_toolkit[asr]'
```

## Hugging Face access token

`pyannote/speaker-diarization-3.1` and some SSL checkpoints require gated model access. Provide a token via:

1. CLI: `--hf-token <token>`
2. Environment: `export HF_TOKEN=<token>`
3. File: `echo "HF_TOKEN=<token>" >> ~/.fmw`

## Usage

### 1. Diarize + align

Default backend uses **pyannote** diarization + the Nepali **FastConformer** ASR model
(`voidash/nepali-fastconformer-hybrid-asr`) running in `.venv_nemo`:

```bash
python scripts/01_diarize_and_align.py \
  --audio data/raw/nepali_podcast_001.wav \
  --device cuda
```

To use the WhisperX fallback instead:

```bash
python scripts/01_diarize_and_align.py \
  --audio data/raw/nepali_podcast_001.wav \
  --asr-backend whisperx \
  --device cuda
```

Output: `data/interim/aligned_segments.jsonl`

### 1b. Force-align an existing transcript

If you already have accurate transcripts, skip ASR transcription and use
CTC forced alignment to obtain word timestamps. The script can also run
pyannote diarization and assign speakers to each word.

Create a manifest (JSONL, CSV, or TSV) with at least `audio_path` and `text`:

```jsonl
{"audio_id": "nepali_podcast_001", "audio_path": "data/raw/nepali_podcast_001.wav", "text": "..."}
{"audio_id": "nepali_podcast_002", "audio_path": "data/raw/nepali_podcast_002.wav", "text": "..."}
```

For pre-segmented clips, add `start`, `end`, and optionally `speaker`:

```jsonl
{"audio_path": "data/raw/nepali_podcast_001.wav", "text": "...", "start": 12.34, "end": 18.21, "speaker": "SPEAKER_00"}
```

Run:

```bash
python scripts/01b_force_align_transcript.py \
  --manifest data/manifests/transcripts.jsonl \
  --device cuda
```

Output: `data/interim/aligned_segments.jsonl` (same schema as stage 1)

### 2. Extract events

Stage 2 combines four event sources:

1. **Rule-based pause detection** (always available)
2. **AudioSet AST detector** — zero-shot detection of laughter, breathing, gasp, sigh, cough, sneeze, sniff, throat clearing
3. **Text-based paralinguistic detector** — overlap, backchannel, filler, and repetition detection from transcripts
4. **Fine-tuned SSL classifier** (optional, for Nepali-specific fillers/backchannels)

The text-based detector is especially useful for force-aligned transcripts: it can flag
short acknowledgement tokens (`हुन्छ`, `uh-huh`, `hmm`), filled pauses (`uh`, `um`, `अ`),
overlapping speech, and immediate word repetitions without any audio model.

Run with the zero-shot / rule-based detectors enabled in `config/default.yaml`:

```bash
python scripts/02_extract_events.py --device cuda
```

With a fine-tuned classifier as well:

```bash
python scripts/02_extract_events.py \
  --classifier models/wavlm_base_nvv \
  --device cuda
```

Output: `data/interim/events.jsonl`

### 3. Merge annotations

```bash
python scripts/03_merge_annotations.py
```

Output: `data/annotations/final_annotations.jsonl`

### Batch runner

To process many files at once, drop them in `data/raw/` and run:

```bash
python scripts/run_pipeline.py --device cuda
```

Other examples:

```bash
# Run only stages 2 and 3 on existing aligned segments
python scripts/run_pipeline.py --stages 2 3 --device cuda

# Use force-alignment stage (1b) instead of ASR stage (1)
python scripts/run_pipeline.py --stages 1b 2 3 --manifest data/manifests/all.jsonl --device cuda

# Process a different directory / pattern
python scripts/run_pipeline.py --audio-dir /path/to/audio --audio-pattern '*.wav' --device cuda
```

## Fine-tuning an event classifier

There is **no public Nepali NVV dataset** yet, so the first step is local annotation.

1. Run stages 1–3 on a small batch of audio.
2. Manually label event clips (or correct pause detections) into a JSONL like:

```jsonl
{"audio_path": "data/raw/nepali_podcast_001.wav", "start": 12.34, "end": 12.52, "events": [{"type": "Filler"}]}
{"audio_path": "data/raw/nepali_podcast_001.wav", "start": 45.10, "end": 46.80, "events": [{"type": "Laughter"}]}
```

3. Train:

```bash
python training/train_nvv_classifier.py \
  --config training/configs/wavlm_base.yaml \
  --annotations data/annotations/train.jsonl \
  --device cuda
```

For CPU smoke-testing there is a small frozen-encoder config:

```bash
python training/train_nvv_classifier.py \
  --config training/configs/wavlm_cpu.yaml \
  --annotations data/annotations/final_annotations.jsonl \
  --device cpu
```

This trains only the classifier head on top of a frozen WavLM encoder and saves
the model to `models/wavlm_cpu_nvv/`. It is useful for verifying the training
loop, but real performance requires manually labeled data covering all event
classes.

Suggested starting encoders:

- `microsoft/wavlm-base-plus` (general-purpose, good for NVVs)
- `facebook/w2v-bert-2.0` (multilingual, better for low-resource languages)
- `facebook/wav2vec2-xls-r-300m` (multilingual, smaller/faster)

## Annotation schema

Each final record represents one diarized speech segment:

```json
{
  "audio_id": "nepali_podcast_001",
  "audio_path": "...",
  "speaker": "SPEAKER_00",
  "start": 12.340,
  "end": 18.210,
  "text": "...",
  "language": "ne",
  "words": [...],
  "events": [
    {"event_id": "evt_00001", "type": "Filler", "start": 12.34, "end": 12.52, "confidence": 0.81}
  ],
  "event_types": ["Filler"]
}
```

Supported event labels:

| Label | Meaning |
|-------|---------|
| `Laughter` | Laughing |
| `Filler` | Filled pause ("uh", "um", "ah", "hmm") |
| `Sigh` | Audible sigh |
| `Gasp` | Gasp or sharp inhalation |
| `ThroatClear` | Throat clearing |
| `CoughSneezeSniff` | Cough, sneeze, sniff |
| `Breath` | Audible breath |
| `Pause` | Silent pause (rule-based) |
| `CutOff` | Word/syllable cut off |
| `Restart` | False start / self-repair |
| `Backchannel` | Short listener response ("hmm", "uh-huh") |
| `OtherNVV` | Any other non-verbal vocalization |

The full JSON Schema is in `schemas/annotation.schema.json`.

## Dashboard

A small Streamlit app is included for visually checking the pipeline outputs:

```bash
streamlit run scripts/dashboard.py
```

It loads `data/annotations/final_annotations.jsonl` (or `data/interim/aligned_segments.jsonl`) and shows:

- A waveform overview with speaker segments, word boundaries, and event spans
- Filterable tables of segments, words, and events
- Playable audio clips for each segment/event

You can optionally point it at a different project root in the sidebar.

## Tests

```bash
pytest tests/
```

## Notes and caveats

- Laughter and physiological sounds (cough, breath) transfer well across languages.
- Fillers, cut-offs, and backchannels are language-specific; a small local annotation set is essential for Nepali.
- The pause detector uses an adaptive RMS threshold per segment. Tune `silence_percentile`, `min_pause_ms`, and `max_pause_ms` in `config/default.yaml` for your recording conditions.
- The default ASR backend is now a Nepali-specific FastConformer model. WhisperX remains available as a fallback via `asr_backend: whisperx`.
- The NeMo ASR helper (`scripts/asr_nemo.py`) runs inside a separate virtual environment (`.venv_nemo`) to avoid heavy dependency conflicts in the main pipeline venv.
- `scripts/01b_force_align_transcript.py` is the entry point when you already have clean transcripts. It uses CTC forced alignment, not ASR transcription, so the output timestamps respect your reference text.
- Forced alignment quality depends on transcript/audio match. Long mismatches (missing sentences, wrong audio) will produce garbage boundaries.

## References

- Nepali FastConformer ASR: https://huggingface.co/voidash/nepali-fastconformer-hybrid-asr
- Nepali wav2vec2 forced-alignment model: `gagan3012/wav2vec2-xlsr-nepali`
- AudioSet AST event detector: `MIT/ast-finetuned-audioset-10-10-0.4593`
- NVIDIA NeMo: https://github.com/NVIDIA/NeMo
- WhisperX: https://github.com/m-bain/whisperX
- pyannote.audio: https://github.com/pyannote/pyannote-audio
- WavLM: `microsoft/wavlm-base-plus`
- wav2vec 2.0 / XLS-R: `facebook/wav2vec2-xls-r-300m`
- wav2vec-BERT 2.0: `facebook/w2v-bert-2.0`
