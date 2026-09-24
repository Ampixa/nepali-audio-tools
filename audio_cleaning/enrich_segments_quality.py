#!/usr/bin/env python3
"""Enrich diarized segments with per-segment audio quality + sliced audio.

For full-video sources (01c output): slice each segment out of the full video, save it
as a 16 kHz FLAC (reused downstream by ECAPA clustering, gender, and the parquet builder),
and score it for background music / noise with SIGMOID AST (the softmax score is broken —
see ast-enrichment-softmax-finding) plus an SNR proxy.

Output: an enriched manifest with slice_path, music_score, speech_score, noise_score,
music_heavy, snr_proxy_db added to each diarized segment. Resumable (skips slices already
present). Run only on a preflighted heavy worker where the source audio lives.
"""
import argparse
import json
import os
import sys

import numpy as np
import soundfile as sf
import torch
from transformers import ASTForAudioClassification, AutoFeatureExtractor

from host_safety import require_heavy_worker

TARGET_SR = 16000


def label_index(id2label, *names):
    want = {n.lower() for n in names}
    return [i for i, l in id2label.items() if l.lower() in want]


def snr_proxy_db(wav):
    """p90-p5 frame-energy spread in dB — cheap SNR proxy."""
    if wav.size < TARGET_SR // 5:
        return None
    frame = TARGET_SR // 50
    n = len(wav) // frame
    if n < 3:
        return None
    rms = np.sqrt(np.mean(wav[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    return float(np.percentile(db, 90) - np.percentile(db, 5))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, help="01c diarized segments jsonl")
    ap.add_argument("--output", required=True)
    ap.add_argument("--slices-dir", required=True)
    ap.add_argument("--device", required=True, choices=["cpu", "cuda", "mps"])
    ap.add_argument("--model", default="MIT/ast-finetuned-audioset-10-10-0.4593")
    ap.add_argument("--music-thresh", type=float, default=0.5)
    ap.add_argument("--limit", type=int, default=0, help="0 = all (for quick tests)")
    a = ap.parse_args()

    require_heavy_worker("AST audio-quality enrichment")

    os.makedirs(a.slices_dir, exist_ok=True)
    device = torch.device(a.device)
    model = ASTForAudioClassification.from_pretrained(a.model).to(device).eval()
    fe = AutoFeatureExtractor.from_pretrained(a.model)
    id2label = model.config.id2label
    music_idx = label_index(id2label, "Music")
    speech_idx = label_index(id2label, "Speech")
    noise_idx = label_index(id2label, "Noise", "White noise", "Pink noise", "Environmental noise")
    if not (music_idx and speech_idx):
        print("AST label lookup failed", file=sys.stderr)
        sys.exit(1)

    rows = [json.loads(l) for l in open(a.manifest) if l.strip()]
    if a.limit:
        rows = rows[: a.limit]

    done = set()
    if os.path.exists(a.output):
        for line in open(a.output):
            try:
                done.add(json.loads(line)["id"])
            except (json.JSONDecodeError, KeyError):
                pass
    out = open(a.output, "a")

    info_cache = {}
    n, failed = 0, 0
    for r in rows:
        if r.get("id") in done:
            continue
        src = r["audio_path"]
        try:
            if src not in info_cache:
                info_cache[src] = sf.info(src).samplerate
            sr0 = info_cache[src]
            st = int(float(r["segment_start_sec"]) * sr0)
            en = int(float(r["segment_end_sec"]) * sr0)
            wav, _ = sf.read(src, start=st, stop=en, dtype="float32")
            if wav.ndim > 1:
                wav = wav.mean(axis=1)
            if sr0 != TARGET_SR:
                wav = torch.nn.functional.interpolate(
                    torch.tensor(wav).view(1, 1, -1),
                    size=int(len(wav) * TARGET_SR / sr0), mode="linear", align_corners=False,
                ).view(-1).numpy()
            slice_path = os.path.join(a.slices_dir, f"{r['id']}.flac")
            sf.write(slice_path, wav, TARGET_SR, format="FLAC", subtype="PCM_16")
            inputs = fe(wav, sampling_rate=TARGET_SR, return_tensors="pt")
            with torch.no_grad():
                logits = model(inputs.input_values.to(device)).logits
            probs = torch.sigmoid(logits)[0].cpu().numpy()
            music = float(max(probs[i] for i in music_idx))
            speech = float(max(probs[i] for i in speech_idx))
            noise = float(max(probs[i] for i in noise_idx)) if noise_idx else None
        except Exception as exc:  # noqa: BLE001 - log + skip, never silently drop
            failed += 1
            print(f"fail {r.get('id')}: {exc}", file=sys.stderr)
            continue
        rec = dict(r)
        rec.update({
            "slice_path": slice_path,
            "music_score": round(music, 4),
            "speech_score": round(speech, 4),
            "noise_score": round(noise, 4) if noise is not None else None,
            "music_heavy": music >= a.music_thresh,
            "snr_proxy_db": snr_proxy_db(wav),
        })
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        n += 1
        if n % 500 == 0:
            print(f"enriched {n} (failed {failed})", flush=True)
    out.close()
    print(f"DONE: enriched {n}, failed {failed}", flush=True)


if __name__ == "__main__":
    main()
