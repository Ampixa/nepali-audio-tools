#!/usr/bin/env python3
"""Build Piper/LJSpeech and Piper+ manifests from exact chunk pairs.

The chunk manifest comes from build_exact_timed_audio_text_pairs.py. This
script copies/resamples verse chunks into a compact dataset directory:

    out/
      metadata.csv              # Piper LJSpeech format: id|text
      manifest.tsv              # g2p Piper+ format with phones
      stats.json
      wav/*.wav                 # mono PCM wav, default 22050 Hz

For Limbu, --make-phones can use the Ampixa limbu-g2p Devanagari frontend
instead of the earlier Nepali fallback.

LIFWBT text is Limbu in Devanagari. The corpus writes spoken Limbu number words
followed by parenthesized digits, e.g. "(२३,०००)"; listening confirms those
parenthesized digits are not spoken, so the default Limbu cleaner removes them.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any


FIELDS = [
    "audio_path",
    "speaker_id",
    "gender",
    "duration_sec",
    "text",
    "phones",
    "g2p_path",
    "source",
    "bible_id",
    "book_id",
    "chapter",
    "verse",
    "original_audio",
    "text_status",
    "text_cleaning",
]


PAREN_DIGIT_RE = re.compile(r"\([^)]*[0-9०-९][^)]*\)")
JOINER_RE = re.compile("[\u200c\u200d\ufeff]")
SOFT_HYPHEN_RE = re.compile("\u00ad")


def load_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix == ".jsonl":
        rows = []
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def load_speaker_assignments(path: Path | None, column: str) -> dict[str, str]:
    if not path:
        return {}
    assignments: dict[str, str] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            audio = str(row.get("audio_filepath") or row.get("audio_path") or "")
            speaker = str(row.get(column) or "")
            if audio and speaker:
                assignments[audio] = speaker
    return assignments


def parse_prefix_map(values: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for value in values:
        if "=" not in value:
            raise SystemExit(f"--prefix-map must be FROM=TO, got: {value}")
        old, new = value.split("=", 1)
        if old:
            pairs.append((old, new))
    return pairs


def map_path(path_text: str, pairs: list[tuple[str, str]]) -> Path:
    mapped = path_text
    for old, new in pairs:
        if mapped.startswith(old):
            mapped = new + mapped[len(old):]
            break
    return Path(mapped).expanduser()


def safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_") or "utt"


def ffmpeg_resample(source: Path, target: Path, sample_rate: int, lowpass_hz: float = 0.0) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-nostdin",
        "-i",
        str(source),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
    ]
    if lowpass_hz > 0:
        cmd.extend(["-af", f"lowpass=f={lowpass_hz}"])
    cmd.extend(["-sample_fmt", "s16", str(target)])
    subprocess.run(cmd, check=True)


def load_real_nepali_g2p(g2p_root: Path):
    sys.path.insert(0, str(g2p_root))
    from real_nepali.g2p import phonemize_text  # type: ignore

    return phonemize_text


def load_limbu_devanagari_g2p(limbu_g2p_root: Path):
    sys.path.insert(0, str(limbu_g2p_root / "src"))
    sys.path.insert(0, str(limbu_g2p_root))
    from limbu_g2p import LimbuDevanagariG2P  # type: ignore

    g2p = LimbuDevanagariG2P()

    def phonemize(text: str):
        return g2p.word_to_phoneme_tokens(text)

    return phonemize


def text_to_phones(text: str, phonemize_text) -> tuple[str, Counter[str]]:
    phones: list[str] = []
    sources: Counter[str] = Counter()
    for word in phonemize_text(text):
        word_phones = list(getattr(word, "phones", []) or [])
        if not word_phones:
            continue
        if phones:
            phones.append("|")
        phones.extend(word_phones)
        sources[str(getattr(word, "source", "unknown"))] += 1
    return " ".join(phones), sources


def limbu_text_to_phones(text: str, phonemize_text) -> tuple[str, Counter[str]]:
    phones = phonemize_text(text)
    return " ".join(phones), Counter({"limbu_devanagari_v1": 1 if phones else 0})


def clean_lifwbt_text(text: str) -> tuple[str, dict[str, Any]]:
    removed_digits = PAREN_DIGIT_RE.findall(text)
    cleaned = PAREN_DIGIT_RE.sub(" ", text)
    removed_joiners = len(JOINER_RE.findall(cleaned))
    cleaned = JOINER_RE.sub("", cleaned)
    removed_soft_hyphens = len(SOFT_HYPHEN_RE.findall(cleaned))
    cleaned = SOFT_HYPHEN_RE.sub("", cleaned)
    cleaned = " ".join(cleaned.split())
    info = {
        "cleaner": "lifwbt_devanagari_v1",
        "removed_parenthesized_digits": removed_digits,
        "removed_joiners": removed_joiners,
        "removed_soft_hyphens": removed_soft_hyphens,
    }
    return cleaned, info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunk-manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bible-id", default="")
    parser.add_argument("--sample-rate", type=int, default=22050)
    parser.add_argument(
        "--lowpass-hz",
        type=float,
        default=0.0,
        help="Optional ffmpeg low-pass cutoff before writing training wavs, useful for persistent high-frequency hiss.",
    )
    parser.add_argument("--min-duration", type=float, default=0.5)
    parser.add_argument("--max-duration", type=float, default=20.0)
    parser.add_argument("--max", type=int, default=0)
    parser.add_argument("--speaker-id", default="limbu_bible_voice")
    parser.add_argument(
        "--speaker-assignment-tsv",
        type=Path,
        help="Optional TSV mapping source audio_filepath to a speaker cluster.",
    )
    parser.add_argument(
        "--speaker-assignment-column",
        default="speaker_cluster",
        help="Column to read from --speaker-assignment-tsv.",
    )
    parser.add_argument("--gender", default="")
    parser.add_argument("--source", default="noiseremover_exact_chunks")
    parser.add_argument("--prefix-map", action="append", default=[])
    parser.add_argument("--make-phones", action="store_true")
    parser.add_argument(
        "--phone-backend",
        choices=["real_nepali", "limbu_devanagari"],
        default="limbu_devanagari",
        help="Phone backend used with --make-phones.",
    )
    parser.add_argument(
        "--text-cleaner",
        choices=["none", "lifwbt_devanagari"],
        default="lifwbt_devanagari",
        help="Text cleanup before metadata/G2P. Default removes unspoken LIFWBT parenthesized digits.",
    )
    parser.add_argument(
        "--g2p-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="Path to parent g2p repo containing real_nepali/",
    )
    parser.add_argument(
        "--limbu-g2p-root",
        type=Path,
        default=Path("/Users/cdjk/github/ampixa/limbu-g2p"),
        help="Path to Ampixa limbu-g2p checkout.",
    )
    args = parser.parse_args()

    rows = load_rows(args.chunk_manifest)
    speaker_assignments = load_speaker_assignments(args.speaker_assignment_tsv, args.speaker_assignment_column)
    prefix_pairs = parse_prefix_map(args.prefix_map)
    phonemize_text = None
    if args.make_phones and args.phone_backend == "real_nepali":
        phonemize_text = load_real_nepali_g2p(args.g2p_root)
    elif args.make_phones and args.phone_backend == "limbu_devanagari":
        phonemize_text = load_limbu_devanagari_g2p(args.limbu_g2p_root)

    args.out.mkdir(parents=True, exist_ok=True)
    wav_dir = args.out / "wav"
    metadata_path = args.out / "metadata.csv"
    manifest_path = args.out / "manifest.tsv"
    stats_path = args.out / "stats.json"

    kept = 0
    skipped = Counter()
    total_duration = 0.0
    g2p_sources: Counter[str] = Counter()
    cleaning_stats: Counter[str] = Counter()

    with metadata_path.open("w", encoding="utf-8", newline="") as meta_handle, manifest_path.open(
        "w", encoding="utf-8", newline=""
    ) as manifest_handle:
        manifest_writer = csv.DictWriter(manifest_handle, fieldnames=FIELDS, delimiter="\t", lineterminator="\n")
        manifest_writer.writeheader()

        for row in rows:
            if args.bible_id and row.get("bible_id") != args.bible_id:
                continue
            if row.get("text_status") and row.get("text_status") != "exact_verse_timing_from_bible_brain":
                skipped["text_status"] += 1
                continue
            raw_text = " ".join(str(row.get("text") or "").split())
            cleaning_info: dict[str, Any] = {"cleaner": "none"}
            if args.text_cleaner == "lifwbt_devanagari" and row.get("bible_id") == "LIFWBT":
                text, cleaning_info = clean_lifwbt_text(raw_text)
                cleaning_stats["rows_cleaned"] += 1
                cleaning_stats["removed_parenthesized_digit_groups"] += len(
                    cleaning_info["removed_parenthesized_digits"]
                )
                cleaning_stats["removed_joiners"] += int(cleaning_info["removed_joiners"])
                cleaning_stats["removed_soft_hyphens"] += int(cleaning_info["removed_soft_hyphens"])
            else:
                text = raw_text
            if not text:
                skipped["empty_text"] += 1
                continue
            try:
                duration = float(row.get("duration") or row.get("duration_sec") or 0.0)
            except ValueError:
                skipped["bad_duration"] += 1
                continue
            if duration < args.min_duration or duration > args.max_duration:
                skipped["duration_filter"] += 1
                continue

            source_audio = map_path(str(row.get("audio_filepath") or ""), prefix_pairs)
            if not source_audio.exists():
                skipped["missing_audio"] += 1
                continue
            speaker_id = (
                speaker_assignments.get(str(row.get("audio_filepath") or ""))
                or speaker_assignments.get(str(source_audio))
                or speaker_assignments.get(str(source_audio.resolve()))
                or str(row.get("speaker_id") or "")
                or args.speaker_id
            )

            utt_id = safe_id(
                "_".join(
                    [
                        str(row.get("bible_id") or "bible"),
                        str(row.get("book_id") or "book"),
                        f"{int(row.get('chapter') or 0):03d}",
                        safe_id(str(row.get("verse") or kept + 1)),
                        f"{kept + 1:06d}",
                    ]
                )
            )
            target_audio = wav_dir / f"{utt_id}.wav"
            ffmpeg_resample(source_audio, target_audio, args.sample_rate, args.lowpass_hz)

            phones = ""
            if phonemize_text is not None:
                if args.phone_backend == "limbu_devanagari":
                    phones, source_counts = limbu_text_to_phones(text, phonemize_text)
                else:
                    phones, source_counts = text_to_phones(text, phonemize_text)
                g2p_sources.update(source_counts)
                if not phones:
                    skipped["empty_phones"] += 1
                    target_audio.unlink(missing_ok=True)
                    continue

            meta_handle.write(f"{utt_id}|{text}\n")
            manifest_writer.writerow(
                {
                    "audio_path": str(target_audio.resolve()),
                    "speaker_id": speaker_id,
                    "gender": args.gender,
                    "duration_sec": f"{duration:.3f}",
                    "text": text,
                    "phones": phones,
                    "g2p_path": args.phone_backend if phones else "",
                    "source": args.source,
                    "bible_id": row.get("bible_id", ""),
                    "book_id": row.get("book_id", ""),
                    "chapter": row.get("chapter", ""),
                    "verse": row.get("verse", ""),
                    "original_audio": str(source_audio),
                    "text_status": row.get("text_status", ""),
                    "text_cleaning": json.dumps(cleaning_info, ensure_ascii=False, sort_keys=True),
                }
            )
            kept += 1
            total_duration += duration
            if args.max and kept >= args.max:
                break

    stats = {
        "chunk_manifest": str(args.chunk_manifest),
        "out": str(args.out),
        "kept": kept,
        "hours": round(total_duration / 3600.0, 4),
        "sample_rate": args.sample_rate,
        "lowpass_hz": args.lowpass_hz,
        "skipped": dict(skipped),
        "g2p_sources": dict(g2p_sources),
        "text_cleaner": args.text_cleaner,
        "phone_backend": args.phone_backend if args.make_phones else "",
        "cleaning_stats": dict(cleaning_stats),
        "warning": "phones use real_nepali Devanagari fallback, not a Limbu-specific G2P"
        if args.make_phones and args.phone_backend == "real_nepali"
        else "",
    }
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if kept else 1


if __name__ == "__main__":
    raise SystemExit(main())
