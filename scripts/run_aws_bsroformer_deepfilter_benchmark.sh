#!/usr/bin/env bash
set -euo pipefail

# Run on an Ubuntu GPU instance. The script downloads a small Bible Brain sample
# directly on the instance, runs BS-RoFormer, then runs DeepFilterNet3 --pf.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKDIR="${WORKDIR:-$HOME/noiseremover_aws_benchmark}"
TSV="${TSV:-$SCRIPT_DIR/../manifest/bible_recordings.tsv}"
BIBLE_ID="${BIBLE_ID:-LIFWBT}"
AUDIO_FILESETS="${AUDIO_FILESETS:-}"
BOOKS="${BOOKS:-MAT JHN REV}"
CHAPTERS="${CHAPTERS:-1-8}"
TARGET_SECONDS="${TARGET_SECONDS:-3600}"
AUDIO_ROOT="${AUDIO_ROOT:-$WORKDIR/bible_brain}"
RESULT_ROOT="${RESULT_ROOT:-$WORKDIR/results}"
MODEL="${MODEL:-model_bs_roformer_ep_317_sdr_12.9755.ckpt}"
OUTPUT_FORMAT="${OUTPUT_FORMAT:-WAV}"
OUTPUT_BITRATE="${OUTPUT_BITRATE:-128k}"
SEGMENT_SIZE="${SEGMENT_SIZE:-128}"
OVERLAP="${OVERLAP:-4}"
BATCH_SIZE="${BATCH_SIZE:-1}"
INSTALL_DEPS="${INSTALL_DEPS:-1}"

log() {
  printf '[%s] %s\n' "$(date -Is)" "$*"
}

require_file() {
  if [[ ! -f "$1" ]]; then
    printf 'missing required file: %s\n' "$1" >&2
    exit 1
  fi
}

duration_seconds() {
  ffprobe -v error \
    -show_entries format=duration \
    -of default=noprint_wrappers=1:nokey=1 \
    "$1"
}

float_eval() {
  python3 - "$@" <<'PY'
import sys
expr = sys.argv[1]
print(f"{eval(expr, {'__builtins__': {}}, {}):.4f}")
PY
}

safe_stem() {
  basename "$1" | sed -E 's/\.[^.]+$//' | tr -c 'A-Za-z0-9._-' '_'
}

require_file "$SCRIPT_DIR/download_bible_brain.py"
require_file "$TSV"

mkdir -p "$WORKDIR" "$AUDIO_ROOT" "$RESULT_ROOT"
WORKDIR="$(realpath -m "$WORKDIR")"
AUDIO_ROOT="$(realpath -m "$AUDIO_ROOT")"
RESULT_ROOT="$(realpath -m "$RESULT_ROOT")"
TSV="$(realpath -m "$TSV")"

if [[ "$INSTALL_DEPS" == "1" ]]; then
  log "installing system dependencies"
  sudo apt-get update
  sudo apt-get install -y ffmpeg python3-venv python3-pip curl jq cargo rustc
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi || true
fi

if [[ ! -x "$WORKDIR/.venv/bin/audio-separator" ]]; then
  log "creating audio-separator venv"
  python3 -m venv "$WORKDIR/.venv"
  "$WORKDIR/.venv/bin/pip" install --upgrade pip wheel
  "$WORKDIR/.venv/bin/pip" install audio-separator==0.44.2 onnxruntime-gpu
fi

if [[ ! -x "$WORKDIR/.deepfilter-venv/bin/deepFilter" ]]; then
  log "creating DeepFilterNet venv"
  python3 -m venv "$WORKDIR/.deepfilter-venv"
  "$WORKDIR/.deepfilter-venv/bin/pip" install --upgrade pip wheel
  "$WORKDIR/.deepfilter-venv/bin/pip" install \
    deepfilternet \
    torch==2.7.1 \
    torchaudio==2.7.1 \
    soundfile
fi

log "downloading benchmark audio directly from Bible Brain"
download_args=(
  --tsv "$TSV"
  --bible "$BIBLE_ID"
  --out "$AUDIO_ROOT"
  --no-text
  --sleep 0.05
)
if [[ -n "$BOOKS" ]]; then
  read -r -a book_args <<< "$BOOKS"
  download_args+=(--books "${book_args[@]}")
fi
if [[ -n "$AUDIO_FILESETS" ]]; then
  read -r -a audio_fileset_args <<< "$AUDIO_FILESETS"
  download_args+=(--audio-filesets "${audio_fileset_args[@]}")
fi
if [[ -n "$CHAPTERS" ]]; then
  download_args+=(--chapters "$CHAPTERS")
fi
python3 "$SCRIPT_DIR/download_bible_brain.py" "${download_args[@]}"

mapfile -t all_inputs < <(
  find "$AUDIO_ROOT" -type f \( -iname '*.mp3' -o -iname '*.m4a' -o -iname '*.wav' \) \
    ! -name '._*' \
    | sort
)

if [[ "${#all_inputs[@]}" -eq 0 ]]; then
  printf 'no input audio found under %s\n' "$AUDIO_ROOT" >&2
  exit 1
fi

selected_list="$RESULT_ROOT/selected_audio.txt"
: > "$selected_list"
total_audio=0
for input in "${all_inputs[@]}"; do
  dur="$(duration_seconds "$input")"
  printf '%s\n' "$input" >> "$selected_list"
  total_audio="$(float_eval "$total_audio + $dur")"
  enough="$(python3 - "$total_audio" "$TARGET_SECONDS" <<'PY'
import sys
print(1 if float(sys.argv[1]) >= float(sys.argv[2]) else 0)
PY
)"
  if [[ "$enough" == "1" ]]; then
    break
  fi
done

log "selected $(wc -l < "$selected_list" | tr -d ' ') file(s), ${total_audio}s audio"

report="$RESULT_ROOT/benchmark.tsv"
printf 'input\tduration_seconds\tbs_roformer_seconds\tdeepfilter_seconds\ttotal_seconds\tbs_roformer_rtf\ttotal_rtf\tfinal_path\n' > "$report"

while IFS= read -r input; do
  if [[ "$input" != /* ]]; then
    if [[ -f "$HOME/$input" ]]; then
      input="$HOME/$input"
    else
      input="$(realpath -m "$input")"
    fi
  fi
  stem="$(safe_stem "$input")"
  case_dir="$RESULT_ROOT/cases/$stem"
  sep_dir="$case_dir/bs_roformer"
  pf_dir="$case_dir/deepfilternet3_pf"
  mkdir -p "$sep_dir" "$pf_dir"

  normalized="$case_dir/input.wav"
  log "normalizing $input"
  ffmpeg -hide_banner -loglevel error -y \
    -i "$input" \
    -ar 44100 \
    -ac 2 \
    "$normalized"

  audio_seconds="$(duration_seconds "$normalized")"

  log "running BS-RoFormer for $stem"
  bs_start="$(date +%s)"
  sep_cmd=(
    "$WORKDIR/.venv/bin/audio-separator"
    -m "$MODEL"
    --output_format "$OUTPUT_FORMAT"
    --output_dir "$sep_dir"
    --mdxc_segment_size "$SEGMENT_SIZE"
    --mdxc_overlap "$OVERLAP"
    --mdxc_batch_size "$BATCH_SIZE"
  )
  if [[ "$OUTPUT_FORMAT" == "MP3" ]]; then
    sep_cmd+=(--output_bitrate "$OUTPUT_BITRATE")
  fi
  sep_cmd+=("$normalized")
  "${sep_cmd[@]}"
  bs_seconds="$(( $(date +%s) - bs_start ))"

  vocals="$(
    find "$sep_dir" -type f \( -iname '*vocals*' -o -iname '*vocal*' \) \
      ! -name '._*' \
      | sort \
      | head -1
  )"
  if [[ -z "$vocals" ]]; then
    printf 'could not find BS-RoFormer vocal stem in %s\n' "$sep_dir" >&2
    exit 1
  fi

  df_input="$case_dir/bs_roformer_vocals.wav"
  if [[ "${vocals,,}" == *.wav ]]; then
    cp "$vocals" "$df_input"
  else
    ffmpeg -hide_banner -loglevel error -y \
      -i "$vocals" \
      -ar 48000 \
      -ac 1 \
      "$df_input"
  fi

  log "running DeepFilterNet3 post-filter for $stem"
  df_start="$(date +%s)"
  "$WORKDIR/.deepfilter-venv/bin/deepFilter" --pf \
    --output-dir "$pf_dir" \
    "$df_input"
  df_seconds="$(( $(date +%s) - df_start ))"

  final_path="$(
    find "$pf_dir" -type f \( -iname '*DeepFilterNet3*.wav' -o -iname '*.wav' \) \
      ! -name '._*' \
      | sort \
      | head -1
  )"
  total_seconds="$(( bs_seconds + df_seconds ))"
  bs_rtf="$(float_eval "$bs_seconds / $audio_seconds")"
  total_rtf="$(float_eval "$total_seconds / $audio_seconds")"

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$input" \
    "$audio_seconds" \
    "$bs_seconds" \
    "$df_seconds" \
    "$total_seconds" \
    "$bs_rtf" \
    "$total_rtf" \
    "$final_path" >> "$report"
done < "$selected_list"

log "benchmark complete: $report"
column -t -s $'\t' "$report" || cat "$report"
