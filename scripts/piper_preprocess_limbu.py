#!/usr/bin/env python3
"""Build a Piper+ dataset from a Limbu phone manifest.

Input is the TSV produced by ``build_piper_dataset_from_chunks.py``.  Unlike
the Nepali Piper preprocessor, this script builds the phone ID map from the
actual Limbu G2P tokens and reuses matching IDs from piper-plus-base where the
base config already has the same symbol.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path


PAD = "_"
BOS = "^"
EOS = "$"
BLANK = "#"


def load_rows(path: Path, max_rows: int) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row.get("phones"):
                rows.append(row)
                if max_rows and len(rows) >= max_rows:
                    break
    return rows


def phone_tokens(rows: list[dict[str, str]]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for row in rows:
        for token in row["phones"].split():
            if token in ("|", "."):
                continue
            if token not in seen:
                seen.add(token)
                ordered.append(token)
    return ordered


def build_limbu_id_map(base_config: Path, phones: list[str], num_symbols: int) -> tuple[dict[str, list[int]], dict]:
    base = json.loads(base_config.read_text(encoding="utf-8"))
    base_map: dict[str, list[int]] = base["phoneme_id_map"]

    id_map: dict[str, list[int]] = {
        PAD: [0],
        BOS: [1],
        EOS: [2],
        # The base config calls ID 3 "?", but piper training consumes the
        # integer sequence.  Keep our existing blank label stable.
        BLANK: [3],
    }
    used_ids = {0, 1, 2, 3}
    direct: dict[str, int] = {}
    cold: dict[str, int] = {}

    for phone in phones:
        if phone in id_map:
            continue
        if phone in base_map:
            phone_id = int(base_map[phone][0])
            id_map[phone] = [phone_id]
            used_ids.add(phone_id)
            direct[phone] = phone_id

    free_ids = [i for i in range(4, num_symbols) if i not in used_ids]
    for phone in phones:
        if phone in id_map:
            continue
        if not free_ids:
            raise RuntimeError(f"ran out of free IDs while assigning {phone!r}")
        phone_id = free_ids.pop(0)
        id_map[phone] = [phone_id]
        used_ids.add(phone_id)
        cold[phone] = phone_id

    report = {
        "base_config": str(base_config),
        "num_symbols": num_symbols,
        "phones_total": len(phones),
        "direct_base_reuse": direct,
        "cold_assigned": cold,
        "max_id": max(v[0] for v in id_map.values()),
    }
    return id_map, report


def phones_to_ids(phones: str, id_map: dict[str, list[int]], oov: Counter[str]) -> list[int]:
    ids = [id_map[BOS][0]]
    for token in phones.split():
        if token in ("|", "."):
            continue
        mapped = id_map.get(token)
        if mapped is None:
            oov[token] += 1
            continue
        ids.extend(mapped)
    ids.append(id_map[EOS][0])
    return ids


def main() -> int:
    from piper_train.norm_audio import cache_norm_audio, make_silence_detector

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--base-config", type=Path, required=True)
    parser.add_argument("--dataset-name", default="limbu_lifwbt")
    parser.add_argument("--sample-rate", type=int, default=22050)
    parser.add_argument("--audio-quality", default="medium")
    parser.add_argument("--num-symbols", type=int, default=173)
    parser.add_argument("--max", type=int, default=0)
    parser.add_argument("--single-speaker", action="store_true")
    parser.add_argument("--language-code", default="lif")
    parser.add_argument("--fail-on-oov", action="store_true")
    args = parser.parse_args()

    rows = load_rows(args.manifest, args.max)
    if not rows:
        raise SystemExit(f"no rows with phones found in {args.manifest}")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.cache_dir.mkdir(parents=True, exist_ok=True)

    phones = phone_tokens(rows)
    id_map, id_report = build_limbu_id_map(args.base_config, phones, args.num_symbols)
    (args.out_dir / "limbu_phone_id_map_report.json").write_text(
        json.dumps(id_report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"Loaded {len(rows)} utterances; {len(phones)} phone tokens; "
        f"{len(id_report['direct_base_reuse'])} reused from base, "
        f"{len(id_report['cold_assigned'])} cold-assigned"
    )

    speakers = sorted({row.get("speaker_id") or "limbu_bible_voice" for row in rows})
    if args.single_speaker:
        speaker_id_map = {speaker: 0 for speaker in speakers}
        num_speakers = 1
    else:
        speaker_id_map = {speaker: index for index, speaker in enumerate(speakers)}
        num_speakers = len(speakers)
    print(f"Speakers: {len(speakers)}; config num_speakers={num_speakers}")

    detector = make_silence_detector()
    out_jsonl = args.out_dir / "dataset.jsonl"
    oov: Counter[str] = Counter()
    written = 0
    failures = 0
    start_time = time.time()
    with out_jsonl.open("w", encoding="utf-8") as out:
        for index, row in enumerate(rows, start=1):
            audio_path = Path(row["audio_path"])
            if not audio_path.exists():
                failures += 1
                print(f"skip missing audio: {audio_path}", file=sys.stderr)
                continue
            try:
                norm_path, spec_path = cache_norm_audio(
                    audio_path,
                    args.cache_dir,
                    detector,
                    args.sample_rate,
                )
            except Exception as exc:
                failures += 1
                print(f"audio cache failed for {audio_path}: {exc}", file=sys.stderr)
                continue

            ids = phones_to_ids(row["phones"], id_map, oov)
            if len(ids) <= 2:
                failures += 1
                continue
            speaker = row.get("speaker_id") or "limbu_bible_voice"
            record = {
                "phoneme_ids": ids,
                "audio_norm_path": str(norm_path),
                "audio_spec_path": str(spec_path),
                "audio_spec_length": None,
                "text": row.get("text", ""),
                "phonemes": row["phones"].split(),
                "speaker": speaker,
                "speaker_id": speaker_id_map.get(speaker, 0),
            }
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            written += 1
            if index % 100 == 0:
                elapsed = max(time.time() - start_time, 1e-3)
                print(f"  {index}/{len(rows)} processed ({index / elapsed:.1f} utt/s)", flush=True)

    if oov:
        print("OOV phones:")
        for phone, count in oov.most_common():
            print(f"  {phone!r}: {count}")
        if args.fail_on_oov:
            return 1

    config = {
        "dataset": args.dataset_name,
        "audio": {"sample_rate": args.sample_rate, "quality": args.audio_quality},
        "language": {"code": args.language_code},
        "inference": {"noise_scale": 0.667, "length_scale": 1.0, "noise_w": 0.8},
        "phoneme_type": "text",
        "phoneme_map": {},
        "phoneme_id_map": id_map,
        "num_symbols": args.num_symbols,
        "num_speakers": num_speakers,
        "speaker_id_map": speaker_id_map,
        "piper_version": "1.0.0",
    }
    (args.out_dir / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    stats = {
        "manifest": str(args.manifest),
        "out_dir": str(args.out_dir),
        "written": written,
        "failures": failures,
        "oov": dict(oov),
        "num_speakers": num_speakers,
        "speaker_id_map": speaker_id_map,
    }
    (args.out_dir / "preprocess_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {written} entries to {out_jsonl}; failures={failures}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
