#!/usr/bin/env python3
"""Subcluster a Piper manifest using cached speaker embeddings for source audio."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import numpy as np


def load_embeddings(path: Path) -> dict[str, np.ndarray]:
    data = np.load(path, allow_pickle=False)
    keys = [str(item) for item in data["keys"].tolist()]
    embeddings = np.asarray(data["embeddings"], dtype=np.float32)
    return dict(zip(keys, embeddings, strict=True))


def normalize(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def parse_prefix_map(values: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for value in values:
        if "=" not in value:
            raise SystemExit(f"--prefix-map must be FROM=TO, got: {value}")
        old, new = value.split("=", 1)
        if old:
            pairs.append((old, new))
    return pairs


def map_key(value: str, pairs: list[tuple[str, str]]) -> str:
    for old, new in pairs:
        if value.startswith(old):
            return new + value[len(old) :]
    return value


def relabel_by_size(labels: np.ndarray, prefix: str) -> tuple[list[str], dict[int, str]]:
    counts = Counter(int(label) for label in labels)
    ordered = [label for label, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
    mapping = {old: f"{prefix}_sub{new:02d}" for new, old in enumerate(ordered)}
    return [mapping[int(label)] for label in labels], mapping


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--embeddings", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--speaker-prefix", default="spk00")
    parser.add_argument("--num-subclusters", type=int, default=6)
    parser.add_argument("--prefix-map", action="append", default=[])
    args = parser.parse_args()

    embedding_by_key = load_embeddings(args.embeddings)
    prefix_pairs = parse_prefix_map(args.prefix_map)
    with args.manifest.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise SystemExit(f"empty manifest: {args.manifest}")
        rows = list(reader)
        fields = list(reader.fieldnames)

    cluster_rows: list[dict[str, str]] = []
    vectors: list[np.ndarray] = []
    missing = 0
    for row in rows:
        source = map_key(str(row.get("original_audio") or row.get("audio_filepath") or row.get("audio_path") or ""), prefix_pairs)
        vector = embedding_by_key.get(source)
        if vector is None:
            missing += 1
            continue
        cluster_rows.append(row)
        vectors.append(vector)

    if len(vectors) <= args.num_subclusters:
        raise SystemExit(f"not enough matched embeddings: {len(vectors)}")

    from sklearn.cluster import AgglomerativeClustering
    from sklearn.metrics import silhouette_score

    matrix = normalize(np.vstack(vectors))
    raw_labels = AgglomerativeClustering(
        n_clusters=args.num_subclusters,
        metric="cosine",
        linkage="average",
    ).fit_predict(matrix)
    labels, label_mapping = relabel_by_size(raw_labels, args.speaker_prefix)
    score = float(silhouette_score(matrix, raw_labels, metric="cosine"))

    out_fields = list(fields)
    for field in ("original_speaker_id", "subcluster_id"):
        if field not in out_fields:
            out_fields.append(field)

    label_by_audio_path = {
        row.get("audio_path", ""): label for row, label in zip(cluster_rows, labels, strict=True)
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    counts: Counter[str] = Counter()
    durations: Counter[str] = Counter()
    written = 0
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=out_fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            row = dict(row)
            label = label_by_audio_path.get(row.get("audio_path", ""))
            if label:
                row["original_speaker_id"] = row.get("speaker_id", "")
                row["speaker_id"] = label
                row["subcluster_id"] = label
                counts[label] += 1
                durations[label] += float(row.get("duration_sec") or 0)
                written += 1
            writer.writerow(row)

    report = {
        "manifest": str(args.manifest),
        "embeddings": str(args.embeddings),
        "out": str(args.out),
        "matched_rows": len(cluster_rows),
        "missing_embedding_rows": missing,
        "num_subclusters": args.num_subclusters,
        "silhouette_cosine": round(score, 4),
        "cluster_counts": dict(sorted(counts.items())),
        "cluster_hours": {key: round(value / 3600, 4) for key, value in sorted(durations.items())},
        "raw_label_mapping": {str(key): value for key, value in sorted(label_mapping.items())},
        "written_rows": written,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
