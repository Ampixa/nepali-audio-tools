#!/usr/bin/env python3
"""Build and upload a TTS-ready dataset to HuggingFace.

Reads enriched TTS silver manifests, filters rows by automated quality gates,
copies audio into a clean upload tree, writes metadata, and pushes to a
HuggingFace dataset repo.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


def load_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def h(value: Any) -> float:
    try:
        return round(float(value), 6)
    except (TypeError, ValueError):
        return 0.0


def passes_quality_gates(row: dict[str, Any], min_snr_db: float) -> bool:
    enrichment = row.get("tts_enrichment") or {}
    if "error" in enrichment:
        return False
    if enrichment.get("estimated_snr_db", 0) < min_snr_db:
        return False
    return True


def audio_subdir(row_id: str) -> str:
    """Shard audio files into sub-folders based on a hash of the row id."""
    return hashlib.sha1(row_id.encode("utf-8")).hexdigest()[:3]


def resolve_row_id(row: dict[str, Any], lane: str = "") -> str:
    for key in ("id", "master_review_id", "source_row_id", "row_id"):
        val = row.get(key)
        if val:
            base = str(val)
            if lane:
                return f"{lane}_{base}"
            return base
    if lane:
        return f"{lane}_unknown"
    return "unknown"


def resolve_audio_path(row: dict[str, Any], package_root: Path) -> Path | None:
    enrichment = row.get("tts_enrichment") or {}
    resolved = enrichment.get("audio_path_resolved")
    if resolved:
        path = Path(resolved)
        if path.exists():
            return path
    for key in ("audio_path", "audio_filepath", "original_audio_path", "local_relpath", "remote_audio_file", "audio_file"):
        val = row.get(key)
        if not val:
            continue
        path = Path(val)
        if path.is_absolute():
            if path.exists():
                return path
            continue
        candidate = package_root / path
        if candidate.exists():
            return candidate
    return None


def build_metadata_row(row: dict[str, Any], package_root: Path, lane: str = "") -> tuple[dict[str, Any], Path | None]:
    enrichment = row.get("tts_enrichment") or {}
    row_id = resolve_row_id(row, lane=lane)
    audio_path = resolve_audio_path(row, package_root)
    subdir = audio_subdir(row_id)
    return {
        "id": row_id,
        "audio": f"audio/{subdir}/{row_id}.wav",
        "text": row.get("reference_text") or row.get("text") or "",
        "source": row.get("source"),
        "source_url": row.get("source_url"),
        "channel": row.get("channel"),
        "duration_sec": h(enrichment.get("duration_sec") or row.get("duration_sec")),
        "segment_start_sec": h(row.get("segment_start_sec")),
        "segment_end_sec": h(row.get("segment_end_sec")),
        "emotion_top": enrichment.get("emotion_top"),
        "emotion_top_prob": enrichment.get("emotion_top_prob"),
        "f0_mean_hz": enrichment.get("f0_mean_hz"),
        "f0_std_hz": enrichment.get("f0_std_hz"),
        "voiced_ratio": enrichment.get("voiced_ratio"),
        "rms_mean_db": enrichment.get("rms_mean_db"),
        "speech_rate_syllable_per_sec": enrichment.get("speech_rate_syllable_per_sec"),
        "estimated_snr_db": enrichment.get("estimated_snr_db"),
        "cer": h(row.get("cer") or 0.0) if row.get("cer") is not None else None,
        "diarization_status": row.get("diarization_status") or "single_speaker",
        "package_lane": row.get("package_lane"),
    }, audio_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-id", default="voidash/nepali-tts-ready")
    parser.add_argument("--repo-type", default="dataset")
    parser.add_argument("--manifests", type=Path, nargs="+", required=True)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--upload-dir", type=Path, required=True)
    parser.add_argument("--min-snr-db", type=float, default=10.0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-audio-copy", action="store_true")
    parser.add_argument("--use-hard-links", action="store_true", help="use hard links instead of copying audio files")
    args = parser.parse_args()

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    api = HfApi(token=token)

    args.upload_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = args.upload_dir / "audio"
    audio_dir.mkdir(exist_ok=True)

    metadata: list[dict[str, Any]] = []
    total_hours = 0.0
    kept_rows = 0
    dropped_rows = 0

    for manifest in args.manifests:
        print(f"processing {manifest}")
        lane = manifest.stem.replace("_enriched", "").replace("manifest_", "").replace("_audio_unique_prefinal", "")
        for row in load_jsonl(manifest):
            if args.limit and kept_rows >= args.limit:
                break
            if not passes_quality_gates(row, args.min_snr_db):
                dropped_rows += 1
                continue

            meta, src_audio = build_metadata_row(row, args.package_root, lane=lane)
            subdir = audio_subdir(meta["id"])
            dst_audio = audio_dir / subdir / f"{meta['id']}.wav"
            dst_audio.parent.mkdir(exist_ok=True)

            if not args.skip_audio_copy and src_audio is not None and src_audio.exists():
                if not dst_audio.exists():
                    if args.dry_run:
                        print(f"would copy {src_audio} -> {dst_audio}")
                    elif args.use_hard_links:
                        try:
                            os.link(src_audio, dst_audio)
                        except OSError:
                            shutil.copy2(src_audio, dst_audio)
                    else:
                        shutil.copy2(src_audio, dst_audio)

            metadata.append(meta)
            kept_rows += 1
            total_hours += meta["duration_sec"] / 3600.0

    manifest_path = args.upload_dir / "manifest.jsonl"
    if not args.dry_run:
        with manifest_path.open("w", encoding="utf-8") as f:
            for meta in metadata:
                f.write(json.dumps(meta, ensure_ascii=False) + "\n")

    summary = {
        "dataset_name": args.repo_id.split("/")[-1],
        "repo_id": args.repo_id,
        "kept_rows": kept_rows,
        "dropped_rows": dropped_rows,
        "total_hours": round(total_hours, 6),
        "min_snr_db": args.min_snr_db,
    }
    summary_path = args.upload_dir / "dataset_info.json"
    if not args.dry_run:
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2, ensure_ascii=False))

    if args.dry_run:
        print("dry run complete; nothing uploaded")
        return 0

    # Upload entire upload_dir as a folder commit.
    print(f"uploading {args.upload_dir} to {args.repo_id}")
    if hasattr(api, "upload_large_folder"):
        api.upload_large_folder(
            repo_id=args.repo_id,
            repo_type=args.repo_type,
            folder_path=str(args.upload_dir),
            print_report=True,
            print_report_every=60,
        )
    else:
        api.upload_folder(
            repo_id=args.repo_id,
            repo_type=args.repo_type,
            folder_path=str(args.upload_dir),
            commit_message=f"Add TTS-ready Nepali dataset: {summary['kept_rows']} rows, {summary['total_hours']:.2f}h",
        )
    print("upload complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
