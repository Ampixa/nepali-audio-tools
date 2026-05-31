# Limbu Piper Training Recipes

This document records the reproducible recipes used for the Limbu Bible audio
cleanup and Piper+ TTS training runs. Large generated datasets and checkpoints
live on the SSD, AWS, and Hugging Face. GitHub keeps only scripts, manifests,
recipes, and small generated samples.

## Current Artifacts

- Local project root: `/Users/cdjk/github/llm/g2p/noiseremover`
- Cleaned SSD data: `/Volumes/TRANSCEND/noiseremover_nepal18_timed_pipeline`
- AWS training instance: `g2p-piper-train` / `i-0023dc643e01e3bd6`
- HF model repo: `ampixa/limbu-piper-lifwbt`
- GitHub sample pack: `noiseremover/samples/limbu_piper_sub00_03_best`

## Audio Cleanup Recipe

The selected denoising pipeline is:

```text
Mini-BS-RoFormer V2 vocals -> DeepFilterNet3 post-filter
```

Mini-BS-RoFormer V2:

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

.mini-bs-venv/bin/python scripts/run_mini_bsroformer_v2.py \
  input.wav \
  --output-dir mini_bs_roformer_v2 \
  --batch-size 2
```

DeepFilterNet3 post-filter:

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

For the Nepal 18-language batch, the exact verse-timed output landed on the
SSD under:

```text
/Volumes/TRANSCEND/noiseremover_nepal18_timed_pipeline
```

The exact-timed language list was:

```text
APHWBT GVRWBT KYVDPI LIFWBT NEWNCL NPIDPI SUZWBT TAJWBT THLDPI THRIEM
```

The languages without Bible Brain timestamps were:

```text
DHIDPI KLENLI LBRWBT NPIBIB RAVFUL RJSMTS THLWYI XSRXSR
```

## Limbu Speaker Recipe

The first ECAPA pass showed that the apparent `spk00` set was still mixed. The
usable single cluster was therefore split again into tighter subclusters.

Create ECAPA speaker clusters from exact verse chunks:

```bash
python3 scripts/cluster_limbu_speakers.py \
  --manifest /Volumes/TRANSCEND/noiseremover_nepal18_timed_pipeline/output/chunk_pairs.tsv \
  --out-dir speaker_cluster_limbu/ecapa_lifwbt_3spk \
  --bible-id LIFWBT \
  --prefix-map /home/ubuntu/noiseremover_nepal18_timed_pipeline=/Volumes/TRANSCEND/noiseremover_nepal18_timed_pipeline \
  --num-speakers 3
```

Filter the relaxed clean manifest:

```bash
python3 scripts/filter_limbu_training_manifest.py \
  --manifest speaker_cluster_limbu/ecapa_lifwbt_3spk/chunk_pairs.speaker_clustered.tsv \
  --out-dir speaker_cluster_limbu/ecapa_lifwbt_3spk/train_clean_v2_relaxed \
  --speakers spk00 spk01 \
  --min-duration 3 \
  --max-duration 14 \
  --min-block-duration 10 \
  --min-block-chunks 2 \
  --drop-worst-shrill-fraction 0.15
```

Build the first spk00-only Piper source dataset with a 9 kHz low-pass:

```bash
python3 scripts/build_piper_dataset_from_chunks.py \
  --chunk-manifest speaker_cluster_limbu/ecapa_lifwbt_3spk/train_clean_v2_spk00_only/chunk_pairs.train_clean.tsv \
  --out speaker_cluster_limbu/ecapa_lifwbt_3spk/piper_dataset_clean_v2_spk00_lowpass9k \
  --bible-id LIFWBT \
  --prefix-map /home/ubuntu/noiseremover_nepal18_timed_pipeline=/Volumes/TRANSCEND/noiseremover_nepal18_timed_pipeline \
  --make-phones \
  --phone-backend limbu_devanagari \
  --limbu-g2p-root /Users/cdjk/github/ampixa/limbu-g2p \
  --lowpass-hz 9000 \
  --source noiseremover_exact_chunks_spk00_clean_v2
```

Subcluster that spk00 dataset:

```bash
python3 scripts/subcluster_piper_speakers.py \
  --manifest speaker_cluster_limbu/ecapa_lifwbt_3spk/piper_dataset_clean_v2_spk00_lowpass9k/manifest.tsv \
  --embeddings speaker_cluster_limbu/ecapa_lifwbt_3spk/full_embeddings.npz \
  --out speaker_cluster_limbu/ecapa_lifwbt_3spk/piper_dataset_clean_v2_spk00_lowpass9k/manifest.subclusters8.tsv \
  --report speaker_cluster_limbu/ecapa_lifwbt_3spk/piper_dataset_clean_v2_spk00_lowpass9k/subclusters8_report.json \
  --speaker-prefix spk00 \
  --num-subclusters 8 \
  --prefix-map /Volumes/TRANSCEND/noiseremover_nepal18_timed_pipeline=/home/ubuntu/noiseremover_nepal18_timed_pipeline
```

The selected multi-speaker training subset was `spk00_sub00` through
`spk00_sub03`:

| Speaker | Utterances | Hours |
| --- | ---: | ---: |
| `spk00_sub00` | 1,241 | 3.2608 |
| `spk00_sub01` | 568 | 1.4983 |
| `spk00_sub02` | 486 | 1.3379 |
| `spk00_sub03` | 392 | 1.0443 |
| Total | 2,687 | 7.1413 |

## Multi-Speaker Source Dataset

The AWS preprocessor reads `audio_path` literally, so the training source
manifest must contain the remote AWS path before upload:

```bash
SRC="speaker_cluster_limbu/ecapa_lifwbt_3spk/piper_dataset_clean_v2_spk00_lowpass9k"
OUT="speaker_cluster_limbu/ecapa_lifwbt_3spk/piper_dataset_clean_v2_sub00_03_lowpass9k"
REMOTE="/home/ubuntu/limbu_piper/training/lifwbt_sub00_03/source"

rm -rf "$OUT"
mkdir -p "$OUT/wav"
awk -F'\t' -v OFS='\t' -v remote="$REMOTE" '
  NR==1 {print; next}
  $2 ~ /^spk00_sub0[0-3]$/ {
    n=split($1, parts, "/");
    $1=remote "/wav/" parts[n];
    print
  }
' "$SRC/manifest.subclusters8.tsv" > "$OUT/manifest.tsv"

awk -F'\t' 'NR>1 {n=split($1, parts, "/"); print parts[n]}' \
  "$OUT/manifest.tsv" > "$OUT/wav_files.txt"

rsync -a --files-from="$OUT/wav_files.txt" "$SRC/wav/" "$OUT/wav/"
cp "$SRC/subclusters8_report.json" "$OUT/"
```

## AWS Training Recipe

Start the existing training instance:

```bash
aws ec2 start-instances \
  --profile playaround \
  --region us-east-1 \
  --instance-ids i-0023dc643e01e3bd6

aws ec2 wait instance-running \
  --profile playaround \
  --region us-east-1 \
  --instance-ids i-0023dc643e01e3bd6
```

Sync the source dataset and scripts:

```bash
EC2_HOST=3.238.139.248
KEY=~/.ssh/piper-tts-training.pem

ssh -i "$KEY" ubuntu@"$EC2_HOST" \
  'mkdir -p /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/source /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/logs'

rsync -az --delete -e "ssh -i $KEY" \
  speaker_cluster_limbu/ecapa_lifwbt_3spk/piper_dataset_clean_v2_sub00_03_lowpass9k/ \
  ubuntu@"$EC2_HOST":/home/ubuntu/limbu_piper/training/lifwbt_sub00_03/source/

rsync -az -e "ssh -i $KEY" \
  scripts/piper_preprocess_limbu.py \
  scripts/run_limbu_piper_train_remote.sh \
  scripts/render_limbu_piper_eval.py \
  scripts/upload_limbu_hf_last5.py \
  ubuntu@"$EC2_HOST":/home/ubuntu/limbu_piper/scripts/
```

Preprocess on the instance:

```bash
ssh -i "$KEY" ubuntu@"$EC2_HOST" '
set -euo pipefail
mkdir -p /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/{dataset,cache,logs}
cd /home/ubuntu/limbu_piper
source /opt/pytorch/bin/activate
python scripts/piper_preprocess_limbu.py \
  --manifest /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/source/manifest.tsv \
  --out-dir /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/dataset \
  --cache-dir /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/cache \
  --base-config /home/ubuntu/checkpoints/piper-plus-base/config.json \
  --dataset-name lifwbt_sub00_03 \
  --sample-rate 22050 \
  --audio-quality medium \
  --num-symbols 173 \
  --language-code lif \
  2>&1 | tee /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/logs/preprocess.log
'
```

Expected preprocess result:

```text
Wrote 2687 entries to dataset.jsonl; failures=0
num_speakers=4
speaker_id_map={
  "spk00_sub00": 0,
  "spk00_sub01": 1,
  "spk00_sub02": 2,
  "spk00_sub03": 3
}
```

Launch the training wrapper in tmux:

```bash
ssh -i "$KEY" ubuntu@"$EC2_HOST" 'bash -s' <<'REMOTE'
set -euo pipefail
cd /home/ubuntu/limbu_piper
cat > /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/run_train_tmux.sh <<'SH'
#!/usr/bin/env bash
set -o pipefail
cd /home/ubuntu/limbu_piper
DATASET_DIR=/home/ubuntu/limbu_piper/training/lifwbt_sub00_03/dataset \
TRAIN_ROOT=/home/ubuntu/limbu_piper/training/lifwbt_sub00_03 \
PIPER_SRC=/home/ubuntu/piper-plus-work/piper-plus/src/python \
BASE_CKPT=/home/ubuntu/checkpoints/piper-plus-base/model.ckpt \
TRANSPLANT=/home/ubuntu/g2p/scripts/transplant_piper_plus_base.py \
MAX_EPOCHS=250 \
BATCH_SIZE=12 \
AUTO_STOP=1 \
WANDB_MODE=disabled \
./scripts/run_limbu_piper_train_remote.sh 2>&1 | tee /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/logs/train_wrapper.log
SH
chmod +x /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/run_train_tmux.sh
tmux new -d -s limbu_piper_sub00_03 /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/run_train_tmux.sh
REMOTE
```

The wrapper creates a target 4-speaker template checkpoint, transplants Piper+
base weights into it, trains with `PIPER_UNFREEZE_DP=1`, and shuts down the
instance when the command exits.

## HF Upload Recipe

The scoped uploader keeps the current best checkpoint and samples plus the last
five stable checkpoints and their samples. It does not re-upload old large files
once a tag is recorded.

```bash
ssh -i "$KEY" ubuntu@"$EC2_HOST" 'bash -s' <<'REMOTE'
set -euo pipefail
cd /home/ubuntu/limbu_piper
mkdir -p /home/ubuntu/limbu_piper/hf_artifacts_sub00_03_last5
tmux new -d -s limbu_hf_last5_sub00_03 \
  'bash -lc "/home/ubuntu/limbu_piper/hf_artifacts_sub00_03_last5/run_upload_watch.sh 2>&1 | tee -a /home/ubuntu/limbu_piper/hf_artifacts_sub00_03_last5/upload_watch.log"'
REMOTE
```

The watch script content:

```bash
#!/usr/bin/env bash
set -euo pipefail
cd /home/ubuntu/limbu_piper
source /opt/pytorch/bin/activate
python -u scripts/upload_limbu_hf_last5.py \
  --repo-id ampixa/limbu-piper-lifwbt \
  --run-dir /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/run_warmstart_001 \
  --dataset-config /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/dataset/config.json \
  --source-manifest /home/ubuntu/limbu_piper/training/lifwbt_sub00_03/source/manifest.tsv \
  --artifact-dir /home/ubuntu/limbu_piper/hf_artifacts_sub00_03_last5 \
  --eval-manifest /home/ubuntu/limbu_piper/hf_artifacts_sub00_03_last5/eval_manifest.tsv \
  --render-script /home/ubuntu/limbu_piper/scripts/render_limbu_piper_eval.py \
  --last-n 5 \
  --stable-sec 120 \
  --num-eval-samples 4 \
  --render-device cpu \
  --watch \
  --interval-sec 600
```

The final confirmed HF state before instance shutdown was:

```text
best: epoch-0229-step-101200
last uploaded: epoch-0199, epoch-0209, epoch-0219, epoch-0229, epoch-0239
```

The instance shut down before a final epoch 249 upload cycle. To capture the
final checkpoint, restart the instance, run `scripts/upload_limbu_hf_last5.py`
once without `--watch`, and stop the instance again.

## Repository Naming Note

The local path `/Users/cdjk/github/llm/g2p` and the historical `g2p` label no
longer describe the project. The repo now contains text normalization, TTS
training, ASR experiments, noise removal, and deployment artifacts. Rename the
GitHub repo and local directory once a final name is chosen. Suggested names:

- `nepali-tts-lab`
- `ampixa-voice-lab`
- `nepal-speech-toolkit`

Do not rename package imports blindly; scripts still reference paths such as
`/home/ubuntu/g2p/scripts/transplant_piper_plus_base.py` on the training image.
