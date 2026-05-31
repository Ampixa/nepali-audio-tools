#!/usr/bin/env bash
set -euo pipefail

# Simple one-language/one-chapter AWS sample:
# download Bible Brain audio+text, run Mini-BS-RoFormer V2, DeepFilterNet3,
# pyannote diarization, and write chapter/chunk manifests.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SAMPLE_ROOT="${SAMPLE_ROOT:-$HOME/noiseremover_sample_pipeline}"
TSV="${TSV:-$SCRIPT_DIR/../manifest/bible_recordings.tsv}"
BIBLE_ID="${BIBLE_ID:-LIFWBT}"
BOOKS="${BOOKS:-JHN}"
CHAPTERS="${CHAPTERS:-1}"
AUDIO_FILESETS="${AUDIO_FILESETS:-LIFWBTN2DA}"
DATA_ROOT="${DATA_ROOT:-$SAMPLE_ROOT/bible_brain}"
OUT_ROOT="${OUT_ROOT:-$SAMPLE_ROOT/output}"
MINI_VENV="${MINI_VENV:-$HOME/noiseremover_aws_benchmark/.deepfilter-venv}"
DIARIZE_VENV="${DIARIZE_VENV:-$HOME/noiseremover_diarize_venv}"
MINI_BATCH_SIZE="${MINI_BATCH_SIZE:-2}"
SAMPLE_RATE="${SAMPLE_RATE:-24000}"

log() {
  printf '[%s] %s\n' "$(date -Is)" "$*"
}

require_file() {
  if [[ ! -f "$1" ]]; then
    printf 'missing required file: %s\n' "$1" >&2
    exit 1
  fi
}

require_file "$SCRIPT_DIR/download_bible_brain.py"
require_file "$SCRIPT_DIR/run_mini_bsroformer_v2.py"
require_file "$SCRIPT_DIR/run_diarize_tts_segments.py"
require_file "$SCRIPT_DIR/build_bible_text_manifest.py"
require_file "$SCRIPT_DIR/build_audio_text_pairs.py"
require_file "$SCRIPT_DIR/build_exact_timed_audio_text_pairs.py"
require_file "$TSV"

if [[ ! -x "$MINI_VENV/bin/python" || ! -x "$MINI_VENV/bin/deepFilter" ]]; then
  printf 'missing Mini/DeepFilter venv: %s\n' "$MINI_VENV" >&2
  exit 1
fi
if [[ ! -x "$DIARIZE_VENV/bin/python" ]]; then
  printf 'missing diarization venv: %s\n' "$DIARIZE_VENV" >&2
  exit 1
fi

mkdir -p "$DATA_ROOT" "$OUT_ROOT"

log "downloading sample Bible Brain audio/text"
download_args=(
  --tsv "$TSV"
  --bible "$BIBLE_ID"
  --out "$DATA_ROOT"
  --sleep 0.05
)
if [[ -n "$BOOKS" ]]; then
  read -r -a book_args <<< "$BOOKS"
  download_args+=(--books "${book_args[@]}")
fi
if [[ -n "$CHAPTERS" ]]; then
  download_args+=(--chapters "$CHAPTERS")
fi
if [[ -n "$AUDIO_FILESETS" ]]; then
  read -r -a audio_fileset_args <<< "$AUDIO_FILESETS"
  download_args+=(--audio-filesets "${audio_fileset_args[@]}")
fi
python3 "$SCRIPT_DIR/download_bible_brain.py" "${download_args[@]}"

bible_dir="$(
  find "$DATA_ROOT" -mindepth 2 -maxdepth 2 -type d -name "${BIBLE_ID}_*" \
    ! -name '._*' \
    | sort \
    | head -1
)"
if [[ -z "$bible_dir" ]]; then
  printf 'could not find downloaded Bible directory for %s under %s\n' "$BIBLE_ID" "$DATA_ROOT" >&2
  exit 1
fi

log "building chapter text manifest"
python3 "$SCRIPT_DIR/build_bible_text_manifest.py" "$bible_dir"
text_manifest="$bible_dir/metadata/chapter_text_manifest.jsonl"

mapfile -t inputs < <(
  find "$bible_dir/audio" -type f \( -iname '*.mp3' -o -iname '*.m4a' -o -iname '*.wav' \) \
    ! -name '._*' \
    | sort
)
if [[ "${#inputs[@]}" -eq 0 ]]; then
  printf 'no sample input audio found under %s/audio\n' "$bible_dir" >&2
  exit 1
fi

chapter_pairs_jsonl="$OUT_ROOT/chapter_pairs.jsonl"
chapter_pairs_tsv="$OUT_ROOT/chapter_pairs.tsv"
chapter_pairs_csv="$OUT_ROOT/chapter_pairs.csv"
chunk_pairs_jsonl="$OUT_ROOT/chunk_pairs.jsonl"
chunk_pairs_tsv="$OUT_ROOT/chunk_pairs.tsv"
chunk_pairs_csv="$OUT_ROOT/chunk_pairs.csv"
: > "$chapter_pairs_jsonl"
: > "$chapter_pairs_tsv"
: > "$chapter_pairs_csv"
: > "$chunk_pairs_jsonl"
: > "$chunk_pairs_tsv"
: > "$chunk_pairs_csv"

for input in "${inputs[@]}"; do
  filename="$(basename "$input")"
  stem="${filename%.*}"
  case_dir="$OUT_ROOT/cases/$stem"
  mini_dir="$case_dir/mini_bs_roformer_v2"
  pf_dir="$case_dir/deepfilternet3_pf"
  diarize_dir="$case_dir/diarized_tts"
  mkdir -p "$case_dir" "$mini_dir" "$pf_dir" "$diarize_dir"

  log "normalizing $input"
  normalized="$case_dir/input.wav"
  ffmpeg -hide_banner -loglevel error -y \
    -i "$input" \
    -ar 44100 \
    -ac 2 \
    "$normalized"

  log "running Mini-BS-RoFormer V2 for $stem"
  "$MINI_VENV/bin/python" "$SCRIPT_DIR/run_mini_bsroformer_v2.py" \
    "$normalized" \
    --output-dir "$mini_dir" \
    --batch-size "$MINI_BATCH_SIZE"

  log "running DeepFilterNet3 post-filter for $stem"
  "$MINI_VENV/bin/deepFilter" --pf \
    --output-dir "$pf_dir" \
    "$mini_dir/mini_bs_roformer_v2_vocals.wav"

  cleaned="$(
    find "$pf_dir" -type f \( -iname '*DeepFilterNet3*.wav' -o -iname '*.wav' \) \
      ! -name '._*' \
      | sort \
      | head -1
  )"
  if [[ -z "$cleaned" ]]; then
    printf 'could not find cleaned output in %s\n' "$pf_dir" >&2
    exit 1
  fi

  log "running pyannote diarization for $stem"
  "$DIARIZE_VENV/bin/python" "$SCRIPT_DIR/run_diarize_tts_segments.py" \
    "$cleaned" \
    --out "$diarize_dir" \
    --min-duration 0.8 \
    --max-duration 14 \
    --sample-rate "$SAMPLE_RATE"

  log "writing text pair manifests for $stem"
  python3 "$SCRIPT_DIR/build_audio_text_pairs.py" \
    --cleaned-audio "$cleaned" \
    --text-manifest "$text_manifest" \
    --chunk-manifest "$diarize_dir/tts_manifest.jsonl" \
    --chapter-jsonl "$chapter_pairs_jsonl" \
    --chapter-tsv "$chapter_pairs_tsv" \
    --chapter-csv "$chapter_pairs_csv" \
    --chunk-jsonl "$chunk_pairs_jsonl" \
    --chunk-tsv "$chunk_pairs_tsv" \
    --chunk-csv "$chunk_pairs_csv" \
    --chapter-only

  fileset_id="$(basename "$(dirname "$(dirname "$input")")")"
  book_id="$(basename "$(dirname "$input")")"
  timing_json="$bible_dir/timing/$fileset_id/$book_id/$stem.json"
  if [[ -s "$timing_json" ]] && python3 - "$timing_json" <<'PY'
import json
import sys
rows = json.loads(open(sys.argv[1], encoding="utf-8").read())
raise SystemExit(0 if isinstance(rows, list) and len(rows) > 0 else 1)
PY
  then
    log "writing exact Bible Brain timed chunks for $stem"
    python3 "$SCRIPT_DIR/build_exact_timed_audio_text_pairs.py" \
      --cleaned-audio "$cleaned" \
      --text-manifest "$text_manifest" \
      --timing-json "$timing_json" \
      --diarization-manifest "$diarize_dir/tts_manifest.jsonl" \
      --segments-dir "$case_dir/exact_timed_segments" \
      --chunk-jsonl "$chunk_pairs_jsonl" \
      --chunk-tsv "$chunk_pairs_tsv" \
      --chunk-csv "$chunk_pairs_csv" \
      --sample-rate "$SAMPLE_RATE"
  else
    log "no Bible Brain timing found for $stem; chunk text remains pending until forced alignment"
    python3 "$SCRIPT_DIR/build_audio_text_pairs.py" \
      --cleaned-audio "$cleaned" \
      --text-manifest "$text_manifest" \
      --chunk-manifest "$diarize_dir/tts_manifest.jsonl" \
      --chapter-jsonl /tmp/noiseremover-unused-chapter.jsonl \
      --chapter-tsv /tmp/noiseremover-unused-chapter.tsv \
      --chapter-csv /tmp/noiseremover-unused-chapter.csv \
      --chunk-jsonl "$chunk_pairs_jsonl" \
      --chunk-tsv "$chunk_pairs_tsv" \
      --chunk-csv "$chunk_pairs_csv"
  fi
done

log "sample complete"
find "$OUT_ROOT" -type f | sort
