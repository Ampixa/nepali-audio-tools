"""Model-free unit tests for the pure functions. GPU/model behaviour is covered by SMOKE=1 run_all.sh."""

from __future__ import annotations

import io

import numpy as np
import pyarrow as pa
import pytest
import soundfile as sf

from qpipe import stage_audit, stage_build, stage_enrich, stage_speakers
from qpipe.common import audio_codec_from_path, decode_audio, video_id_from_segment_id

SR = 16000


def _sine(freq: float, sec: float, sr: int = SR, amp: float = 0.3) -> np.ndarray:
    t = np.arange(int(sec * sr)) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _encode(wav: np.ndarray, fmt: str, subtype: str) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, wav, SR, format=fmt, subtype=subtype)
    return buf.getvalue()


def test_video_id_parse():
    assert video_id_from_segment_id("yt_-0oNS4llPwQ_000003") == "-0oNS4llPwQ"
    assert video_id_from_segment_id("chirp2_abc") is None
    assert video_id_from_segment_id("") is None


def test_codec_from_path():
    assert audio_codec_from_path("x.flac") == "flac"
    assert audio_codec_from_path("x.opus") == "opus"
    assert audio_codec_from_path(None) == "unknown"


@pytest.mark.parametrize("fmt,subtype", [("FLAC", "PCM_16"), ("OGG", "OPUS")])
def test_decode_roundtrip(fmt, subtype):
    wav = _sine(220, 1.5)
    out, sr = decode_audio(_encode(wav, fmt, subtype), SR)
    assert sr == SR
    assert abs(len(out) - len(wav)) < SR // 10  # opus pads a few ms
    assert out.dtype == np.float32


def test_decode_rejects_garbage():
    with pytest.raises(Exception):
        decode_audio(b"not audio", SR)


def test_snr_and_ratios():
    quiet = np.zeros(SR, dtype=np.float32)
    loud = np.concatenate([quiet, _sine(300, 1.0, amp=0.5), quiet])
    snr = stage_enrich.snr_proxy_db(loud, SR)
    assert snr is not None and snr > 30
    assert stage_enrich.silence_ratio(loud, SR) == pytest.approx(2 / 3, abs=0.05)
    assert stage_enrich.clipping_ratio(np.ones(100, dtype=np.float32)) == 1.0
    assert stage_enrich.snr_proxy_db(np.zeros(10, dtype=np.float32), SR) is None


def test_loudest_window_picks_energy():
    wav = np.concatenate([np.zeros(3 * SR, np.float32), _sine(200, 2.0), np.zeros(3 * SR, np.float32)])
    win = stage_enrich.loudest_window(wav, SR, 2.0, hop_sec=0.1)
    assert len(win) == 2 * SR
    assert np.abs(win).mean() > 0.1
    short = _sine(200, 1.0)
    assert stage_enrich.loudest_window(short, SR, 6.0) is short


def test_f0_vote_on_synthetic_voices():
    low = stage_enrich.f0_median_hz(_sine(120, 1.0), SR)
    high = stage_enrich.f0_median_hz(_sine(220, 1.0), SR)
    assert low is not None and 110 < low < 130
    assert high is not None and 210 < high < 230
    assert stage_enrich.f0_median_hz(np.zeros(100, np.float32), SR) is None


def test_cluster_cosine_separates_two_voices():
    rng = np.random.default_rng(0)
    a = rng.normal(size=(20, 8)) + np.array([5, 0, 0, 0, 0, 0, 0, 0])
    b = rng.normal(size=(20, 8)) + np.array([0, 5, 0, 0, 0, 0, 0, 0])
    emb = stage_speakers._norm(np.vstack([a, b]))
    labels = stage_speakers.cluster_cosine(emb, 0.45)
    assert len(set(labels[:20])) == 1 and len(set(labels[20:])) == 1
    assert labels[0] != labels[20]
    assert stage_speakers.cluster_cosine(emb[:1], 0.45).tolist() == [0]


def test_vote_gender():
    assert stage_speakers.vote_gender(["M", "M", "M", "F"]) == ("M", 0.75)
    assert stage_speakers.vote_gender(["M", "F"]) == ("amb", None)
    assert stage_speakers.vote_gender(["M", "F", "M", "F"]) == ("amb", 0.5)
    assert stage_speakers.vote_gender([None, "M", "M", "M"]) == ("M", 1.0)


def test_cleanliness_and_style():
    assert stage_build.cleanliness_for(30.0, 0.05) == "clean"
    assert stage_build.cleanliness_for(30.0, 0.5) == "noisy"
    assert stage_build.cleanliness_for(15.0, None) == "moderate"
    assert stage_build.cleanliness_for(None, None) == "noisy"
    assert stage_build.style_for("Kantipur TV HD") == "news_formal_read"
    assert stage_build.style_for("Sushant Pradhan") == "spontaneous_conversational"
    assert stage_build.has_filler("अ म चाहिँ") and not stage_build.has_filler("नमस्ते")


def test_canonical_row_matches_schema():
    raw = {"id": "yt_abcdefghijk_000001", "audio": {"bytes": b"\x00", "path": "yt_abcdefghijk_000001.opus"},
           "text": "नमस्ते", "reference_text": "नमस्ते", "duration_sec": 4.5, "source": "youtube_run3",
           "license": "internal-youtube-derived", "sampling_rate": 16000, "video_id": "abcdefghijk",
           "source_url": "u", "channel": "nepalpress", "channel_id": "UC1", "title": "t", "caption_lang": "ne-orig",
           "caption_kind": "auto", "upload_date": "20260801", "segment_start_sec": 0.0, "segment_end_sec": 4.5}
    e = {"music_score": 0.01, "snr_proxy_db": 28.0, "noise_score": 0.1, "speech_score": 0.9, "laughter_score": 0.4,
         "breath_score": 0.0, "throatclear_score": 0.0, "cough_score": 0.0, "f0_median_hz": 120.0,
         "silence_ratio": 0.1, "clipping_ratio": 0.0}
    s = {"speaker_global_id": "r3_UC1_g0000", "speaker_video_local_id": "abcdefghijk:S00", "gender": "M",
         "gender_conf": 0.9, "speaker_total_hours": 1.25}
    row = stage_build.canonical_row(raw, e, s, "youtube_run3")
    table = pa.Table.from_pylist([row], schema=stage_build.SCHEMA)
    assert table.num_rows == 1
    assert row["audio_codec"] == "opus" and row["style"] == "news_formal_read" and row["genre"] == "news"
    assert row["cleanliness"] == "clean" and row["tier"] == "clean_tts" and row["laughter"] is True
    nospk = stage_build.canonical_row(raw, e, None, "youtube_run3")
    assert nospk["who_quality"] == "none" and nospk["gender"] == "amb"


def test_audit_summarize():
    t = pa.table({
        "id": ["yt_abcdefghijk_000001", "yt_abcdefghijk_000002", "yt_abcdefghijk_000002"],
        "video_id": ["abcdefghijk"] * 3, "channel_id": ["UC1"] * 3, "duration_sec": [3600.0, 1800.0, 1800.0],
        "audio_codec": ["flac", "opus", "opus"], "caption_kind": ["auto"] * 3, "sampling_rate": [16000] * 3,
        "shard_key": ["run3__data__shard-00000", "run3__data__ubuntu__shard-00000", "run3__data__ubuntu__shard-00000"],
    })
    s = stage_audit._summarize("run3", t)
    assert s["rows"] == 3 and s["hours"] == 2.0 and s["videos"] == 1 and s["duplicate_ids"] == 1
    assert s["per_subdir"]["data"]["hours"] == 1.0 and s["per_subdir"]["ubuntu"]["hours"] == 1.0
    assert s["id_video_mismatch"] == 0
