# Noise Remover Evaluation

This folder documents the Bible audio background-removal experiments for the
external SSD dataset. The current winner is:

```text
Mini-BS-RoFormer V2 vocals -> DeepFilterNet3 post-filter
```

The goal is to remove background music, drama bed, and hiss from Bible voice
audio while keeping speech natural enough for listening and downstream use.

## Current Verdict

`Mini-BS-RoFormer V2` is the preferred first pass based on listening tests. It
keeps the voice cleaner than the heavier BS-RoFormer result on the dashboard
samples while still removing the music/drama bed well.

`DeepFilterNet3 --pf` is the best second pass. It reduces the remaining hiss and
separation artifacts from the Mini-BS-RoFormer V2 vocal stem without damaging
speech as much as heavier filters.

Keep the intermediate Mini-BS-RoFormer V2 vocal output. It is useful for
comparison, and it makes it easy to rerun only the post-filter step if settings
change.

Full BS-RoFormer remains a fallback/comparison model, but it is no longer the
default winner.

## Limbu TTS

The Limbu G2P, dictionary tools, Piper+ training recipes, HF upload scripts, and
generated TTS samples now live in:

```text
https://github.com/Ampixa/limbu-speech-toolkit
```

The full Limbu checkpoint and sample matrix remain on Hugging Face:

```text
ampixa/limbu-piper-lifwbt
```

This repository stays focused on audio cleaning and exact-timed chunk
extraction. Use the cleaned exact-timed SSD output here as input to the Limbu
speech toolkit.

## Evaluation Pack

Dashboard:

```text
/Volumes/TRANSCEND/noiseremover_eval/index.html
```

Source audio used for the evaluation:

```text
/Volumes/TRANSCEND/bible_brain_nepal/lif/LIFWBT_Limbu/audio/LIFWBTN2DA
```

Representative samples:

```text
mat_001_060
jhn_001_045
rev_001_030
```

Each sample in the dashboard has the original clip, competing methods, vocal
stems, rejected background stems, and spectrograms.

## Methods Compared

- FFmpeg `afftdn`
- FFmpeg `anlmdn`
- FFmpeg `dialoguenhance`
- voice-band EQ baseline
- Python `noisereduce` spectral gate
- Demucs vocals/background
- FFmpeg dialogue enhance -> Demucs
- DeepFilterNet3, with and without post-filter
- DeepFilterNet3 attenuation variants
- DeepFilterNet3 -> Demucs
- Demucs -> DeepFilterNet3
- UVR/audio-separator MDX `Kim_Vocal_2.onnx`
- BS-RoFormer
- BS-RoFormer -> Demucs
- BS-RoFormer -> DeepFilterNet3 post-filter
- Mini-BS-RoFormer V2
- Mini-BS-RoFormer V2 -> DeepFilterNet3 post-filter

## Winning Pipeline

### 1. Prepare Input

Use WAV for the model handoff when possible. For a source MP3 or M4A chapter:

```bash
ffmpeg -y \
  -i input.mp3 \
  -ar 44100 \
  -ac 2 \
  input.wav
```

### 2. Run Mini-BS-RoFormer V2 On A GPU Host

Mini-BS-RoFormer V2 is a Hugging Face Transformers custom-code model:

```text
HiDolen/Mini-BS-RoFormer-V2-46.8M
```

Install the runtime in an isolated environment:

```bash
python3 -m venv .mini-bs-venv
.mini-bs-venv/bin/pip install --upgrade pip wheel
.mini-bs-venv/bin/pip install \
  torch==2.7.1 \
  torchaudio==2.7.1 \
  transformers==4.55.4 \
  librosa \
  einops \
  safetensors \
  soundfile
```

Run the model:

```bash
.mini-bs-venv/bin/python scripts/run_mini_bsroformer_v2.py \
  input.wav \
  --output-dir mini_bs_roformer_v2 \
  --batch-size 2
```

Model outputs:

```text
mini_bs_roformer_v2/mini_bs_roformer_v2_vocals.wav
mini_bs_roformer_v2/mini_bs_roformer_v2_instrumental.wav
```

The instrumental file is the rejected background stem.

### 3. Run DeepFilterNet3 Post-Filter

The Homebrew `deepFilter` command was broken locally because of a
`torchaudio` backend import issue. Use an isolated `uv` environment with pinned
Torch and Torchaudio instead:

```bash
uv run --no-project --python 3.12 \
  --with deepfilternet \
  --with torch==2.7.1 \
  --with torchaudio==2.7.1 \
  --with soundfile \
  deepFilter --pf \
  --output-dir final \
  mini_bs_roformer_v2/mini_bs_roformer_v2_vocals.wav
```

Final output:

```text
final/mini_bs_roformer_v2_vocals_DeepFilterNet3.wav
```

For dashboard naming, use:

```text
mini_bs_roformer_v2_deepfilternet3_pf.wav
```

## Runtime Notes

Remote GPU:

```text
Ubuntu 24.04
NVIDIA GeForce GTX 1650, 4 GB VRAM
PyTorch 2.7.1
Transformers 4.55.4
DeepFilterNet3
```

Dashboard timing on `g6.xlarge`/NVIDIA L4:

```text
Mini-BS-RoFormer V2 first dashboard clip: 22.61s for 25s audio
Mini-BS-RoFormer V2 cached dashboard clips: about 8.3s for 25s audio
DeepFilterNet3 post-filter: about 3.9s for 25s audio
```

Full BS-RoFormer comparison timing on `g6.xlarge`/NVIDIA L4:

```text
JHN 1: 543.29s audio -> 242s BS-RoFormer + 12s DeepFilterNet3
JHN 2: 267.15s audio -> 124s BS-RoFormer + 7s DeepFilterNet3
```

Full-chapter processing should be batched and resumable. Store outputs in a
mirrored tree, for example:

```text
/Volumes/TRANSCEND/noiseremover_outputs/mini_bs_roformer_v2_deepfilternet3_pf/
```

Skip macOS sidecar files such as `._*`.

## Suggested Batch Layout

For each source chapter:

```text
source chapter
  -> normalized wav
  -> Mini-BS-RoFormer V2 vocals
  -> DeepFilterNet3 --pf
  -> final cleaned chapter
```

Recommended artifact names:

```text
chapter.original.wav
chapter.mini_bs_roformer_v2_vocals.wav
chapter.mini_bs_roformer_v2_instrumental.wav
chapter.mini_bs_roformer_v2_deepfilternet3_pf.wav
```

Keep rejected instrumental/background stems only for sampled QA, not necessarily
for every full-batch chapter, unless disk space is intentionally allocated for
debug artifacts.

## Diarization And TTS Segment Export

After cleanup, run diarization on the final cleaned chapters to split the audio
into speaker-labeled clips for TTS data prep.

Default diarization model:

```text
pyannote/speaker-diarization-community-1
```

The script reads `HF_TOKEN` from the environment. It also loads `~/.fmw` by
default, so the token can stay out of scripts and logs.

Install the diarization runtime:

```bash
python3 -m venv .diarize-venv
.diarize-venv/bin/pip install --upgrade pip wheel
.diarize-venv/bin/pip install pyannote.audio
```

Run on cleaned audio:

```bash
.diarize-venv/bin/python scripts/run_diarize_tts_segments.py \
  /Volumes/TRANSCEND/noiseremover_outputs/mini_bs_roformer_v2_deepfilternet3_pf/*.wav \
  --out /Volumes/TRANSCEND/noiseremover_outputs/tts_segments \
  --min-duration 1.2 \
  --max-duration 14 \
  --merge-gap 0.25 \
  --sample-rate 24000
```

Outputs:

```text
tts_segments/
  rttm/
  segments/<source_stem>_<speaker_label>/*.wav
  segments.tsv
  tts_manifest.jsonl
```

`tts_manifest.jsonl` rows are shaped for downstream TTS tooling:

```json
{
  "audio_filepath": "/abs/path/to/segment.wav",
  "text": "",
  "speaker_id": "B04_JHN_001_SPEAKER_00",
  "duration": 6.24,
  "start": 42.13,
  "end": 48.37,
  "source_audio": "/abs/path/to/cleaned_chapter.wav",
  "sample_rate": 24000
}
```

By default, speaker IDs are file-scoped because pyannote speaker labels are not
guaranteed to be stable across chapters. If we later need one consistent voice
ID across all chapters, add a second pass that clusters speaker embeddings across
the exported segments and rewrites `speaker_id`.

Use `--num-speakers`, `--min-speakers`, or `--max-speakers` when a chapter has a
known speaker count. The default uses pyannote Community-1's exclusive
diarization when available, which is better for timestamp-to-transcript
reconciliation and avoids overlapped-label ambiguity in TTS manifests.

## Exact Text Pairing

The downloaded Bible Brain chapter text JSON does not contain audio timing. The
sample text rows only contain verse labels and verse text. Exact chunk-level
`audio_filepath -> text` pairs therefore need a timing source separate from the
text JSON.

Best case is Bible Brain's timestamp endpoint:

```text
/timestamps/<fileset_id>/<book>/<chapter>
```

For the Limbu sample, `LIFWBTN2DA/JHN/1` returned verse-start timestamps:

```json
{"book": "JHN", "chapter": "1", "verse_start": "1", "timestamp": 4.91}
```

The AWS sample cuts the final cleaned chapter on those verse boundaries and
writes exact verse-level rows:

```text
chunk_pairs.tsv
chunk_pairs.csv
chunk_pairs.jsonl
```

Rows with real Bible Brain timing use:

```text
text_status=exact_verse_timing_from_bible_brain
```

For Bible ids without Bible Brain timestamps, do not approximate text by
duration for TTS training. Those chapters need a forced-alignment pass. MFA can
do this when we provide a language-appropriate pronunciation dictionary and
acoustic model, or train/adapt one from the chapter audio plus transcript.
Forced alignment can then produce word timings, which can be converted back to
verse/chunk pairs.

For timestamped chapters, diarization is skipped by default because the exact
verse boundaries already provide the TTS audio/text pairs. Set
`DIARIZE_TIMED_CHAPTERS=1` only if speaker labels are needed as extra metadata.

## AWS Benchmark

For the full dataset, avoid uploading audio from the local SSD as the first
choice. Build a small benchmark bundle that includes the downloader and the
Bible Brain TSV manifest:

```bash
./scripts/prepare_aws_benchmark_bundle.sh ~/Downloads/bible_recordings.tsv
```

Bundle output:

```text
dist/noiseremover-aws-benchmark.tar.gz
```

The local AWS profile exists, but the SSO token was expired when last checked.
Refresh it before launching or managing EC2:

```bash
aws sso login --profile admin
```

Start with a `g6.xlarge` Ubuntu GPU instance. Copy the bundle to the instance:

```bash
scp dist/noiseremover-aws-benchmark.tar.gz ubuntu@EC2_HOST:
```

Run the benchmark on the instance:

```bash
ssh ubuntu@EC2_HOST
tar -xzf noiseremover-aws-benchmark.tar.gz
cd noiseremover-aws-benchmark
TARGET_SECONDS=3600 \
BIBLE_ID=LIFWBT \
AUDIO_FILESETS=LIFWBTN2DA \
BOOKS="MAT JHN REV" \
CHAPTERS="1-8" \
scripts/run_aws_mini_bsroformer_deepfilter_benchmark.sh
```

The runner downloads the selected Bible Brain audio directly on the EC2
instance, then records throughput here:

```text
~/noiseremover_aws_mini_benchmark/results/mini_benchmark.tsv
```

Use the measured `total_rtf` from that file to estimate the full run:

```text
306 audio hours * total_rtf = expected instance hours
expected instance hours * g6.xlarge hourly price = rough compute cost
```
