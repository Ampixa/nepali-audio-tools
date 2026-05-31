#!/usr/bin/env python3
"""Estimate corpus-level speaker count from Limbu verse chunks.

This uses SpeechBrain ECAPA speaker embeddings and agglomerative clustering.
It is meant to answer whether the Bible audio should be treated as one voice
or a small multi-speaker corpus before building Piper speaker IDs.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import Counter
from pathlib import Path

import numpy as np


def load_rows(path: Path, bible_id: str, min_duration: float, max_duration: float) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if bible_id and row.get("bible_id") != bible_id:
                continue
            try:
                duration = float(row.get("duration") or row.get("duration_sec") or 0.0)
            except ValueError:
                continue
            if duration < min_duration or duration > max_duration:
                continue
            audio = Path(row.get("audio_filepath") or row.get("audio_path") or "")
            if not audio.exists():
                continue
            row["_duration_float"] = f"{duration:.6f}"
            rows.append(row)
    return rows


def choose_rows(rows: list[dict[str, str]], max_samples: int, seed: int) -> list[dict[str, str]]:
    if max_samples <= 0 or len(rows) <= max_samples:
        return rows
    rng = random.Random(seed)
    # Stratify roughly by book so a late-book narrator change is not missed.
    by_book: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_book.setdefault(row.get("book_id") or "book", []).append(row)
    chosen: list[dict[str, str]] = []
    per_book = max(1, math.ceil(max_samples / max(len(by_book), 1)))
    for book in sorted(by_book):
        group = by_book[book]
        if len(group) <= per_book:
            chosen.extend(group)
        else:
            indexes = sorted(rng.sample(range(len(group)), per_book))
            chosen.extend(group[i] for i in indexes)
    if len(chosen) > max_samples:
        chosen = sorted(rng.sample(chosen, max_samples), key=lambda row: (row.get("book_id", ""), row.get("chapter", ""), row.get("verse", "")))
    return chosen


def embed_rows(rows: list[dict[str, str]], model_name: str, savedir: Path, device: str) -> np.ndarray:
    import torch
    import soundfile as sf
    import torchaudio
    from speechbrain.inference.speaker import EncoderClassifier

    classifier = EncoderClassifier.from_hparams(
        source=model_name,
        savedir=str(savedir),
        run_opts={"device": device},
    )
    embeddings: list[np.ndarray] = []
    for index, row in enumerate(rows, start=1):
        audio_path = Path(row.get("audio_filepath") or row.get("audio_path") or "")
        audio, sample_rate = sf.read(str(audio_path), always_2d=True)
        signal = torch.from_numpy(audio.T).float()
        if signal.shape[0] > 1:
            signal = signal.mean(dim=0, keepdim=True)
        if sample_rate != 16000:
            signal = torchaudio.functional.resample(signal, sample_rate, 16000)
        with torch.no_grad():
            emb = classifier.encode_batch(signal.to(device)).squeeze().detach().cpu().numpy()
        embeddings.append(np.asarray(emb, dtype=np.float32).reshape(-1))
        if index % 50 == 0:
            print(f"  embedded {index}/{len(rows)}", flush=True)
    matrix = np.vstack(embeddings)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def cluster_embeddings(embeddings: np.ndarray, max_speakers: int, min_cluster_fraction: float) -> tuple[int, list[dict], np.ndarray]:
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.metrics import silhouette_score

    n = embeddings.shape[0]
    upper = min(max_speakers, n - 1)
    candidates: list[dict] = []
    best_labels = np.zeros(n, dtype=int)
    best_score = -1.0
    best_k = 1

    for k in range(2, upper + 1):
        labels = AgglomerativeClustering(n_clusters=k, metric="cosine", linkage="average").fit_predict(embeddings)
        counts = Counter(int(label) for label in labels)
        smallest_fraction = min(counts.values()) / n
        score = float(silhouette_score(embeddings, labels, metric="cosine"))
        item = {
            "k": k,
            "silhouette": score,
            "cluster_counts": dict(sorted(counts.items())),
            "smallest_cluster_fraction": smallest_fraction,
        }
        candidates.append(item)
        if smallest_fraction >= min_cluster_fraction and score > best_score:
            best_score = score
            best_k = k
            best_labels = labels

    return best_k, candidates, best_labels


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--bible-id", default="LIFWBT")
    parser.add_argument("--max-samples", type=int, default=400)
    parser.add_argument("--seed", type=int, default=20260529)
    parser.add_argument("--min-duration", type=float, default=3.0)
    parser.add_argument("--max-duration", type=float, default=18.0)
    parser.add_argument("--max-speakers", type=int, default=8)
    parser.add_argument("--min-cluster-fraction", type=float, default=0.03)
    parser.add_argument("--min-silhouette", type=float, default=0.12)
    parser.add_argument("--model", default="speechbrain/spkrec-ecapa-voxceleb")
    parser.add_argument("--savedir", type=Path, default=Path("/home/ubuntu/.cache/speechbrain/spkrec-ecapa-voxceleb"))
    parser.add_argument("--device", default="cuda:0")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    rows = load_rows(args.manifest, args.bible_id, args.min_duration, args.max_duration)
    rows = choose_rows(rows, args.max_samples, args.seed)
    if len(rows) < 4:
        raise SystemExit("not enough rows for speaker estimation")
    print(f"Estimating speakers from {len(rows)} chunks")

    embeddings = embed_rows(rows, args.model, args.savedir, args.device)
    best_k, candidates, labels = cluster_embeddings(embeddings, args.max_speakers, args.min_cluster_fraction)
    best_candidate = next((item for item in candidates if item["k"] == best_k), None)
    recommended = best_k
    reason = "best valid silhouette"
    if not best_candidate or best_candidate["silhouette"] < args.min_silhouette:
        recommended = 1
        labels = np.zeros(len(rows), dtype=int)
        reason = f"best silhouette below {args.min_silhouette}"

    assignments_path = args.out_dir / "speaker_sample_assignments.tsv"
    with assignments_path.open("w", encoding="utf-8", newline="") as handle:
        fields = ["audio_filepath", "speaker_cluster", "duration", "book_id", "chapter", "verse", "text"]
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row, label in zip(rows, labels):
            writer.writerow(
                {
                    "audio_filepath": row.get("audio_filepath") or row.get("audio_path") or "",
                    "speaker_cluster": f"spk{int(label):02d}",
                    "duration": row.get("_duration_float", ""),
                    "book_id": row.get("book_id", ""),
                    "chapter": row.get("chapter", ""),
                    "verse": row.get("verse", ""),
                    "text": row.get("text", ""),
                }
            )

    report = {
        "manifest": str(args.manifest),
        "bible_id": args.bible_id,
        "sample_count": len(rows),
        "recommended_speakers": recommended,
        "reason": reason,
        "candidates": candidates,
        "assignments": str(assignments_path),
    }
    (args.out_dir / "speaker_estimate.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
