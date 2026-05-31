#!/usr/bin/env bash
set -euo pipefail

# Run on an Ubuntu GPU instance. The script downloads a Bible Brain sample,
# runs Mini-BS-RoFormer V2, then runs DeepFilterNet3 --pf on the vocal stem.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKDIR="${WORKDIR:-$HOME/noiseremover_aws_mini_benchmark}"
TSV="${TSV:-$SCRIPT_DIR/../manifest/bible_recordings.tsv}"
BIBLE_ID="${BIBLE_ID:-LIFWBT}"
AUDIO_FILESETS="${AUDIO_FILESETS:-}"
BOOKS="${BOOKS:-MAT JHN REV}"
CHAPTERS="${CHAPTERS:-1-8}"
TARGET_SECONDS="${TARGET_SECONDS:-3600}"
AUDIO_ROOT="${AUDIO_ROOT:-$WORKDIR/bible_brain}"
RESULT_ROOT="${RESULT_ROOT:-$WORKDIR/results}"
VENV="${VENV:-$WORKDIR/.mini-venv}"
MINI_MODEL="${MINI_MODEL:-HiDolen/Mini-BS-RoFormer-V2-46.8M}"
MINI_BATCH_SIZE="${MINI_BATCH_SIZE:-2}"
INSTALL_DEPS="${INSTALL_DEPS:-1}"
INSTALL_PYTHON_DEPS="${INSTALL_PYTHON_DEPS:-1}"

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
require_file "$SCRIPT_DIR/run_mini_bsroformer_v2.py"
require_file "$TSV"

mkdir -p "$WORKDIR" "$AUDIO_ROOT" "$RESULT_ROOT"
WORKDIR="$(realpath -m "$WORKDIR")"
AUDIO_ROOT="$(realpath -m "$AUDIO_ROOT")"
RESULT_ROOT="$(realpath -m "$RESULT_ROOT")"
TSV="$(realpath -m "$TSV")"
VENV="$(realpath -m "$VENV")"

if [[ "$INSTALL_DEPS" == "1" ]]; then
  log "installing system dependencies"
  sudo apt-get update
  sudo apt-get install -y ffmpeg python3-venv python3-pip curl jq cargo rustc
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi || true
fi

if [[ ! -x "$VENV/bin/python" ]]; then
  log "creating Mini-BS-RoFormer/DeepFilterNet venv"
  python3 -m venv "$VENV"
fi

if [[ "$INSTALL_PYTHON_DEPS" == "1" ]]; then
  "$VENV/bin/pip" install --upgrade pip wheel
  "$VENV/bin/pip" install \
    deepfilternet \
    torch==2.7.1 \
    torchaudio==2.7.1 \
    transformers==4.55.4 \
    librosa \
    einops \
    safetensors \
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
    -print \
    | sort
)

if [[ "${#all_inputs[@]}" -eq 0 ]]; then
  printf 'no input audio found under %s\n' "$AUDIO_ROOT" >&2
  exit 1
fi

selected_inputs=()
total_audio=0
for input in "${all_inputs[@]}"; do
  input="$(realpath -m "$input")"
  dur="$(duration_seconds "$input")"
  selected_inputs+=("$input")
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

selected_list="$RESULT_ROOT/selected_audio.txt"
printf '%s\n' "${selected_inputs[@]}" > "$selected_list"
log "selected ${#selected_inputs[@]} file(s), ${total_audio}s audio"

report="$RESULT_ROOT/mini_benchmark.tsv"
printf 'input\tduration_seconds\tmini_bs_seconds\tdeepfilter_seconds\ttotal_seconds\tmini_bs_rtf\ttotal_rtf\tfinal_path\n' > "$report"

for input in "${selected_inputs[@]}"; do
  stem="$(safe_stem "$input")"
  case_dir="$RESULT_ROOT/cases/$stem"
  mini_dir="$case_dir/mini_bs_roformer_v2"
  pf_dir="$case_dir/deepfilternet3_pf"
  mkdir -p "$mini_dir" "$pf_dir"

  normalized="$case_dir/input.wav"
  log "normalizing $input"
  ffmpeg -hide_banner -loglevel error -y \
    -i "$input" \
    -ar 44100 \
    -ac 2 \
    "$normalized"

  audio_seconds="$(duration_seconds "$normalized")"

  log "running Mini-BS-RoFormer V2 for $stem"
  mini_start="$(date +%s)"
  "$VENV/bin/python" "$SCRIPT_DIR/run_mini_bsroformer_v2.py" \
    "$normalized" \
    --output-dir "$mini_dir" \
    --model "$MINI_MODEL" \
    --batch-size "$MINI_BATCH_SIZE"
  mini_seconds="$(( $(date +%s) - mini_start ))"

  vocals="$mini_dir/mini_bs_roformer_v2_vocals.wav"
  if [[ ! -f "$vocals" ]]; then
    printf 'could not find Mini-BS-RoFormer vocal stem: %s\n' "$vocals" >&2
    exit 1
  fi

  log "running DeepFilterNet3 post-filter for $stem"
  df_start="$(date +%s)"
  "$VENV/bin/deepFilter" --pf \
    --output-dir "$pf_dir" \
    "$vocals"
  df_seconds="$(( $(date +%s) - df_start ))"

  final_path="$(
    find "$pf_dir" -type f \( -iname '*DeepFilterNet3*.wav' -o -iname '*.wav' \) \
      ! -name '._*' \
      | sort \
      | head -1
  )"
  total_seconds="$(( mini_seconds + df_seconds ))"
  mini_rtf="$(float_eval "$mini_seconds / $audio_seconds")"
  total_rtf="$(float_eval "$total_seconds / $audio_seconds")"

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$input" \
    "$audio_seconds" \
    "$mini_seconds" \
    "$df_seconds" \
    "$total_seconds" \
    "$mini_rtf" \
    "$total_rtf" \
    "$final_path" >> "$report"
done

log "benchmark complete: $report"
column -t -s $'\t' "$report" || cat "$report"
