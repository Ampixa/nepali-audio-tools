#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TSV_SOURCE="${1:-$HOME/Downloads/bible_recordings.tsv}"
DIST_DIR="$ROOT/dist"
BUNDLE="$DIST_DIR/noiseremover-aws-benchmark.tar.gz"
STAGE="$(mktemp -d)"

cleanup() {
  rm -rf "$STAGE"
}
trap cleanup EXIT

if [[ ! -f "$TSV_SOURCE" ]]; then
  printf 'missing TSV manifest: %s\n' "$TSV_SOURCE" >&2
  exit 1
fi

mkdir -p "$STAGE/noiseremover-aws-benchmark/scripts" "$STAGE/noiseremover-aws-benchmark/manifest" "$DIST_DIR"

cp "$ROOT/scripts/download_bible_brain.py" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_aws_bsroformer_deepfilter_benchmark.sh" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_aws_mini_bsroformer_deepfilter_benchmark.sh" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_mini_bsroformer_v2.py" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_diarize_tts_segments.py" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/build_bible_text_manifest.py" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/build_audio_text_pairs.py" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/build_exact_timed_audio_text_pairs.py" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_aws_sample_language_pipeline.sh" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_aws_nepal_language_pipeline.sh" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_aws_nepal18_loop.sh" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$ROOT/scripts/run_nepal_audio_text_download.sh" "$STAGE/noiseremover-aws-benchmark/scripts/"
cp "$TSV_SOURCE" "$STAGE/noiseremover-aws-benchmark/manifest/bible_recordings.tsv"

chmod +x "$STAGE/noiseremover-aws-benchmark/scripts/"*.sh

tar -C "$STAGE" -czf "$BUNDLE" noiseremover-aws-benchmark

printf '%s\n' "$BUNDLE"
