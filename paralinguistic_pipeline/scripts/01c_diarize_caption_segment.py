#!/usr/bin/env python3
"""Diarize a FULL video and segment it into clean TTS-length segments — long-audio safe.

Why this exists: `01b_force_align_transcript.py` runs wav2vec2 CTC alignment over the
whole audio at once (O(n^2) attention) and OOMs on anything past a few minutes (53 GiB
on a 10-min clip). The original corpus only worked because audio was pre-segmented.

This tool uses the two signals that scale to full podcasts:
  - pyannote/speaker-diarization-3.1 chunks internally -> speaker turns over hours of audio
  - YouTube auto-caption WORD-LEVEL timestamps (`<00:00:00.399><c> word</c>`) -> a clean,
    de-rolled word stream with per-word timing

Rolling auto-captions repeat earlier words each cue; we de-roll by keeping each unique
(timestamp, word). Words are tagged with the diarized speaker whose turn contains them,
then grouped into segments on speaker-change, pause > --pause, or length > --max-dur.
Output is TTS-ready segments: text + start/end + speaker_id `video:SPEAKER_NN`.

Falls back to cue-level text if a caption has no word tags (manual captions).
Run only on a preflighted heavy worker where the audio and captions live.
"""
import argparse
import glob
import html
import json
import os
import re
import sys
from pathlib import Path

import torch
from pyannote.audio import Pipeline

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "audio_cleaning"))
from host_safety import require_heavy_worker

TS = r"(\d\d):(\d\d):(\d\d)\.(\d\d\d)"
# consume the whole cue line incl. settings (align:start position:0%) up to the newline
CUE_HEAD = re.compile(rf"^{TS}\s*-->\s*{TS}[^\n]*\n", re.M)
WORD_TAG = re.compile(rf"<{TS}><c>\s*([^<]+)</c>")
CUE_BLOCK = re.compile(rf"{TS}\s*-->\s*{TS}[^\n]*\n(.*?)(?=\n\n|\n{TS}|\Z)", re.S)


def _is_setting(tok):
    """Drop stray WebVTT cue-setting tokens that can leak into text."""
    return bool(re.match(r"^(align|position|line|size|vertical):", tok)) or tok.endswith("%")


def _sec(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def parse_word_stream(path):
    """De-rolled [(ts, word)] from word-level caption tags; [] if none present."""
    txt = open(path, encoding="utf-8", errors="ignore").read()
    raw = []
    for blk in re.split(r"\n\n+", txt):
        head = CUE_HEAD.search(blk)
        if not head:
            continue
        cue_start = _sec(*head.groups()[:4])
        # Only tag-bearing lines hold NEW words; plain lines are rolling carryover -> skip.
        for line in blk[head.end():].split("\n"):
            if "<c>" not in line:
                continue
            lead = html.unescape(line.split("<", 1)[0]).replace(">>", " ")
            for w in lead.split():
                if not _is_setting(w):
                    raw.append((cue_start, w))
            for tm in WORD_TAG.finditer(line):
                ts = _sec(*tm.groups()[:4])
                for w in html.unescape(tm.group(5)).replace(">>", " ").split():
                    if not _is_setting(w):
                        raw.append((ts, w))
    seen, stream = set(), []
    for ts, w in raw:
        key = (round(ts, 3), w)
        if key in seen:
            continue
        seen.add(key)
        stream.append((ts, w))
    stream.sort(key=lambda x: x[0])
    return stream


def parse_cues(path):
    """Cue-level [(start, end, text)] fallback for manual (non-word-tagged) captions."""
    txt = open(path, encoding="utf-8", errors="ignore").read()
    cues = []
    for m in CUE_BLOCK.finditer(txt):
        st = _sec(*m.groups()[:4])
        en = _sec(*m.groups()[4:8])
        t = html.unescape(re.sub(r"<[^>]*>", "", m.group(9))).replace(">>", " ").strip()
        t = re.sub(r"\s+", " ", t)
        if t and not (cues and (t == cues[-1][2] or t in cues[-1][2])):
            cues.append((st, en, t))
    return cues


def diarize_turns(pipeline, audio_path):
    out = pipeline(audio_path)
    ann = getattr(out, "speaker_diarization", out)
    return [(seg.start, seg.end, spk) for seg, _, spk in ann.itertracks(yield_label=True)]


def speaker_at(t, turns):
    for ts, te, spk in turns:
        if ts <= t <= te:
            return spk
    best, best_ov = None, 0.0
    for ts, te, spk in turns:
        ov = min(t + 0.1, te) - max(t, ts)
        if ov > best_ov:
            best_ov, best = ov, spk
    return best


def segment_words(stream, turns, pause, max_dur):
    """Group the word stream into segments on speaker-change / pause / max length."""
    tagged = [(ts, w, speaker_at(ts, turns)) for ts, w in stream]
    segs, cur = [], []
    for ts, w, spk in tagged:
        if cur:
            p_ts, _, p_spk = cur[-1]
            if spk != p_spk or (ts - p_ts) > pause or (ts - cur[0][0]) > max_dur:
                segs.append(cur)
                cur = []
        cur.append((ts, w, spk))
    if cur:
        segs.append(cur)
    return segs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--captions-dir", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--device", required=True, choices=["cpu", "cuda", "mps"])
    ap.add_argument("--diarize-model", default="pyannote/speaker-diarization-3.1")
    ap.add_argument("--hf-token", default=None)
    ap.add_argument("--pause", type=float, default=0.7)
    ap.add_argument("--max-dur", type=float, default=15.0)
    ap.add_argument("--min-dur", type=float, default=1.0)
    a = ap.parse_args()

    require_heavy_worker("pyannote full-audio diarization")

    token = a.hf_token or os.environ.get("HF_TOKEN")
    try:
        pipeline = Pipeline.from_pretrained(a.diarize_model, token=token)
    except TypeError:
        pipeline = Pipeline.from_pretrained(a.diarize_model, use_auth_token=token)
    pipeline.to(torch.device(a.device))

    rows = [json.loads(l) for l in open(a.manifest) if l.strip()]
    # resume: skip videos already in the output (crash-recoverable long runs)
    done_vids = set()
    if os.path.exists(a.output):
        for line in open(a.output):
            try:
                done_vids.add(json.loads(line).get("video_id"))
            except json.JSONDecodeError:
                pass
    out = open(a.output, "a")
    done, failed, total_seg = len(done_vids), 0, 0
    if done_vids:
        print(f"resume: {len(done_vids)} videos already done, skipping", flush=True)
    for r in rows:
        vid, audio_path = r["audio_id"], r["audio_path"]
        if vid in done_vids:
            continue
        cap = None
        for lang in ("ne-orig", "ne"):
            p = os.path.join(a.captions_dir, f"{vid}.{lang}.vtt")
            if os.path.exists(p):
                cap = p
                break
        if not cap:
            hits = glob.glob(os.path.join(a.captions_dir, f"{vid}.*.vtt"))
            cap = hits[0] if hits else None
        if not cap:
            failed += 1
            continue
        try:
            turns = diarize_turns(pipeline, audio_path)
            stream = parse_word_stream(cap)
            emitted = []
            if stream:
                for seg in segment_words(stream, turns, a.pause, a.max_dur):
                    st, en = seg[0][0], seg[-1][0] + 0.4
                    if en - st < a.min_dur:
                        continue
                    spks = [s for _, _, s in seg if s]
                    spk = max(set(spks), key=spks.count) if spks else None
                    emitted.append((st, en, " ".join(w for _, w, _ in seg), spk))
            else:  # manual-caption fallback
                for st, en, t in parse_cues(cap):
                    spk = speaker_at((st + en) / 2, turns)
                    emitted.append((st, en, t, spk))
        except Exception as exc:  # noqa: BLE001 - log + skip, never silently drop
            failed += 1
            print(f"fail {vid}: {exc}", file=sys.stderr)
            continue
        for st, en, t, spk in emitted:
            out.write(json.dumps({
                "id": f"{vid}_{int(st * 1000):09d}",
                "video_id": vid, "audio_path": audio_path,
                "segment_start_sec": round(st, 3), "segment_end_sec": round(en, 3),
                "duration_sec": round(en - st, 3), "text": t,
                "speaker_id": f"{vid}:{spk}" if spk else None,
                "channel": r.get("channel"), "channel_id": r.get("channel_id"),
                "source": "youtube",
            }, ensure_ascii=False) + "\n")
            total_seg += 1
        out.flush()  # crash-safe + visible progress: persist each video's segments immediately
        done += 1
        print(f"[{done}/{len(rows)}] {vid}: {len(emitted)} segs (total {total_seg}, failed {failed})", flush=True)
    out.close()
    print(f"DONE: {done} videos, {total_seg} segments, {failed} failed", flush=True)


if __name__ == "__main__":
    main()
