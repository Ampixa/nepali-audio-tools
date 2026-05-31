#!/usr/bin/env python3
"""Cluster Limbu verse chunks into corpus-level speaker IDs.

This keeps Bible Brain text/timestamps intact and only adds speaker metadata.
The output can be passed to build_piper_dataset_from_chunks.py through either:

  --chunk-manifest <out>/chunk_pairs.speaker_clustered.tsv

or:

  --speaker-assignment-tsv <out>/speaker_assignments.tsv

The model is intentionally an embedding model, not ASR. It never changes text.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


@dataclass(frozen=True)
class RowItem:
    index: int
    row: dict[str, str]
    source_audio: str
    local_audio: Path
    duration: float

    @property
    def key(self) -> str:
        return self.source_audio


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


def load_items(
    manifest: Path,
    bible_id: str,
    min_duration: float,
    max_duration: float,
    prefix_pairs: list[tuple[str, str]],
) -> tuple[list[str], list[RowItem], list[dict[str, str]]]:
    items: list[RowItem] = []
    all_rows: list[dict[str, str]] = []
    with manifest.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise SystemExit(f"empty manifest: {manifest}")
        fields = list(reader.fieldnames)
        for index, row in enumerate(reader, start=1):
            all_rows.append(row)
            if bible_id and row.get("bible_id") != bible_id:
                continue
            try:
                duration = float(row.get("duration") or row.get("duration_sec") or 0.0)
            except ValueError:
                continue
            if duration < min_duration or duration > max_duration:
                continue
            source_audio = str(row.get("audio_filepath") or row.get("audio_path") or "")
            if not source_audio:
                continue
            local_audio = map_path(source_audio, prefix_pairs)
            if not local_audio.exists():
                continue
            items.append(RowItem(index=index, row=row, source_audio=source_audio, local_audio=local_audio, duration=duration))
    return fields, items, all_rows


def choose_sample(items: list[RowItem], max_samples: int, seed: int) -> list[RowItem]:
    if max_samples <= 0 or len(items) <= max_samples:
        return items
    rng = random.Random(seed)
    by_book: dict[str, list[RowItem]] = {}
    for item in items:
        by_book.setdefault(item.row.get("book_id") or "book", []).append(item)
    chosen: list[RowItem] = []
    per_book = max(1, math.ceil(max_samples / max(len(by_book), 1)))
    for book in sorted(by_book):
        group = by_book[book]
        if len(group) <= per_book:
            chosen.extend(group)
        else:
            indexes = sorted(rng.sample(range(len(group)), per_book))
            chosen.extend(group[i] for i in indexes)
    if len(chosen) > max_samples:
        chosen = sorted(
            rng.sample(chosen, max_samples),
            key=lambda item: (item.row.get("book_id", ""), item.row.get("chapter", ""), item.row.get("verse", "")),
        )
    return chosen


def load_cached_embeddings(cache_path: Path) -> tuple[list[str], np.ndarray] | None:
    if not cache_path.exists():
        return None
    data = np.load(cache_path, allow_pickle=False)
    keys = [str(item) for item in data["keys"].tolist()]
    embeddings = np.asarray(data["embeddings"], dtype=np.float32)
    return keys, embeddings


def save_cached_embeddings(cache_path: Path, keys: list[str], embeddings: np.ndarray) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache_path, keys=np.asarray(keys), embeddings=np.asarray(embeddings, dtype=np.float32))


def normalize_embeddings(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def embed_items(
    items: list[RowItem],
    model_name: str,
    savedir: Path,
    device: str,
    cache_path: Path,
) -> np.ndarray:
    cached = load_cached_embeddings(cache_path)
    keys = [item.key for item in items]
    if cached:
        cached_keys, cached_embeddings = cached
        if cached_keys == keys:
            print(f"using cached embeddings: {cache_path}", flush=True)
            return normalize_embeddings(cached_embeddings)

    import soundfile as sf
    import torch
    import torchaudio
    from speechbrain.inference.speaker import EncoderClassifier

    classifier = EncoderClassifier.from_hparams(
        source=model_name,
        savedir=str(savedir),
        run_opts={"device": device},
    )
    embeddings: list[np.ndarray] = []
    for offset, item in enumerate(items, start=1):
        audio, sample_rate = sf.read(str(item.local_audio), always_2d=True)
        signal = torch.from_numpy(audio.T).float()
        if signal.shape[0] > 1:
            signal = signal.mean(dim=0, keepdim=True)
        if sample_rate != 16000:
            signal = torchaudio.functional.resample(signal, sample_rate, 16000)
        with torch.no_grad():
            emb = classifier.encode_batch(signal.to(device)).squeeze().detach().cpu().numpy()
        embeddings.append(np.asarray(emb, dtype=np.float32).reshape(-1))
        if offset % 50 == 0 or offset == len(items):
            print(f"  embedded {offset}/{len(items)}", flush=True)
    matrix = normalize_embeddings(np.vstack(embeddings))
    save_cached_embeddings(cache_path, keys, matrix)
    return matrix


def choose_k(
    sample_embeddings: np.ndarray,
    max_speakers: int,
    min_cluster_fraction: float,
    min_silhouette: float,
) -> tuple[int, list[dict[str, Any]], str]:
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.metrics import silhouette_score

    upper = min(max_speakers, sample_embeddings.shape[0] - 1)
    best_k = 1
    best_score = -1.0
    candidates: list[dict[str, Any]] = []
    for k in range(2, upper + 1):
        labels = AgglomerativeClustering(n_clusters=k, metric="cosine", linkage="average").fit_predict(sample_embeddings)
        counts = Counter(int(label) for label in labels)
        smallest_fraction = min(counts.values()) / len(labels)
        score = float(silhouette_score(sample_embeddings, labels, metric="cosine"))
        candidates.append(
            {
                "k": k,
                "silhouette": score,
                "cluster_counts": dict(sorted(counts.items())),
                "smallest_cluster_fraction": smallest_fraction,
            }
        )
        if smallest_fraction >= min_cluster_fraction and score > best_score:
            best_k = k
            best_score = score
    if best_score < min_silhouette:
        return 1, candidates, f"best silhouette below {min_silhouette}"
    return best_k, candidates, "best valid silhouette"


def cluster_all(embeddings: np.ndarray, speaker_count: int) -> np.ndarray:
    if speaker_count <= 1:
        return np.zeros(embeddings.shape[0], dtype=int)
    from sklearn.cluster import AgglomerativeClustering

    return AgglomerativeClustering(n_clusters=speaker_count, metric="cosine", linkage="average").fit_predict(embeddings)


def relabel_by_size(labels: np.ndarray) -> tuple[np.ndarray, dict[int, str]]:
    counts = Counter(int(label) for label in labels)
    ordered = [label for label, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
    mapping = {old: f"spk{new:02d}" for new, old in enumerate(ordered)}
    relabeled = np.asarray([ordered.index(int(label)) for label in labels], dtype=int)
    return relabeled, mapping


def write_assignments(path: Path, items: list[RowItem], labels: np.ndarray) -> Counter[str]:
    counts: Counter[str] = Counter()
    with path.open("w", encoding="utf-8", newline="") as handle:
        fields = [
            "audio_filepath",
            "local_audio_path",
            "speaker_cluster",
            "duration",
            "book_id",
            "chapter",
            "verse",
            "text",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for item, label in zip(items, labels):
            speaker = f"spk{int(label):02d}"
            counts[speaker] += 1
            writer.writerow(
                {
                    "audio_filepath": item.source_audio,
                    "local_audio_path": str(item.local_audio),
                    "speaker_cluster": speaker,
                    "duration": f"{item.duration:.3f}",
                    "book_id": item.row.get("book_id", ""),
                    "chapter": item.row.get("chapter", ""),
                    "verse": item.row.get("verse", ""),
                    "text": item.row.get("text", ""),
                }
            )
    return counts


def write_clustered_manifest(path: Path, fields: list[str], all_rows: list[dict[str, str]], assignments: dict[str, str]) -> int:
    out_fields = list(fields)
    for field in ("speaker_id", "speaker_ids", "speaker_count", "speaker_overlap"):
        if field not in out_fields:
            out_fields.append(field)
    written = 0
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=out_fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in all_rows:
            source_audio = str(row.get("audio_filepath") or row.get("audio_path") or "")
            speaker = assignments.get(source_audio)
            if speaker:
                row = dict(row)
                row["speaker_id"] = speaker
                row["speaker_ids"] = speaker
                row["speaker_count"] = "1"
                row["speaker_overlap"] = row.get("duration") or row.get("duration_sec") or ""
                written += 1
            writer.writerow(row)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--bible-id", default="LIFWBT")
    parser.add_argument("--prefix-map", action="append", default=[])
    parser.add_argument("--min-duration", type=float, default=3.0)
    parser.add_argument("--max-duration", type=float, default=18.0)
    parser.add_argument("--sample-size", type=int, default=600)
    parser.add_argument("--seed", type=int, default=20260530)
    parser.add_argument("--num-speakers", type=int, default=0, help="Use a fixed speaker count instead of estimating k.")
    parser.add_argument("--max-speakers", type=int, default=12)
    parser.add_argument("--min-cluster-fraction", type=float, default=0.02)
    parser.add_argument("--min-silhouette", type=float, default=0.08)
    parser.add_argument("--model", default="speechbrain/spkrec-ecapa-voxceleb")
    parser.add_argument("--savedir", type=Path, default=Path(".cache/speechbrain/spkrec-ecapa-voxceleb"))
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    prefix_pairs = parse_prefix_map(args.prefix_map)
    fields, items, all_rows = load_items(args.manifest, args.bible_id, args.min_duration, args.max_duration, prefix_pairs)
    if len(items) < 4:
        raise SystemExit(f"not enough usable {args.bible_id} rows for clustering: {len(items)}")
    print(f"Loaded {len(items)} usable {args.bible_id} chunks", flush=True)

    if args.num_speakers > 0:
        speaker_count = args.num_speakers
        candidates: list[dict[str, Any]] = []
        reason = "fixed by --num-speakers"
        sample_items: list[RowItem] = []
    else:
        sample_items = choose_sample(items, args.sample_size, args.seed)
        sample_cache = args.out_dir / "sample_embeddings.npz"
        sample_embeddings = embed_items(sample_items, args.model, args.savedir, args.device, sample_cache)
        speaker_count, candidates, reason = choose_k(
            sample_embeddings,
            args.max_speakers,
            args.min_cluster_fraction,
            args.min_silhouette,
        )
    print(f"Using speaker_count={speaker_count} ({reason})", flush=True)

    full_cache = args.out_dir / "full_embeddings.npz"
    full_embeddings = embed_items(items, args.model, args.savedir, args.device, full_cache)
    raw_labels = cluster_all(full_embeddings, speaker_count)
    labels, label_mapping = relabel_by_size(raw_labels)

    assignments_path = args.out_dir / "speaker_assignments.tsv"
    counts = write_assignments(assignments_path, items, labels)
    assignment_lookup = {item.source_audio: f"spk{int(label):02d}" for item, label in zip(items, labels)}
    clustered_manifest_path = args.out_dir / "chunk_pairs.speaker_clustered.tsv"
    rewritten = write_clustered_manifest(clustered_manifest_path, fields, all_rows, assignment_lookup)

    durations: Counter[str] = Counter()
    for item, label in zip(items, labels):
        durations[f"spk{int(label):02d}"] += item.duration

    report = {
        "manifest": str(args.manifest),
        "bible_id": args.bible_id,
        "usable_chunks": len(items),
        "usable_hours": round(sum(item.duration for item in items) / 3600.0, 4),
        "sample_size": len(sample_items),
        "speaker_count": speaker_count,
        "reason": reason,
        "candidates": candidates,
        "cluster_counts": dict(sorted(counts.items())),
        "cluster_hours": {key: round(value / 3600.0, 4) for key, value in sorted(durations.items())},
        "raw_label_mapping": {str(key): value for key, value in sorted(label_mapping.items())},
        "assignments": str(assignments_path),
        "clustered_manifest": str(clustered_manifest_path),
        "rewritten_rows": rewritten,
        "model": args.model,
        "device": args.device,
        "min_duration": args.min_duration,
        "max_duration": args.max_duration,
    }
    report_path = args.out_dir / "speaker_cluster_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
