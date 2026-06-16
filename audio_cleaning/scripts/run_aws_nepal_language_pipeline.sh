#!/usr/bin/env bash
set -euo pipefail

# AWS production runner:
# - optionally download every Nepal Bible id from the TSV directly on EC2
# - process one or more selected Bible ids through Mini-BS-RoFormer V2,
#   DeepFilterNet3, and audio/text manifest export.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${ROOT:-$HOME/noiseremover_nepal_pipeline}"
TSV="${TSV:-$SCRIPT_DIR/../manifest/bible_recordings.tsv}"
DATA_ROOT="${DATA_ROOT:-$ROOT/bible_brain}"
OUT_ROOT="${OUT_ROOT:-$ROOT/output}"
MINI_VENV="${MINI_VENV:-$HOME/noiseremover_aws_benchmark/.deepfilter-venv}"
DIARIZE_VENV="${DIARIZE_VENV:-$HOME/noiseremover_diarize_venv}"

DOWNLOAD_ALL_NEPAL="${DOWNLOAD_ALL_NEPAL:-0}"
BIBLE_IDS="${BIBLE_IDS:-LIFWBT}"
PROCESS_BIBLE_IDS="${PROCESS_BIBLE_IDS:-$BIBLE_IDS}"
BOOKS="${BOOKS:-}"
CHAPTERS="${CHAPTERS:-}"
AUDIO_FILESETS="${AUDIO_FILESETS:-}"
MAX_AUDIO_FILESETS="${MAX_AUDIO_FILESETS:-1}"
MAX_CHAPTERS="${MAX_CHAPTERS:-0}"
MINI_BATCH_SIZE="${MINI_BATCH_SIZE:-2}"
SAMPLE_RATE="${SAMPLE_RATE:-24000}"
DEEPFILTER_CHUNK_SECONDS="${DEEPFILTER_CHUNK_SECONDS:-120}"
DEEPFILTER_CHUNK_AFTER_SECONDS="${DEEPFILTER_CHUNK_AFTER_SECONDS:-300}"
KEEP_INTERMEDIATES="${KEEP_INTERMEDIATES:-0}"
KEEP_CLEANED="${KEEP_CLEANED:-1}"
DIARIZE_TIMED_CHAPTERS="${DIARIZE_TIMED_CHAPTERS:-0}"
KEEP_DIARIZED_SEGMENTS="${KEEP_DIARIZED_SEGMENTS:-0}"
PROCESS_UNTIMED_CHAPTERS="${PROCESS_UNTIMED_CHAPTERS:-0}"
RESET_MANIFESTS="${RESET_MANIFESTS:-1}"

log() {
  printf '[%s] %s\n' "$(date -Is)" "$*"
}

require_file() {
  if [[ ! -f "$1" ]]; then
    printf 'missing required file: %s\n' "$1" >&2
    exit 1
  fi
}

contains_word() {
  local needle="$1"
  local haystack="$2"
  [[ -z "$haystack" ]] && return 1
  for word in $haystack; do
    [[ "$word" == "$needle" ]] && return 0
  done
  return 1
}

manifest_has_exact_chunk() {
  local manifest="$1"
  local bible_id="$2"
  local book_id="$3"
  local chapter="$4"
  [[ -s "$manifest" ]] || return 1
  python3 - "$manifest" "$bible_id" "$book_id" "$chapter" <<'PY'
import json
import sys

manifest, bible_id, book_id, chapter = sys.argv[1:]
try:
    chapter_int = int(chapter)
except ValueError:
    raise SystemExit(1)

with open(manifest, encoding="utf-8") as handle:
    for line in handle:
        if not line.strip():
            continue
        row = json.loads(line)
        if (
            row.get("bible_id") == bible_id
            and row.get("book_id") == book_id
            and int(row.get("chapter") or -1) == chapter_int
            and row.get("text_status") == "exact_verse_timing_from_bible_brain"
        ):
            raise SystemExit(0)
raise SystemExit(1)
PY
}

run_deepfilter() {
  local output_dir="$1"
  local input_wav="$2"
  "$MINI_VENV/bin/deepFilter" --pf \
    --output-dir "$output_dir" \
    "$input_wav"
}

duration_seconds() {
  ffprobe -v error \
    -show_entries format=duration \
    -of default=noprint_wrappers=1:nokey=1 \
    "$1"
}

float_greater_equal() {
  python3 - "$1" "$2" <<'PY'
import sys
raise SystemExit(0 if float(sys.argv[1]) >= float(sys.argv[2]) else 1)
PY
}

run_deepfilter_chunked() {
  local output_dir="$1"
  local input_wav="$2"
  local final="$output_dir/mini_bs_roformer_v2_vocals_DeepFilterNet3_pf.wav"
  local work="$output_dir/.chunked_deepfilter"
  local concat_file="$work/concat.txt"
  rm -rf "$work"
  mkdir -p "$work/segments" "$work/filtered"

  ffmpeg -hide_banner -loglevel error -y \
    -nostdin \
    -i "$input_wav" \
    -f segment \
    -segment_time "$DEEPFILTER_CHUNK_SECONDS" \
    -reset_timestamps 1 \
    "$work/segments/part_%05d.wav"

  : > "$concat_file"
  while IFS= read -r -d '' segment; do
    local segment_name
    local segment_out
    local filtered
    segment_name="$(basename "${segment%.*}")"
    segment_out="$work/filtered/$segment_name"
    mkdir -p "$segment_out"
    run_deepfilter "$segment_out" "$segment"
    filtered="$(
      find "$segment_out" -type f \( -iname '*DeepFilterNet3*.wav' -o -iname '*.wav' \) \
        ! -name '._*' \
        | sort \
        | head -1
    )"
    if [[ -z "$filtered" || ! -s "$filtered" ]]; then
      printf 'chunked DeepFilterNet3 did not produce output for %s\n' "$segment" >&2
      return 1
    fi
    python3 - "$concat_file" "$filtered" <<'PY'
import sys
from pathlib import Path

concat_file = Path(sys.argv[1])
path = Path(sys.argv[2]).resolve()
escaped = str(path).replace("'", "'\\''")
with concat_file.open("a", encoding="utf-8") as handle:
    handle.write(f"file '{escaped}'\n")
PY
  done < <(find "$work/segments" -type f -name 'part_*.wav' -print0 | sort -z)

  ffmpeg -hide_banner -loglevel error -y \
    -nostdin \
    -f concat \
    -safe 0 \
    -i "$concat_file" \
    -c copy \
    "$final"
  rm -rf "$work"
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
mkdir -p "$DATA_ROOT" "$OUT_ROOT"

download_args=(--tsv "$TSV" --out "$DATA_ROOT" --sleep 0.05 --text-types text_json text_plain)
if [[ "$DOWNLOAD_ALL_NEPAL" == "1" ]]; then
  download_args+=(--all-nepal)
else
  read -r -a bible_args <<< "$BIBLE_IDS"
  download_args+=(--bible "${bible_args[@]}")
fi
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
if [[ -n "$MAX_AUDIO_FILESETS" && "$MAX_AUDIO_FILESETS" != "0" ]]; then
  download_args+=(--max-audio-filesets "$MAX_AUDIO_FILESETS")
fi

log "downloading Bible Brain audio/text"
python3 "$SCRIPT_DIR/download_bible_brain.py" "${download_args[@]}"

chapter_pairs_jsonl="$OUT_ROOT/chapter_pairs.jsonl"
chapter_pairs_tsv="$OUT_ROOT/chapter_pairs.tsv"
chapter_pairs_csv="$OUT_ROOT/chapter_pairs.csv"
chunk_pairs_jsonl="$OUT_ROOT/chunk_pairs.jsonl"
chunk_pairs_tsv="$OUT_ROOT/chunk_pairs.tsv"
chunk_pairs_csv="$OUT_ROOT/chunk_pairs.csv"
missing_timing_jsonl="$OUT_ROOT/missing_timing_for_alignment.jsonl"
missing_timing_tsv="$OUT_ROOT/missing_timing_for_alignment.tsv"
if [[ "$RESET_MANIFESTS" == "1" ]]; then
  : > "$chapter_pairs_jsonl"
  : > "$chapter_pairs_tsv"
  : > "$chapter_pairs_csv"
  : > "$chunk_pairs_jsonl"
  : > "$chunk_pairs_tsv"
  : > "$chunk_pairs_csv"
  : > "$missing_timing_jsonl"
  printf 'audio_filepath\tbible_id\tfileset_id\tbook_id\tchapter\ttext_manifest\treason\n' > "$missing_timing_tsv"
fi

processed=0
while IFS= read -r -d '' bible_dir; do
  bible_name="$(basename "$bible_dir")"
  bible_id="${bible_name%%_*}"
  if [[ -n "$PROCESS_BIBLE_IDS" ]] && ! contains_word "$bible_id" "$PROCESS_BIBLE_IDS"; then
    continue
  fi

  log "building chapter text manifest for $bible_id"
  python3 "$SCRIPT_DIR/build_bible_text_manifest.py" "$bible_dir"
  text_manifest="$bible_dir/metadata/chapter_text_manifest.jsonl"

  mapfile -d '' -t inputs < <(
    find "$bible_dir/audio" -type f \( -iname '*.mp3' -o -iname '*.m4a' -o -iname '*.wav' \) \
      ! -name '._*' \
      -print0 \
      | sort -z
  )

  for input in "${inputs[@]}"; do
    if [[ "$MAX_CHAPTERS" != "0" && "$processed" -ge "$MAX_CHAPTERS" ]]; then
      break 2
    fi

    filename="$(basename "$input")"
    stem="${filename%.*}"
    chapter_num="${stem##*_}"
    chapter_num="$((10#$chapter_num))"
    case_dir="$OUT_ROOT/cases/$bible_id/$stem"
    mini_dir="$case_dir/mini_bs_roformer_v2"
    pf_dir="$case_dir/deepfilternet3_pf"
    diarize_dir="$case_dir/diarized_tts"
    mkdir -p "$case_dir" "$mini_dir" "$pf_dir" "$diarize_dir"

    fileset_id="$(basename "$(dirname "$(dirname "$input")")")"
    book_id="$(basename "$(dirname "$input")")"
    timing_json="$bible_dir/timing/$fileset_id/$book_id/$stem.json"
    has_timing=0
    if [[ -s "$timing_json" ]] && python3 - "$timing_json" <<'PY'
import json
import sys
rows = json.loads(open(sys.argv[1], encoding="utf-8").read())
raise SystemExit(0 if isinstance(rows, list) and len(rows) > 0 else 1)
PY
    then
      has_timing=1
    fi

    if [[ "$has_timing" == "1" ]] && manifest_has_exact_chunk "$chunk_pairs_jsonl" "$bible_id" "$book_id" "$chapter_num"; then
      log "exact chunks already present for $bible_id/$stem; skipping"
      continue
    fi

    if [[ "$has_timing" != "1" && "$PROCESS_UNTIMED_CHAPTERS" != "1" ]]; then
      log "no Bible Brain timing for $bible_id/$stem; queued for forced alignment and skipped"
      python3 - "$missing_timing_jsonl" "$missing_timing_tsv" "$input" "$bible_id" "$fileset_id" "$book_id" "$stem" "$text_manifest" <<'PY'
import csv
import json
import re
import sys
from pathlib import Path

jsonl = Path(sys.argv[1])
tsv = Path(sys.argv[2])
audio = Path(sys.argv[3]).resolve()
bible_id, fileset_id, book_id, stem, text_manifest = sys.argv[4:]
match = re.search(r"_(\d{3})$", stem)
chapter = int(match.group(1)) if match else None
row = {
    "audio_filepath": str(audio),
    "bible_id": bible_id,
    "fileset_id": fileset_id,
    "book_id": book_id,
    "chapter": chapter,
    "text_manifest": text_manifest,
    "reason": "missing_or_empty_bible_brain_timestamps",
}
with jsonl.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
with tsv.open("a", encoding="utf-8", newline="") as handle:
    writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
    writer.writerow([row["audio_filepath"], bible_id, fileset_id, book_id, chapter, text_manifest, row["reason"]])
PY
      continue
    fi

    normalized="$case_dir/input.wav"
    if [[ ! -s "$normalized" ]]; then
      log "normalizing $bible_id/$stem"
      ffmpeg -hide_banner -loglevel error -y \
        -nostdin \
        -i "$input" \
        -ar 44100 \
        -ac 2 \
        "$normalized"
    fi

    if [[ ! -s "$mini_dir/mini_bs_roformer_v2_vocals.wav" ]]; then
      log "running Mini-BS-RoFormer V2 for $bible_id/$stem"
      "$MINI_VENV/bin/python" "$SCRIPT_DIR/run_mini_bsroformer_v2.py" \
        "$normalized" \
        --output-dir "$mini_dir" \
        --batch-size "$MINI_BATCH_SIZE"
    fi

    cleaned="$(
      find "$pf_dir" -type f \( -iname '*DeepFilterNet3*.wav' -o -iname '*.wav' \) \
        ! -name '._*' \
        | sort \
        | head -1
    )"
    if [[ -z "$cleaned" || ! -s "$cleaned" ]]; then
      mini_vocals="$mini_dir/mini_bs_roformer_v2_vocals.wav"
      mini_duration="$(duration_seconds "$mini_vocals")"
      if [[ "$DEEPFILTER_CHUNK_AFTER_SECONDS" != "0" ]] && float_greater_equal "$mini_duration" "$DEEPFILTER_CHUNK_AFTER_SECONDS"; then
        log "running chunked DeepFilterNet3 post-filter for $bible_id/$stem (${mini_duration}s)"
        rm -f "$pf_dir"/*.wav
        run_deepfilter_chunked "$pf_dir" "$mini_vocals"
      else
        log "running DeepFilterNet3 post-filter for $bible_id/$stem"
        if ! run_deepfilter "$pf_dir" "$mini_vocals"; then
          log "DeepFilterNet3 full-file path failed for $bible_id/$stem; retrying chunked"
          rm -f "$pf_dir"/*.wav
          run_deepfilter_chunked "$pf_dir" "$mini_vocals"
        fi
      fi
      cleaned="$(
        find "$pf_dir" -maxdepth 1 -type f \( -iname '*DeepFilterNet3*.wav' -o -iname '*.wav' \) \
          ! -name '._*' \
          | sort \
          | head -1
      )"
      if [[ -z "$cleaned" || ! -s "$cleaned" ]]; then
        log "DeepFilterNet3 did not produce a full cleaned file for $bible_id/$stem; retrying chunked"
        rm -f "$pf_dir"/*.wav
        run_deepfilter_chunked "$pf_dir" "$mini_vocals"
      fi
      cleaned="$(
        find "$pf_dir" -maxdepth 1 -type f \( -iname '*DeepFilterNet3*.wav' -o -iname '*.wav' \) \
          ! -name '._*' \
          | sort \
          | head -1
      )"
    fi
    if [[ -z "$cleaned" ]]; then
      printf 'could not find cleaned output in %s\n' "$pf_dir" >&2
      exit 1
    fi

    log "writing text pair manifests for $bible_id/$stem"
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

    if [[ "$has_timing" == "1" ]]; then
      exact_args=(
        --cleaned-audio "$cleaned"
        --text-manifest "$text_manifest"
        --timing-json "$timing_json"
        --segments-dir "$case_dir/exact_timed_segments"
        --chunk-jsonl "$chunk_pairs_jsonl"
        --chunk-tsv "$chunk_pairs_tsv"
        --chunk-csv "$chunk_pairs_csv"
        --sample-rate "$SAMPLE_RATE"
      )
      if [[ "$DIARIZE_TIMED_CHAPTERS" == "1" ]]; then
        if [[ ! -x "$DIARIZE_VENV/bin/python" ]]; then
          printf 'missing diarization venv: %s\n' "$DIARIZE_VENV" >&2
          exit 1
        fi
        if [[ ! -s "$diarize_dir/tts_manifest.jsonl" ]]; then
          log "running pyannote diarization for $bible_id/$stem"
          "$DIARIZE_VENV/bin/python" "$SCRIPT_DIR/run_diarize_tts_segments.py" \
            "$cleaned" \
            --out "$diarize_dir" \
            --min-duration 0.8 \
            --max-duration 14 \
            --sample-rate "$SAMPLE_RATE"
        fi
        exact_args+=(--diarization-manifest "$diarize_dir/tts_manifest.jsonl")
      fi
      log "writing exact Bible Brain timed chunks for $bible_id/$stem"
      python3 "$SCRIPT_DIR/build_exact_timed_audio_text_pairs.py" "${exact_args[@]}"
      if [[ "$KEEP_DIARIZED_SEGMENTS" != "1" ]]; then
        rm -rf "$diarize_dir/segments"
      fi
    else
      if [[ ! -x "$DIARIZE_VENV/bin/python" ]]; then
        printf 'missing diarization venv: %s\n' "$DIARIZE_VENV" >&2
        exit 1
      fi
      if [[ ! -s "$diarize_dir/tts_manifest.jsonl" ]]; then
        log "running pyannote diarization for $bible_id/$stem"
        "$DIARIZE_VENV/bin/python" "$SCRIPT_DIR/run_diarize_tts_segments.py" \
          "$cleaned" \
          --out "$diarize_dir" \
          --min-duration 0.8 \
          --max-duration 14 \
          --sample-rate "$SAMPLE_RATE"
      fi
      log "no Bible Brain timing found for $bible_id/$stem; chunk text remains pending until forced alignment"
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

    if [[ "$KEEP_INTERMEDIATES" != "1" ]]; then
      rm -f "$normalized" "$mini_dir/mini_bs_roformer_v2_instrumental.wav" "$mini_dir/mini_bs_roformer_v2_vocals.wav"
    fi
    if [[ "$KEEP_CLEANED" != "1" ]]; then
      rm -f "$cleaned" "$mini_dir/mini_bs_roformer_v2_vocals.wav"
    fi

    processed=$((processed + 1))
    log "processed chapters: $processed"
  done
done < <(
  find "$DATA_ROOT" -mindepth 2 -maxdepth 2 -type d ! -name '._*' -print0 \
    | sort -z
)

log "pipeline complete; processed chapters: $processed"
log "chapter pairs: $chapter_pairs_tsv"
log "chunk pairs: $chunk_pairs_tsv"
