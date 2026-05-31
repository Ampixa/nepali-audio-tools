#!/usr/bin/env python3
"""Build a cleaner Limbu training manifest from speaker-clustered chunks.

The input is usually chunk_pairs.speaker_clustered.tsv from
cluster_limbu_speakers.py. This script:

- keeps only selected speaker clusters,
- groups consecutive same-speaker chunks into chapter-local speaker blocks,
- rejects short/unstable speaker blocks and optional block-edge chunks,
- computes simple high-frequency noise metrics from low-energy frames, and
- drops the worst shrill/noisy fraction per speaker.

It does not change text or timestamps.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf


@dataclass
class Item:
    row_number: int
    row: dict[str, str]
    local_audio: Path
    duration: float
    start: float
    end: float
    speaker: str
    source_audio: str
    block_id: str = ""
    block_index: int = 0
    block_chunks: int = 0
    block_duration: float = 0.0
    chapter_speaker_count: int = 0
    edge_distance: int = 0
    quality: dict[str, float] | None = None
    reject_reason: str = ""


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
            mapped = new + mapped[len(old) :]
            break
    return Path(mapped).expanduser()


def load_items(args: argparse.Namespace) -> tuple[list[str], list[Item], Counter[str]]:
    fields: list[str] = []
    skipped: Counter[str] = Counter()
    items: list[Item] = []
    prefix_pairs = parse_prefix_map(args.prefix_map)
    allowed = set(args.speakers)

    with args.manifest.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise SystemExit(f"empty manifest: {args.manifest}")
        fields = list(reader.fieldnames)
        for row_number, row in enumerate(reader, start=2):
            if args.bible_id and row.get("bible_id") != args.bible_id:
                skipped["bible_id"] += 1
                continue
            if row.get("text_status") and row.get("text_status") != "exact_verse_timing_from_bible_brain":
                skipped["text_status"] += 1
                continue
            speaker = str(row.get("speaker_id") or "")
            if not speaker:
                skipped["missing_speaker"] += 1
                continue
            if allowed and speaker not in allowed:
                skipped["speaker_filter"] += 1
                continue
            try:
                duration = float(row.get("duration") or row.get("duration_sec") or 0.0)
                start = float(row.get("start") or 0.0)
                end = float(row.get("end") or start + duration)
            except ValueError:
                skipped["bad_time"] += 1
                continue
            if duration < args.min_duration or duration > args.max_duration:
                skipped["duration_filter"] += 1
                continue
            audio_text = str(row.get("audio_filepath") or row.get("audio_path") or "")
            if not audio_text:
                skipped["missing_audio_field"] += 1
                continue
            local_audio = map_path(audio_text, prefix_pairs)
            if not local_audio.exists():
                skipped["missing_audio_file"] += 1
                continue
            source_audio = str(row.get("source_audio") or "")
            items.append(
                Item(
                    row_number=row_number,
                    row=row,
                    local_audio=local_audio,
                    duration=duration,
                    start=start,
                    end=end,
                    speaker=speaker,
                    source_audio=source_audio,
                )
            )
    return fields, items, skipped


def assign_blocks(items: list[Item], max_gap: float) -> list[dict[str, Any]]:
    by_chapter: dict[tuple[str, str, str, str], list[Item]] = defaultdict(list)
    for item in items:
        key = (
            item.row.get("bible_id", ""),
            item.row.get("book_id", ""),
            item.row.get("chapter", ""),
            item.source_audio,
        )
        by_chapter[key].append(item)

    block_rows: list[dict[str, Any]] = []
    for key, group in sorted(by_chapter.items()):
        group.sort(key=lambda item: (item.start, item.end, item.row.get("verse", "")))
        chapter_speakers = {item.speaker for item in group}
        current: list[Item] = []
        block_index = 0

        def flush(block: list[Item]) -> None:
            nonlocal block_index
            if not block:
                return
            speaker = block[0].speaker
            duration = sum(item.duration for item in block)
            block_id = f"{key[0]}_{key[1]}_{int(key[2] or 0):03d}_{block_index:03d}_{speaker}"
            for offset, item in enumerate(block):
                item.block_id = block_id
                item.block_index = block_index
                item.block_chunks = len(block)
                item.block_duration = duration
                item.chapter_speaker_count = len(chapter_speakers)
                item.edge_distance = min(offset, len(block) - 1 - offset)
            block_rows.append(
                {
                    "block_id": block_id,
                    "bible_id": key[0],
                    "book_id": key[1],
                    "chapter": key[2],
                    "speaker_id": speaker,
                    "chunks": len(block),
                    "duration": round(duration, 3),
                    "start": round(block[0].start, 3),
                    "end": round(block[-1].end, 3),
                    "chapter_speaker_count": len(chapter_speakers),
                }
            )
            block_index += 1

        previous: Item | None = None
        for item in group:
            gap = item.start - previous.end if previous else 0.0
            if previous and (item.speaker != previous.speaker or gap > max_gap):
                flush(current)
                current = []
            current.append(item)
            previous = item
        flush(current)
    return block_rows


def audio_quality(path: Path, high_freq: float, frame_size: int, hop_size: int) -> dict[str, float]:
    audio, sample_rate = sf.read(str(path), always_2d=True, dtype="float32")
    signal = np.mean(audio, axis=1)
    if signal.size == 0:
        return {
            "rms_dbfs": -120.0,
            "peak_dbfs": -120.0,
            "clipping_fraction": 0.0,
            "hf_ratio_all": 0.0,
            "hf_ratio_low": 0.0,
            "tonal_peak_low": 0.0,
            "shrill_score": 0.0,
        }

    peak = float(np.max(np.abs(signal)))
    rms = float(np.sqrt(np.mean(np.square(signal)) + 1e-12))
    peak_dbfs = 20.0 * math.log10(max(peak, 1e-8))
    rms_dbfs = 20.0 * math.log10(max(rms, 1e-8))
    clipping_fraction = float(np.mean(np.abs(signal) >= 0.999))

    if signal.size < frame_size:
        pad = frame_size - signal.size
        signal = np.pad(signal, (0, pad))
    frame_count = 1 + max(0, (signal.size - frame_size) // hop_size)
    frames = np.lib.stride_tricks.sliding_window_view(signal, frame_size)[::hop_size][:frame_count]
    window = np.hanning(frame_size).astype(np.float32)
    frames = frames * window
    frame_rms = np.sqrt(np.mean(np.square(frames), axis=1) + 1e-12)
    spectra = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freqs = np.fft.rfftfreq(frame_size, d=1.0 / sample_rate)
    total_mask = (freqs >= 80.0) & (freqs <= min(sample_rate / 2.0, 11000.0))
    high_mask = freqs >= high_freq
    if not np.any(total_mask) or not np.any(high_mask):
        hf_ratio_all = hf_ratio_low = tonal_peak_low = 0.0
    else:
        low_threshold = float(np.quantile(frame_rms, 0.25))
        low_frames = frame_rms <= low_threshold
        if int(np.sum(low_frames)) < 2:
            low_frames = np.ones_like(frame_rms, dtype=bool)

        total_all = float(np.mean(np.sum(spectra[:, total_mask], axis=1)) + 1e-12)
        high_all = float(np.mean(np.sum(spectra[:, high_mask], axis=1)))
        hf_ratio_all = high_all / total_all

        low_spectra = spectra[low_frames]
        total_low = float(np.mean(np.sum(low_spectra[:, total_mask], axis=1)) + 1e-12)
        high_low = float(np.mean(np.sum(low_spectra[:, high_mask], axis=1)))
        hf_ratio_low = high_low / total_low

        high_profile = np.mean(low_spectra[:, high_mask], axis=0)
        tonal_peak_low = float(np.max(high_profile) / (np.median(high_profile) + 1e-12))

    shrill_score = float(hf_ratio_low * math.log10(max(tonal_peak_low, 1.0) + 1.0))
    return {
        "rms_dbfs": rms_dbfs,
        "peak_dbfs": peak_dbfs,
        "clipping_fraction": clipping_fraction,
        "hf_ratio_all": float(hf_ratio_all),
        "hf_ratio_low": float(hf_ratio_low),
        "tonal_peak_low": float(tonal_peak_low),
        "shrill_score": shrill_score,
    }


def compute_quality(items: list[Item], args: argparse.Namespace) -> None:
    for index, item in enumerate(items, start=1):
        item.quality = audio_quality(item.local_audio, args.high_freq, args.frame_size, args.hop_size)
        if index % 500 == 0 or index == len(items):
            print(f"  quality {index}/{len(items)}", flush=True)


def reject_by_blocks(items: list[Item], args: argparse.Namespace) -> None:
    for item in items:
        reasons: list[str] = []
        if item.block_duration < args.min_block_duration:
            reasons.append("short_block")
        if item.block_chunks < args.min_block_chunks:
            reasons.append("small_block")
        if item.edge_distance < args.drop_block_edge_chunks:
            reasons.append("block_edge")
        if item.chapter_speaker_count < args.min_chapter_speakers:
            reasons.append("single_speaker_chapter")
        if item.chapter_speaker_count > args.max_chapter_speakers:
            reasons.append("too_many_chapter_speakers")
        if reasons:
            item.reject_reason = ",".join(reasons)


def reject_by_quality(items: list[Item], args: argparse.Namespace) -> dict[str, float]:
    active = [item for item in items if not item.reject_reason]
    cutoffs: dict[str, float] = {}
    by_speaker: dict[str, list[Item]] = defaultdict(list)
    for item in active:
        by_speaker[item.speaker].append(item)
    for speaker, group in by_speaker.items():
        scores = np.asarray([float((item.quality or {}).get("shrill_score", 0.0)) for item in group], dtype=np.float32)
        if args.drop_worst_fraction > 0 and len(scores) > 4:
            cutoffs[speaker] = float(np.quantile(scores, max(0.0, min(1.0, 1.0 - args.drop_worst_fraction))))
        else:
            cutoffs[speaker] = float("inf")
    for item in active:
        quality = item.quality or {}
        reasons: list[str] = []
        if float(quality.get("clipping_fraction", 0.0)) > args.max_clipping_fraction:
            reasons.append("clipping")
        if float(quality.get("rms_dbfs", -120.0)) < args.min_rms_dbfs:
            reasons.append("low_rms")
        if float(quality.get("hf_ratio_low", 0.0)) > args.max_hf_ratio_low:
            reasons.append("high_hf_noise")
        if float(quality.get("tonal_peak_low", 0.0)) > args.max_tonal_peak_low:
            reasons.append("tonal_hiss_peak")
        if float(quality.get("shrill_score", 0.0)) > cutoffs.get(item.speaker, float("inf")):
            reasons.append("shrill_percentile")
        if reasons:
            item.reject_reason = ",".join(reasons)
    return cutoffs


def output_fields(input_fields: list[str]) -> list[str]:
    fields = list(input_fields)
    for field in [
        "speaker_block_id",
        "speaker_block_index",
        "speaker_block_chunks",
        "speaker_block_duration",
        "chapter_speaker_count",
        "block_edge_distance",
        "rms_dbfs",
        "peak_dbfs",
        "clipping_fraction",
        "hf_ratio_all",
        "hf_ratio_low",
        "tonal_peak_low",
        "shrill_score",
        "filter_status",
        "reject_reason",
    ]:
        if field not in fields:
            fields.append(field)
    return fields


def row_with_metadata(item: Item, status: str) -> dict[str, Any]:
    row: dict[str, Any] = dict(item.row)
    quality = item.quality or {}
    row.update(
        {
            "speaker_block_id": item.block_id,
            "speaker_block_index": item.block_index,
            "speaker_block_chunks": item.block_chunks,
            "speaker_block_duration": f"{item.block_duration:.3f}",
            "chapter_speaker_count": item.chapter_speaker_count,
            "block_edge_distance": item.edge_distance,
            "filter_status": status,
            "reject_reason": item.reject_reason,
        }
    )
    for key in [
        "rms_dbfs",
        "peak_dbfs",
        "clipping_fraction",
        "hf_ratio_all",
        "hf_ratio_low",
        "tonal_peak_low",
        "shrill_score",
    ]:
        row[key] = f"{float(quality.get(key, 0.0)):.6f}"
    return row


def write_tsv(path: Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--bible-id", default="LIFWBT")
    parser.add_argument("--prefix-map", action="append", default=[])
    parser.add_argument("--speakers", nargs="*", default=["spk00", "spk01"])
    parser.add_argument("--min-duration", type=float, default=3.0)
    parser.add_argument("--max-duration", type=float, default=14.0)
    parser.add_argument("--max-gap", type=float, default=1.25)
    parser.add_argument("--min-block-duration", type=float, default=18.0)
    parser.add_argument("--min-block-chunks", type=int, default=3)
    parser.add_argument("--drop-block-edge-chunks", type=int, default=1)
    parser.add_argument("--min-chapter-speakers", type=int, default=1)
    parser.add_argument("--max-chapter-speakers", type=int, default=8)
    parser.add_argument("--drop-worst-fraction", type=float, default=0.15)
    parser.add_argument("--high-freq", type=float, default=6500.0)
    parser.add_argument("--frame-size", type=int, default=2048)
    parser.add_argument("--hop-size", type=int, default=512)
    parser.add_argument("--max-hf-ratio-low", type=float, default=0.80)
    parser.add_argument("--max-tonal-peak-low", type=float, default=250.0)
    parser.add_argument("--max-clipping-fraction", type=float, default=0.001)
    parser.add_argument("--min-rms-dbfs", type=float, default=-45.0)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    fields, items, skipped = load_items(args)
    if not items:
        raise SystemExit("no usable rows after initial filters")
    print(f"Loaded {len(items)} candidate chunks", flush=True)
    block_rows = assign_blocks(items, args.max_gap)
    reject_by_blocks(items, args)
    compute_quality(items, args)
    score_cutoffs = reject_by_quality(items, args)

    out_fields = output_fields(fields)
    kept = [row_with_metadata(item, "kept") for item in items if not item.reject_reason]
    rejected = [row_with_metadata(item, "rejected") for item in items if item.reject_reason]
    metrics = [row_with_metadata(item, "kept" if not item.reject_reason else "rejected") for item in items]

    write_tsv(args.out_dir / "chunk_pairs.train_clean.tsv", out_fields, kept)
    write_tsv(args.out_dir / "chunk_pairs.rejected.tsv", out_fields, rejected)
    write_tsv(args.out_dir / "quality_metrics.tsv", out_fields, metrics)
    write_tsv(args.out_dir / "speaker_blocks.tsv", list(block_rows[0].keys()) if block_rows else [], block_rows)

    kept_counter = Counter(row["speaker_id"] for row in kept)
    rejected_counter = Counter()
    reject_reasons = Counter()
    kept_hours: Counter[str] = Counter()
    rejected_hours: Counter[str] = Counter()
    for item in items:
        if item.reject_reason:
            rejected_counter[item.speaker] += 1
            rejected_hours[item.speaker] += item.duration
            for reason in item.reject_reason.split(","):
                reject_reasons[reason] += 1
        else:
            kept_hours[item.speaker] += item.duration

    stats = {
        "manifest": str(args.manifest),
        "out_dir": str(args.out_dir),
        "bible_id": args.bible_id,
        "speakers": args.speakers,
        "candidate_chunks": len(items),
        "kept_chunks": len(kept),
        "rejected_chunks": len(rejected),
        "kept_by_speaker": dict(sorted(kept_counter.items())),
        "kept_hours_by_speaker": {key: round(value / 3600.0, 4) for key, value in sorted(kept_hours.items())},
        "rejected_by_speaker": dict(sorted(rejected_counter.items())),
        "rejected_hours_by_speaker": {key: round(value / 3600.0, 4) for key, value in sorted(rejected_hours.items())},
        "rejection_reasons": dict(reject_reasons.most_common()),
        "initial_skipped": dict(skipped),
        "speaker_blocks": len(block_rows),
        "shrill_score_cutoffs": {key: round(value, 6) for key, value in sorted(score_cutoffs.items())},
        "filters": {
            "min_duration": args.min_duration,
            "max_duration": args.max_duration,
            "min_block_duration": args.min_block_duration,
            "min_block_chunks": args.min_block_chunks,
            "drop_block_edge_chunks": args.drop_block_edge_chunks,
            "drop_worst_fraction": args.drop_worst_fraction,
            "high_freq": args.high_freq,
            "max_hf_ratio_low": args.max_hf_ratio_low,
            "max_tonal_peak_low": args.max_tonal_peak_low,
            "max_clipping_fraction": args.max_clipping_fraction,
            "min_rms_dbfs": args.min_rms_dbfs,
        },
        "outputs": {
            "train_manifest": str(args.out_dir / "chunk_pairs.train_clean.tsv"),
            "rejected_manifest": str(args.out_dir / "chunk_pairs.rejected.tsv"),
            "quality_metrics": str(args.out_dir / "quality_metrics.tsv"),
            "speaker_blocks": str(args.out_dir / "speaker_blocks.tsv"),
        },
    }
    (args.out_dir / "filter_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if kept else 1


if __name__ == "__main__":
    raise SystemExit(main())
