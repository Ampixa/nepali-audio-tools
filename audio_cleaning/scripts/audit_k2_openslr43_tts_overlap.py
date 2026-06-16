#!/usr/bin/env python3
"""Audit OpenSLR 43 Nepali TTS exact overlap against accepted/TTS references on k2."""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OPENSLR43 = CATALOG / "openslr43_tts_audit_20260613" / "summary.json"
DEFAULT_K2_ACCEPTED = CATALOG / "k2_audited_clean_audio_dedup_20260612.tsv"
DEFAULT_TTS_AUDIO_UNIQUE = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "openslr43_tts_audit_20260613" / "k2_overlap_audit.json"
DEFAULT_OUT_TSV = CATALOG / "openslr43_tts_audit_20260613" / "k2_overlap_hits.tsv"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
    return [
        "sshpass",
        "-p",
        password,
        "ssh",
        "-o",
        "PubkeyAuthentication=no",
        "-o",
        "PreferredAuthentications=password",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        host,
        "bash -lc " + shlex.quote(remote_script),
    ]


def run_remote(host: str, password: str, remote_script: str) -> str:
    proc = subprocess.run(
        ssh_command(host, password, remote_script),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 OpenSLR43 overlap audit failed: {proc.stderr.strip()}")
    return proc.stdout


def reference_manifests(accepted_tsv: Path, tts_audio_unique: Path) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for row in read_tsv(accepted_tsv):
        path = row.get("path") or ""
        lane = row.get("lane", "")
        if path and path != "all_lanes" and not lane.startswith("__"):
            refs.append({"group": f"accepted:{row.get('lane', '')}", "manifest_path": path})
    build = read_json(tts_audio_unique)
    for row in build.get("rows", []):
        path = row.get("output_manifest") or ""
        if path:
            refs.append({"group": f"tts_audio_unique:{row.get('lane', '')}", "manifest_path": path})
    return refs


def remote_python(openslr_manifest: str, openslr_wav_dir: str, refs: list[dict[str, str]]) -> str:
    refs_json = json.dumps(refs, ensure_ascii=True)
    return f"""
import csv
import hashlib
import json
import re
import time
import wave
from collections import Counter, defaultdict
from pathlib import Path

openslr_manifest = Path({openslr_manifest!r})
openslr_wav_dir = Path({openslr_wav_dir!r})
refs = json.loads({refs_json!r})

def norm_text(value):
    return re.sub(r"\\s+", " ", str(value or "").strip())

def row_text(row):
    for key in ("text", "transcript", "sentence", "normalized", "verbatim"):
        if row.get(key):
            return row.get(key)
    return ""

def row_id(row):
    for key in ("id", "utt_id", "audio_id", "segment_id"):
        if row.get(key):
            return str(row.get(key))
    return ""

def row_duration(row):
    for key in ("duration_sec", "duration", "audio_duration", "header_duration"):
        if row.get(key) not in (None, ""):
            try:
                return float(row[key])
            except Exception:
                pass
    return 0.0

def audio_path(row):
    for key in ("audio_path", "audio_filepath", "path", "wav"):
        if row.get(key):
            return Path(str(row[key]))
    return None

def pcm_sha256(path):
    sha = hashlib.sha256()
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        rate = wav.getframerate()
        width = wav.getsampwidth()
        frames = wav.getnframes()
        duration = frames / float(rate) if rate else 0.0
        remaining = frames
        while remaining:
            take = min(65536, remaining)
            data = wav.readframes(take)
            if not data:
                break
            sha.update(data)
            remaining -= take
    return sha.hexdigest(), channels, rate, width, duration

started = time.time()
openslr_by_sha = defaultdict(list)
openslr_by_text = defaultdict(list)
openslr_rows = 0
openslr_missing_audio = 0
openslr_duration_seconds = 0.0
format_counts = Counter()
errors = []

with openslr_manifest.open("r", encoding="utf-8") as f:
    reader = csv.reader(f, delimiter="\\t")
    for line_no, parts in enumerate(reader, 1):
        if len(parts) < 2:
            errors.append({{"stage": "openslr_manifest", "line": line_no, "error": "bad_tsv_row"}})
            continue
        stem, text = parts[0], parts[1]
        wav_path = openslr_wav_dir / (stem + ".wav")
        openslr_rows += 1
        openslr_by_text[norm_text(text)].append({{"id": stem, "text": text, "audio_path": str(wav_path)}})
        if not wav_path.exists():
            openslr_missing_audio += 1
            if len(errors) < 20:
                errors.append({{"stage": "openslr_audio", "id": stem, "audio_path": str(wav_path), "error": "missing_audio"}})
            continue
        try:
            sha, channels, rate, width, duration = pcm_sha256(wav_path)
        except Exception as exc:
            if len(errors) < 20:
                errors.append({{"stage": "openslr_audio", "id": stem, "audio_path": str(wav_path), "error": str(exc)[:300]}})
            continue
        openslr_duration_seconds += duration
        format_counts[f"{{channels}}ch_{{rate}}hz_{{width}}bytes"] += 1
        openslr_by_sha[sha].append({{"id": stem, "text": text, "audio_path": str(wav_path), "duration": duration}})

internal_pcm_duplicate_groups = [
    {{"pcm_sha256": sha, "rows": len(items), "items": items[:10]}}
    for sha, items in openslr_by_sha.items()
    if len(items) > 1
]
internal_text_duplicate_groups = [
    {{"text": text, "rows": len(items), "items": items[:10]}}
    for text, items in openslr_by_text.items()
    if text and len(items) > 1
]

reference_summaries = []
overlap_hits = []
for ref in refs:
    manifest = Path(ref["manifest_path"])
    summary = {{
        "group": ref["group"],
        "manifest_path": str(manifest),
        "manifest_exists": manifest.exists(),
        "rows": 0,
        "audio_path_rows": 0,
        "existing_audio_files": 0,
        "fingerprinted_rows": 0,
        "text_rows": 0,
        "exact_pcm_overlap_hits": 0,
        "exact_text_overlap_hits": 0,
        "exact_pcm_overlap_openslr_rows": 0,
        "exact_text_overlap_openslr_rows": 0,
        "errors": [],
    }}
    if not manifest.exists():
        summary["errors"].append({{"error": "missing_manifest"}})
        reference_summaries.append(summary)
        continue
    seen_pcm_openslr = set()
    seen_text_openslr = set()
    with manifest.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception as exc:
                if len(summary["errors"]) < 10:
                    summary["errors"].append({{"line": line_no, "error": str(exc)[:200]}})
                continue
            summary["rows"] += 1
            text = norm_text(row_text(row))
            if text:
                summary["text_rows"] += 1
                matches = openslr_by_text.get(text) or []
                if matches:
                    summary["exact_text_overlap_hits"] += len(matches)
                    for item in matches:
                        seen_text_openslr.add(item["id"])
                        if len(overlap_hits) < 200:
                            overlap_hits.append({{
                                "kind": "exact_text",
                                "reference_group": ref["group"],
                                "reference_manifest": str(manifest),
                                "reference_line": line_no,
                                "reference_id": row_id(row),
                                "reference_audio_path": str(audio_path(row) or ""),
                                "openslr_id": item["id"],
                                "openslr_audio_path": item["audio_path"],
                                "openslr_duration": "",
                                "text": text,
                                "pcm_sha256": "",
                            }})
            path = audio_path(row)
            if not path:
                continue
            summary["audio_path_rows"] += 1
            if not path.exists():
                continue
            summary["existing_audio_files"] += 1
            try:
                sha, _channels, _rate, _width, _duration = pcm_sha256(path)
            except Exception as exc:
                if len(summary["errors"]) < 10:
                    summary["errors"].append({{"line": line_no, "audio_path": str(path), "error": str(exc)[:200]}})
                continue
            summary["fingerprinted_rows"] += 1
            matches = openslr_by_sha.get(sha) or []
            if matches:
                summary["exact_pcm_overlap_hits"] += len(matches)
                for item in matches:
                    seen_pcm_openslr.add(item["id"])
                    if len(overlap_hits) < 200:
                        overlap_hits.append({{
                            "kind": "exact_pcm",
                            "reference_group": ref["group"],
                            "reference_manifest": str(manifest),
                            "reference_line": line_no,
                            "reference_id": row_id(row),
                            "reference_audio_path": str(path),
                            "openslr_id": item["id"],
                            "openslr_audio_path": item["audio_path"],
                            "openslr_duration": item["duration"],
                            "text": item["text"],
                            "pcm_sha256": sha,
                        }})
    summary["exact_pcm_overlap_openslr_rows"] = len(seen_pcm_openslr)
    summary["exact_text_overlap_openslr_rows"] = len(seen_text_openslr)
    reference_summaries.append(summary)

all_pcm_overlap_openslr = {{hit["openslr_id"] for hit in overlap_hits if hit["kind"] == "exact_pcm"}}
all_text_overlap_openslr = {{hit["openslr_id"] for hit in overlap_hits if hit["kind"] == "exact_text"}}
summary = {{
    "status": "ok",
    "openslr_manifest": str(openslr_manifest),
    "openslr_wav_dir": str(openslr_wav_dir),
    "openslr_rows": openslr_rows,
    "openslr_missing_audio": openslr_missing_audio,
    "openslr_fingerprinted_rows": sum(len(items) for items in openslr_by_sha.values()),
    "openslr_unique_pcm_sha256": len(openslr_by_sha),
    "openslr_duration_seconds": round(openslr_duration_seconds, 6),
    "openslr_duration_hours": round(openslr_duration_seconds / 3600.0, 6),
    "format_counts": dict(format_counts),
    "internal_pcm_duplicate_groups": len(internal_pcm_duplicate_groups),
    "internal_text_duplicate_groups": len(internal_text_duplicate_groups),
    "reference_manifest_count": len(refs),
    "reference_rows": sum(item["rows"] for item in reference_summaries),
    "reference_fingerprinted_rows": sum(item["fingerprinted_rows"] for item in reference_summaries),
    "exact_pcm_overlap_openslr_rows": len(all_pcm_overlap_openslr),
    "exact_text_overlap_openslr_rows": len(all_text_overlap_openslr),
    "exact_pcm_overlap_hits": sum(item["exact_pcm_overlap_hits"] for item in reference_summaries),
    "exact_text_overlap_hits": sum(item["exact_text_overlap_hits"] for item in reference_summaries),
    "reference_summaries": reference_summaries,
    "internal_pcm_duplicate_examples": internal_pcm_duplicate_groups[:20],
    "internal_text_duplicate_examples": internal_text_duplicate_groups[:20],
    "overlap_hits": overlap_hits,
    "errors": errors,
    "elapsed_sec": round(time.time() - started, 3),
}}
print(json.dumps(summary, ensure_ascii=False))
"""


def write_hits(path: Path, hits: list[dict[str, Any]]) -> None:
    fields = [
        "kind",
        "reference_group",
        "reference_manifest",
        "reference_line",
        "reference_id",
        "reference_audio_path",
        "openslr_id",
        "openslr_audio_path",
        "openslr_duration",
        "text",
        "pcm_sha256",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(hits)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--openslr43", type=Path, default=DEFAULT_OPENSLR43)
    parser.add_argument("--accepted", type=Path, default=DEFAULT_K2_ACCEPTED)
    parser.add_argument("--tts-audio-unique", type=Path, default=DEFAULT_TTS_AUDIO_UNIQUE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    openslr_summary = read_json(args.openslr43)
    openslr = openslr_summary["rows"][0]
    k2_summary = read_json(Path(openslr_summary["source_k2_summary"]))
    refs = reference_manifests(args.accepted, args.tts_audio_unique)
    manifest = k2_summary["manifest_path"]
    wav_dir = str(Path(manifest).parents[1] / "extracted" / "ne_np_female" / "wavs")
    if "/extracted_meta/" in manifest:
        wav_dir = manifest.replace("/extracted_meta/ne_np_female/line_index.tsv", "/extracted/ne_np_female/wavs")

    remote_script = "python3 - <<'PY'\n" + remote_python(manifest, wav_dir, refs) + "\nPY"
    payload = json.loads(run_remote(args.host, args.password, remote_script))
    payload.update(
        {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": "OpenSLR_43_high_quality_nepali_tts",
            "source_url": openslr.get("source_url", "https://www.openslr.org/43/"),
            "license": openslr.get("license", ""),
            "reference_sources": {
                "accepted": str(args.accepted),
                "tts_audio_unique": str(args.tts_audio_unique),
            },
            "out_tsv": str(args.out_tsv),
            "counted_clean_hours": 0.0,
            "counting_rule": "OpenSLR 43 remains 0 counted clean hours until license compatibility, random listening, and final packaging pass even if exact overlap audits pass.",
        }
    )
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_hits(args.out_tsv, payload.get("overlap_hits", []))
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if payload["openslr_missing_audio"] or payload["exact_pcm_overlap_openslr_rows"] or payload["exact_text_overlap_openslr_rows"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
