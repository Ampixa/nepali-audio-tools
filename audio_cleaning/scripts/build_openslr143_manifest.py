#!/usr/bin/env python3
"""Build a fail-closed canonical candidate manifest for OpenSLR143."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import socket
import wave
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BUILDER_VERSION = "openslr143_manifest_v1"
SOURCE_URL = "https://www.openslr.org/143/"
LICENSE = "CC-BY-NC-SA-4.0"
RIGHTS_STATUS = "research_only"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip())


def pcm_info(path: Path) -> dict[str, Any]:
    digest = hashlib.sha256()
    with wave.open(str(path), "rb") as audio:
        channels = audio.getnchannels()
        sample_rate = audio.getframerate()
        sample_width = audio.getsampwidth()
        frames = audio.getnframes()
        remaining = frames
        while remaining:
            take = min(65536, remaining)
            data = audio.readframes(take)
            if not data:
                break
            digest.update(data)
            remaining -= take
    return {
        "pcm_sha256": digest.hexdigest(),
        "channels": channels,
        "sample_rate": sample_rate,
        "sample_width_bytes": sample_width,
        "frames": frames,
        "duration_sec": frames / sample_rate if sample_rate else 0.0,
    }


def read_lane(path: Path, gender: str) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    if not rows or set(rows[0]) != {"audio_id", "sentence"}:
        raise ValueError(f"unexpected OpenSLR143 TSV schema: {path}")
    return [
        {
            "audio_id": str(row.get("audio_id") or "").strip(),
            "sentence": str(row.get("sentence") or "").strip(),
            "gender": gender,
            "gender_evidence": path.name,
        }
        for row in rows
    ]


def build(
    audio_root: Path,
    female_tsv: Path,
    male_tsv: Path,
    archive_sha256: str,
    retrieved_at: str,
    output_manifest: Path,
    output_summary: Path,
) -> dict[str, Any]:
    source_rows = read_lane(female_tsv, "F") + read_lane(male_tsv, "M")
    source_ids = [row["audio_id"] for row in source_rows]
    duplicate_ids = sorted(
        value for value, count in Counter(source_ids).items() if count > 1
    )
    if duplicate_ids:
        raise ValueError(f"duplicate OpenSLR143 audio IDs: {duplicate_ids[:10]}")
    blank_rows = [row for row in source_rows if not row["audio_id"] or not row["sentence"]]
    if blank_rows:
        raise ValueError(f"OpenSLR143 has {len(blank_rows)} blank ID/text rows")

    wav_by_id = {path.stem: path for path in audio_root.glob("*.wav")}
    missing_audio = sorted(set(source_ids) - set(wav_by_id))
    orphan_audio = sorted(set(wav_by_id) - set(source_ids))
    if missing_audio or orphan_audio:
        raise ValueError(
            f"OpenSLR143 audio mismatch: {len(missing_audio)} missing, {len(orphan_audio)} orphan"
        )

    output_manifest.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_manifest.with_suffix(output_manifest.suffix + ".tmp")
    pcm_counts: Counter[str] = Counter()
    text_counts: Counter[str] = Counter()
    gender_seconds: Counter[str] = Counter()
    format_counts: Counter[str] = Counter()
    total_seconds = 0.0
    with temporary.open("w", encoding="utf-8") as output:
        for source_row in source_rows:
            audio_id = source_row["audio_id"]
            audio_path = wav_by_id[audio_id]
            info = pcm_info(audio_path)
            file_sha256 = sha256_file(audio_path)
            text = normalize_text(source_row["sentence"])
            pcm_counts[info["pcm_sha256"]] += 1
            text_counts[text] += 1
            gender_seconds[source_row["gender"]] += info["duration_sec"]
            total_seconds += info["duration_sec"]
            format_key = (
                f"{info['sample_rate']}hz_{info['channels']}ch_"
                f"{info['sample_width_bytes']}byte"
            )
            format_counts[format_key] += 1
            row = {
                "id": f"openslr143:{audio_id.lower()}",
                "source": "openslr143",
                "source_audio_id": audio_id,
                "tier": "clean_tts_candidate",
                "audio_available": True,
                "audio_path": audio_path.name,
                "audio_file_sha256": file_sha256,
                "pcm_sha256": info["pcm_sha256"],
                "duration_sec": info["duration_sec"],
                "sample_rate": info["sample_rate"],
                "channels": info["channels"],
                "sample_width_bytes": info["sample_width_bytes"],
                "frames": info["frames"],
                "text": text,
                "transcript_source": "upstream_tsv",
                "transcript_language": "ne",
                "transcript_status": "source_provided_unreviewed",
                "speaker_global_id": None,
                "speaker_lane": source_row["gender_evidence"].removesuffix(".tsv"),
                "speaker_identity_quality": "upstream_gender_lane_only",
                "speaker_identity_status": "individual_speaker_not_verified",
                "gender": source_row["gender"],
                "gender_evidence": source_row["gender_evidence"],
                "genre": "read_speech",
                "source_url": SOURCE_URL,
                "retrieved_at": retrieved_at,
                "license": LICENSE,
                "rights_status": RIGHTS_STATUS,
                "rights_evidence_url": SOURCE_URL,
                "quality_status": "not_audited",
                "music_noise_status": "not_audited",
                "listening_review_status": "not_started",
                "cross_corpus_dedupe_status": "not_started",
                "pipeline_version": BUILDER_VERSION,
                "source_manifest_revision": f"sha256:{archive_sha256}",
                "acceptance_status": "candidate_unreviewed",
                "final_accepted": False,
                "counted_hours": 0.0,
            }
            output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(output_manifest)

    duplicate_pcm_groups = sum(count > 1 for count in pcm_counts.values())
    duplicate_text_groups = sum(count > 1 for count in text_counts.values())
    summary = {
        "status": "complete",
        "builder_version": BUILDER_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "openslr143",
        "source_url": SOURCE_URL,
        "archive_sha256": archive_sha256,
        "female_tsv_sha256": sha256_file(female_tsv),
        "male_tsv_sha256": sha256_file(male_tsv),
        "manifest": str(output_manifest.resolve()),
        "manifest_sha256": sha256_file(output_manifest),
        "rows": len(source_rows),
        "hours": round(total_seconds / 3600.0, 6),
        "by_gender": {
            gender: {
                "rows": sum(row["gender"] == gender for row in source_rows),
                "hours": round(seconds / 3600.0, 6),
            }
            for gender, seconds in sorted(gender_seconds.items())
        },
        "format_counts": dict(sorted(format_counts.items())),
        "unique_ids": len(set(source_ids)),
        "unique_pcm_sha256": len(pcm_counts),
        "internal_exact_pcm_duplicate_groups": duplicate_pcm_groups,
        "internal_duplicate_text_groups": duplicate_text_groups,
        "missing_audio": 0,
        "orphan_audio": 0,
        "blank_id_or_text_rows": 0,
        "verified_individual_speakers": 0,
        "license": LICENSE,
        "rights_status": RIGHTS_STATUS,
        "quality_status": "not_audited",
        "music_noise_status": "not_audited",
        "listening_review_status": "not_started",
        "cross_corpus_dedupe_status": "not_started",
        "final_accepted_hours": 0.0,
        "counting_rule": "Canonical candidate rows count only after all contract gates pass.",
    }
    write_json_atomic(output_summary, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio-root", type=Path, required=True)
    parser.add_argument("--female-tsv", type=Path, required=True)
    parser.add_argument("--male-tsv", type=Path, required=True)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--retrieved-at", required=True)
    parser.add_argument("--output-manifest", type=Path, required=True)
    parser.add_argument("--output-summary", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    started_at = datetime.now(timezone.utc).isoformat()
    job = {
        "job_id": args.job.stem,
        "kind": "canonical_source_manifest_build",
        "status": "running",
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "builder_version": BUILDER_VERSION,
        "source": "openslr143",
        "archive_sha256": args.archive_sha256,
        "audio_root": str(args.audio_root.resolve()),
        "female_tsv": str(args.female_tsv.resolve()),
        "male_tsv": str(args.male_tsv.resolve()),
        "output_manifest": str(args.output_manifest.resolve()),
        "output_summary": str(args.output_summary.resolve()),
        "started_at": started_at,
        "updated_at": started_at,
        "counted_hours": 0.0,
    }
    write_json_atomic(args.job, job)
    try:
        summary = build(
            args.audio_root,
            args.female_tsv,
            args.male_tsv,
            args.archive_sha256,
            args.retrieved_at,
            args.output_manifest,
            args.output_summary,
        )
    except Exception as exc:
        job.update(
            status="failed",
            updated_at=datetime.now(timezone.utc).isoformat(),
            finished_at=datetime.now(timezone.utc).isoformat(),
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        write_json_atomic(args.job, job)
        raise
    job.update(
        status="complete",
        updated_at=datetime.now(timezone.utc).isoformat(),
        finished_at=datetime.now(timezone.utc).isoformat(),
        rows=summary["rows"],
        hours=summary["hours"],
        final_accepted_hours=0.0,
        output_manifest_sha256=summary["manifest_sha256"],
        output_summary_sha256=sha256_file(args.output_summary),
    )
    write_json_atomic(args.job, job)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
