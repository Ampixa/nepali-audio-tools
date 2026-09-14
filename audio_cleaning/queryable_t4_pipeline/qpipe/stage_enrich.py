"""Stage 3: per-segment enrichment on GPU. One process per GPU, shards split by index.

Per segment (decoded in memory from the parquet FLAC/Opus bytes, never written to disk):
  - SNR proxy (p90 - p5 of 20 ms frame RMS dB), clipping and silence ratios
  - AudioSet AST, sigmoid per label: music / noise / speech + NVV (laughter, breath,
    throat clear, cough). Sigmoid, not softmax: GOAL.md records the softmax music score
    as broken.
  - f0 median (parselmouth, 70-260 Hz) and a per-clip M/F vote at 165 Hz
  - ECAPA speaker embedding of the loudest 6 s window (avoids the silence collapse that
    broke chirp2 clustering on fixed 4 s excerpts)
Outputs enrich/<shard_key>.jsonl + embeds/<shard_key>.npz + enrich/<shard_key>.done.
A shard without .done is redone from scratch on restart.
"""

from __future__ import annotations

import json
import logging
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from .common import (ENRICHMENT_VERSION, TARGET_SR, Layout, decode_audio, list_raw_shards,
                     shard_key, write_json)
from .tracking import Tracker

LOG = logging.getLogger("qpipe.enrich")

AST_MODEL = "MIT/ast-finetuned-audioset-10-10-0.4593"
ECAPA_SOURCE = "speechbrain/spkrec-ecapa-voxceleb"
AST_WINDOW_SEC = 10.24
ECAPA_WINDOW_SEC = 6.0
F0_FLOOR, F0_CEIL, F0_GENDER_SPLIT = 70.0, 260.0, 165.0
MAX_ROW_FAILURE_RATE = 0.05
SAMPLE_ROWS_PER_SHARD = 6  # rows per shard sent to the W&B listening table (audio + scores)

MUSIC_TERMS = ("music", "singing", "song", "chant", "choir", "rapping", "musical instrument",
               "guitar", "piano", "drum", "percussion", "violin", "flute", "harmonica", "sitar",
               "tabla", "orchestra")
NOISE_TERMS = ("noise", "applause", "cheering", "crowd", "traffic", "vehicle", "engine", "typing",
               "keyboard", "static", "wind", "rain", "thunder", "clatter", "knock", "door")
SPEECH_TERMS = ("speech", "conversation", "narration")
LAUGH_TERMS = ("laughter", "giggle", "snicker", "belly laugh", "chuckle")
BREATH_TERMS = ("breathing",)
THROAT_TERMS = ("throat clearing",)
COUGH_TERMS = ("cough", "sneeze", "sniff")


def frame_rms_db(wav: np.ndarray, sr: int, frame_ms: int = 20) -> np.ndarray:
    frame = max(1, int(sr * frame_ms / 1000))
    n = len(wav) // frame
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    rms = np.sqrt(np.mean(wav[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(rms + 1e-9)


def snr_proxy_db(wav: np.ndarray, sr: int) -> float | None:
    db = frame_rms_db(wav, sr)
    if db.size < 3:
        return None
    return float(np.percentile(db, 90) - np.percentile(db, 5))


def silence_ratio(wav: np.ndarray, sr: int, floor_db: float = -50.0) -> float:
    db = frame_rms_db(wav, sr)
    return float((db < floor_db).mean()) if db.size else 1.0


def clipping_ratio(wav: np.ndarray, thresh: float = 0.99) -> float:
    return float((np.abs(wav) >= thresh).mean()) if wav.size else 0.0


def loudest_window(wav: np.ndarray, sr: int, window_sec: float, hop_sec: float = 0.5) -> np.ndarray:
    """The window of `window_sec` with the highest RMS energy (whole clip if shorter)."""
    win = int(window_sec * sr)
    if len(wav) <= win:
        return wav
    hop = max(1, int(hop_sec * sr))
    sq = np.concatenate([[0.0], np.cumsum(wav.astype(np.float64) ** 2)])
    starts = np.arange(0, len(wav) - win + 1, hop)
    energy = sq[starts + win] - sq[starts]
    s = int(starts[int(np.argmax(energy))])
    return wav[s: s + win]


def f0_median_hz(wav: np.ndarray, sr: int) -> float | None:
    import parselmouth

    if len(wav) < sr // 4:
        return None
    snd = parselmouth.Sound(wav.astype(np.float64), sampling_frequency=sr)
    pitch = snd.to_pitch(pitch_floor=F0_FLOOR, pitch_ceiling=F0_CEIL)
    f = pitch.selected_array["frequency"]
    f = f[f > 0]
    return float(np.median(f)) if len(f) >= 10 else None


def _label_indices(id2label: dict[int, str], terms: tuple[str, ...]) -> list[int]:
    idx = [i for i, l in id2label.items() if any(t in l.lower() for t in terms)]
    if not idx:
        raise RuntimeError(f"no AudioSet labels matched {terms}")
    return idx


class Models:
    def __init__(self, device: str, cache_dir: Path, ast_model: str = AST_MODEL,
                 ecapa_source: str = ECAPA_SOURCE, gpu_batch: int = 32) -> None:
        import torch
        from transformers import ASTFeatureExtractor, ASTForAudioClassification

        self.device = torch.device(device)
        self.gpu_batch = max(1, gpu_batch)
        self.fp16 = self.device.type == "cuda"
        self.ast = ASTForAudioClassification.from_pretrained(ast_model, cache_dir=cache_dir).to(self.device).eval()
        if self.fp16:
            self.ast = self.ast.half()
        self.ast_fe = ASTFeatureExtractor.from_pretrained(ast_model, cache_dir=cache_dir)
        id2label = self.ast.config.id2label
        self.groups = {
            "music_score": _label_indices(id2label, MUSIC_TERMS),
            "noise_score": _label_indices(id2label, NOISE_TERMS),
            "speech_score": _label_indices(id2label, SPEECH_TERMS),
            "laughter_score": _label_indices(id2label, LAUGH_TERMS),
            "breath_score": _label_indices(id2label, BREATH_TERMS),
            "throatclear_score": _label_indices(id2label, THROAT_TERMS),
            "cough_score": _label_indices(id2label, COUGH_TERMS),
        }
        # speechbrain's optional k2 import must not break import on boxes without k2.
        sys.modules.setdefault("k2", types.ModuleType("k2"))
        from speechbrain.inference.speaker import EncoderClassifier

        self.ecapa = EncoderClassifier.from_hparams(source=ecapa_source, savedir=str(cache_dir / "ecapa"),
                                                    run_opts={"device": device})
        self.ecapa.eval()
        LOG.info("models ready on %s (fp16=%s)", device, self.fp16)

    def _adaptive(self, fn, clips: list, what: str) -> list:
        """Run fn on sub-batches of at most self.gpu_batch; halve the batch on CUDA OOM."""
        import torch

        out: list = []
        i = 0
        while i < len(clips):
            chunk = clips[i: i + self.gpu_batch]
            try:
                out.extend(fn(chunk))
                i += len(chunk)
            except torch.OutOfMemoryError as exc:
                torch.cuda.empty_cache()
                if self.gpu_batch <= 1:
                    raise RuntimeError(f"{what}: CUDA OOM even at batch size 1") from exc
                self.gpu_batch = max(1, self.gpu_batch // 2)
                LOG.warning("%s: CUDA OOM, retrying with gpu_batch=%d", what, self.gpu_batch)
        return out

    def ast_scores(self, clips: list[np.ndarray]) -> list[dict[str, float]]:
        return self._adaptive(self._ast_scores_batch, clips, "AST")

    def _ast_scores_batch(self, clips: list[np.ndarray]) -> list[dict[str, float]]:
        import torch

        feats = self.ast_fe(clips, sampling_rate=TARGET_SR, return_tensors="pt")
        x = feats.input_values.to(self.device)
        if self.fp16:
            x = x.half()
        with torch.no_grad():
            probs = torch.sigmoid(self.ast(x).logits.float()).cpu().numpy()
        return [{k: round(float(p[idx].max()), 5) for k, idx in self.groups.items()} for p in probs]

    def ecapa_embed(self, clips: list[np.ndarray]) -> np.ndarray:
        rows = self._adaptive(lambda c: list(self._ecapa_embed_batch(c)), clips, "ECAPA")
        return np.vstack(rows) if rows else np.zeros((0, 192), np.float32)

    def _ecapa_embed_batch(self, clips: list[np.ndarray]) -> np.ndarray:
        import torch

        lens = [len(c) for c in clips]
        m = max(lens)
        batch = torch.zeros(len(clips), m)
        for j, c in enumerate(clips):
            batch[j, : len(c)] = torch.from_numpy(c)
        wav_lens = torch.tensor([l / m for l in lens])
        with torch.no_grad():
            emb = self.ecapa.encode_batch(batch.to(self.device), wav_lens.to(self.device))
        emb = emb.squeeze(1).float().cpu().numpy()
        return emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9)


def _cpu_features(wav: np.ndarray) -> dict:
    f0 = f0_median_hz(wav, TARGET_SR)
    return {
        "snr_proxy_db": None if (s := snr_proxy_db(wav, TARGET_SR)) is None else round(s, 3),
        "silence_ratio": round(silence_ratio(wav, TARGET_SR), 4),
        "clipping_ratio": round(clipping_ratio(wav), 5),
        "peak_abs": round(float(np.abs(wav).max()), 4) if wav.size else 0.0,
        "f0_median_hz": None if f0 is None else round(f0, 2),
        "f0_vote": None if f0 is None else ("M" if f0 < F0_GENDER_SPLIT else "F"),
    }


def enrich_shard(layout: Layout, key: str, shard: Path, models: Models, batch_size: int,
                 limit_rows: int, cpu_workers: int, tracker: Tracker | None = None,
                 samples: list | None = None) -> dict:
    skey = shard_key(layout, key, shard)
    out_jsonl = layout.enrich / f"{skey}.jsonl"
    out_npz = layout.embeds / f"{skey}.npz"
    done = layout.enrich / f"{skey}.done"
    if done.exists():
        LOG.info("%s: done marker present, skipping", skey)
        return {"shard": skey, "skipped": True}
    for p in (out_jsonl, out_npz):
        if p.exists():
            LOG.warning("%s: removing partial output %s", skey, p)
            p.unlink()

    pf = pq.ParquetFile(shard)
    names = set(pf.schema_arrow.names)
    for c in ("id", "audio", "video_id", "duration_sec"):
        if c not in names:
            raise ValueError(f"{shard}: column {c} missing")
    t0 = time.time()
    n_rows = n_fail = n_sampled = 0
    ids: list[str] = []
    vids: list[str] = []
    embs: list[np.ndarray] = []
    pool = ThreadPoolExecutor(max_workers=cpu_workers)
    with out_jsonl.open("w", encoding="utf-8") as fh:
        for batch in pf.iter_batches(batch_size=batch_size, columns=["id", "audio", "video_id", "duration_sec"]):
            rows = batch.to_pylist()
            if limit_rows and n_rows >= limit_rows:
                break
            if limit_rows:
                rows = rows[: max(0, limit_rows - n_rows)]
            decoded: list[tuple[dict, np.ndarray | None, str | None]] = []
            for r in rows:
                audio = r["audio"]
                blob = audio.get("bytes") if isinstance(audio, dict) else audio
                try:
                    if not blob:
                        raise ValueError("empty audio bytes")
                    wav, _ = decode_audio(blob, TARGET_SR)
                    decoded.append((r, wav, None))
                except Exception as exc:  # per-row: recorded, counted, never silent
                    n_fail += 1
                    LOG.warning("%s: decode failed for %s: %s: %s", skey, r["id"], type(exc).__name__, exc)
                    decoded.append((r, None, f"{type(exc).__name__}: {exc}"))
            ok = [(r, w) for r, w, e in decoded if w is not None]
            ast_out = models.ast_scores([loudest_window(w, TARGET_SR, AST_WINDOW_SEC) for _, w in ok]) if ok else []
            emb_out = models.ecapa_embed([loudest_window(w, TARGET_SR, ECAPA_WINDOW_SEC) for _, w in ok]) if ok else np.zeros((0, 192))
            cpu_out = list(pool.map(_cpu_features, [w for _, w in ok])) if ok else []
            j = 0
            for r, wav, err in decoded:
                rec = {"id": r["id"], "video_id": r["video_id"], "shard_key": skey,
                       "duration_sec": float(r["duration_sec"] or 0), "enrichment_version": ENRICHMENT_VERSION,
                       "decode_ok": err is None, "decode_error": err}
                if err is None:
                    rec["decoded_sec"] = round(len(wav) / TARGET_SR, 3)
                    rec.update(cpu_out[j])
                    rec.update(ast_out[j])
                    ids.append(r["id"])
                    vids.append(r["video_id"] or "")
                    embs.append(emb_out[j])
                    if samples is not None and tracker is not None and n_sampled < SAMPLE_ROWS_PER_SHARD \
                            and n_rows % max(1, batch_size * 3) == 0:
                        samples.append([skey, r["id"], tracker.audio(wav, TARGET_SR, r["id"]),
                                        rec.get("snr_proxy_db"), rec.get("music_score"), rec.get("noise_score"),
                                        rec.get("speech_score"), rec.get("laughter_score"), rec.get("f0_median_hz"),
                                        rec.get("f0_vote"), rec.get("silence_ratio")])
                        n_sampled += 1
                    j += 1
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                n_rows += 1
            if n_rows % (batch_size * 20) == 0:
                el = time.time() - t0
                LOG.info("%s: %d rows (%d failed) %.1f rows/s", skey, n_rows, n_fail, n_rows / max(el, 1e-6))
                if tracker is not None:
                    tracker.log({"progress/rows_in_shard": n_rows, "progress/rows_per_sec": n_rows / max(el, 1e-6),
                                 "progress/decode_failed": n_fail, "progress/gpu_batch": models.gpu_batch})
    pool.shutdown(wait=True)
    if n_rows == 0:
        raise RuntimeError(f"{skey}: shard produced zero rows")
    if n_fail / n_rows > MAX_ROW_FAILURE_RATE:
        raise RuntimeError(f"{skey}: {n_fail}/{n_rows} rows failed to decode (> {MAX_ROW_FAILURE_RATE:.0%}); "
                           f"refusing to mark done. See {out_jsonl}")
    np.savez(out_npz, ids=np.asarray(ids), video_ids=np.asarray(vids),
             emb=np.vstack(embs).astype(np.float32) if embs else np.zeros((0, 192), np.float32))
    stats = {"shard": skey, "rows": n_rows, "decode_failed": n_fail, "seconds": round(time.time() - t0, 1),
             "rows_per_sec": round(n_rows / max(time.time() - t0, 1e-6), 2), "gpu_batch_final": models.gpu_batch}
    write_json(done, stats)
    LOG.info("%s: DONE %s", skey, stats)
    return stats


SAMPLE_COLUMNS = ["shard", "id", "audio", "snr_proxy_db", "music_score", "noise_score", "speech_score",
                  "laughter_score", "f0_median_hz", "f0_vote", "silence_ratio"]


def run(layout: Layout, keys: list[str], device: str, worker_index: int = 0, num_workers: int = 1,
        batch_size: int = 32, limit_rows: int = 0, cpu_workers: int = 4, max_shards: int = 0,
        tracker: Tracker | None = None) -> list[dict]:
    layout.ensure()
    if num_workers < 1 or not (0 <= worker_index < num_workers):
        raise ValueError("need 0 <= worker_index < num_workers")
    shards = [(k, s) for k in keys for s in list_raw_shards(layout, k)]
    mine = shards[worker_index::num_workers]
    if max_shards:
        mine = mine[:max_shards]
    LOG.info("worker %d/%d: %d of %d shards on %s", worker_index, num_workers, len(mine), len(shards), device)
    models = Models(device, layout.models, gpu_batch=batch_size)
    results = []
    samples: list = []
    total_rows = total_fail = 0
    t_start = time.time()
    for n, (key, shard) in enumerate(mine):
        stats = enrich_shard(layout, key, shard, models, batch_size, limit_rows, cpu_workers, tracker, samples)
        results.append(stats)
        if not stats.get("skipped"):
            total_rows += stats["rows"]
            total_fail += stats["decode_failed"]
            if tracker is not None:
                tracker.log({"shard/rows": stats["rows"], "shard/rows_per_sec": stats["rows_per_sec"],
                             "shard/decode_failed": stats["decode_failed"], "shard/seconds": stats["seconds"],
                             "shard/gpu_batch_final": stats["gpu_batch_final"], "shards_done": n + 1,
                             "worker/rows_total": total_rows,
                             "worker/rows_per_sec_overall": total_rows / max(time.time() - t_start, 1e-6)})
    write_json(layout.enrich / f"worker{worker_index}_of{num_workers}.json", results)
    if tracker is not None:
        tracker.table("samples/enriched_clips", SAMPLE_COLUMNS, samples)
        tracker.summary({"worker/shards": len(mine), "worker/rows_total": total_rows,
                         "worker/decode_failed_total": total_fail,
                         "worker/seconds": round(time.time() - t_start, 1)})
    return results
