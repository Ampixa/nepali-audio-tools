"""YAML-backed configuration.

The existing scripts bake every input and output into module-level constants with a
literal date suffix (``..._20260613.json``), so running on a new date means editing ~30
files. Everything tunable here lives in one YAML file instead, with defaults that work
unconfigured.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "discovery": {
        "seed_files": [],                 # extra TSVs of channel seeds
        "max_videos_per_channel": 5000,
        "min_duration_sec": 120,          # shorts and clips are not worth the pipeline
        "max_duration_sec": 6 * 3600,     # 6h+ is usually a 24/7 livestream rebroadcast
        "skip_live": True,
        "min_channel_p_nepali": 0.55,
        "min_video_p_nepali": 0.40,
        "query_grid": [
            "नेपाली पोडकास्ट", "नेपाली अन्तर्वार्ता", "नेपाली समाचार", "नेपाली छलफल",
            "नेपाली कथा", "नेपाली बहस", "नेपाली टक शो", "नेपाली भाषण",
            "nepali podcast", "nepali interview", "nepali talk show",
        ],
        "related_bfs_depth": 2,
    },
    "priority": {
        # priority_score = duration_weight * p_nepali * caption_bonus * channel_bonus
        "caption_bonus_native": 2.0,
        "caption_bonus_none": 1.0,
        "long_form_min_sec": 1200,
        "long_form_bonus": 1.5,
        "unseen_channel_bonus": 1.2,
    },
    "download": {
        # MEASURED, not guessed. A burst of 4-concurrent sustained ~700 audio-hours per
        # wall-hour, but the IP was bot-walled after 11 videos / 21 audio-hours. Fast
        # bursts buy a block, so the default is deliberately slower than the peak.
        "concurrency_per_host": 2,
        # Measured, not documented. See harvest/ytdlp.py for the sweep: on yt-dlp
        # 2026.09 only "default" and "visionos" return audio formats; the clients the
        # PO Token Guide recommends return none. Re-run `diagnose` after a yt-dlp bump.
        "client_ladder": ["default", "visionos", "mweb", "tv_simply"],
        "pot_provider_url": "http://127.0.0.1:4416",  # bind loopback: 0.0.0.0 had an RCE
        "format": "bestaudio/best",
        "probe_first_sec": 60,            # range-probe before committing to a full file
        "probe_enabled": True,
        "sleep_interval_sec": 3.0,
        "max_sleep_interval_sec": 12.0,
        # ONE shared ceiling on YouTube requests per egress IP per hour, drawn down by
        # BOTH probe and download. YouTube rate-limits the IP, not the stage, so separate
        # budgets would just let the two stages ban each other.
        #
        # Sized from the observed wall: ~82 probes plus ~13 download attempts (~95
        # requests) from one IP in a few minutes triggered it. 40/hour leaves real
        # headroom. Probe is the higher-volume consumer -- everything gets probed, only
        # what passes gets downloaded -- so it is the stage most likely to burn the IP.
        "max_requests_per_host_per_hour": 40,
        # Authentication is the remedy YouTube's own error points at. Either a cookies
        # file exported from a logged-in browser, or "chrome"/"firefox[:profile]" to read
        # them live. Use a throwaway account: cookies can get the account flagged.
        "cookiefile": None,
        "cookies_from_browser": None,
        "retries": 3,
        "socket_timeout_sec": 60,
        # How long an IP sits out after a bot wall. 900s is a starting point, not a
        # measured recovery time -- raise it if blocks recur quickly.
        "cooldown_sec": 1800,
        "max_attempts": 3,
    },
    "standardize": {
        "sample_rate": 16000,
        "channels": 1,
        # Measured and recorded, never applied: normalizing the stored file would erase
        # the level information the gating stage uses to judge recording quality.
        "measure_loudness": True,
        # Source Opus is ~51 MB/audio-hour and 16 kHz mono FLAC ~58 MB/audio-hour.
        # Keeping both for 29,000 gross hours is ~3.2 TB, so the source goes by default.
        "keep_source": False,
    },
    "diarize": {
        "model": "nvidia/diar_streaming_sortformer_4spk-v2.1",
        "latency_preset": "offline",      # best RTF; streaming presets are for live use
        "max_speakers": 4,
        "saturation_frac": 0.35,          # all-4-active share above this -> unreliable
        "min_turn_sec": 0.5,
    },
    "segment": {
        "vad": "silero",
        "min_sec": 1.2,
        "max_sec": 30.0,
        "target_sec": 15.0,
        "merge_gap_sec": 0.25,
        "pad_sec": 0.1,
    },
    "gate": {
        # Inherited from qpipe/stage_build.py:32-34. These are triage bands, NOT yet
        # calibrated against human review -- recalibrate from a listening pack before
        # trusting the clean/moderate split.
        "music_noisy_threshold": 0.20,
        "snr_clean_db": 25.0,
        "snr_moderate_db": 12.0,
        "nvv_threshold": 0.30,
        "dnsmos_clean": 3.0,
        "max_silence_ratio": 0.50,
        "max_clipping_ratio": 0.01,
        "max_overlap_ratio_tts": 0.0,     # any overlap disqualifies a TTS segment
        "calibrated": False,              # flipped once the listening pack has been run
    },
    "transcribe": {
        "asr_model": "voidash/nepali-fastconformer-hybrid-asr",
        "align_model": "gagan3012/wav2vec2-xlsr-nepali",
        "align_chunk_sec": 30.0,          # the existing aligner OOMs without chunking
        "min_devanagari_ratio": 0.55,
        "caption_max_sec": 12.0,
        "caption_max_chars": 120,
        "caption_min_chars": 8,
        "committee_enabled": False,
        "pass_cer": 0.08,
        "uncertain_cer": 0.20,
        "min_lang_conf": 0.60,
    },
    "enrich": {
        "ast_model": "MIT/ast-finetuned-audioset-10-10-0.4593",
        "speaker_model": "nvidia/speakerverification_en_titanet_large",
        "ecapa_model": "speechbrain/spkrec-ecapa-voxceleb",
        "ast_window_sec": 10.24,
        "embed_window_sec": 6.0,
        "gpu_batch": 32,
        "max_row_failure_rate": 0.05,     # a shard failing >5% aborts, never silently done
    },
    "speakers": {
        "within_video_threshold": 0.45,
        "within_channel_threshold": 0.30,
        # Deliberately unset: the cross-channel threshold MUST come from the calibration
        # sweep. A guessed loose value is what produced the chirp2 mega-cluster.
        "cross_channel_threshold": None,
        "target_false_merge_rate": 0.01,
        "min_segments_per_speaker": 3,
    },
    "publish": {
        "repo_id": None,
        "private": True,
        "shard_rows": 2000,
    },
    "runtime": {
        "work": "./work",
        "stale_claim_sec": 3600,
        "log_level": "INFO",
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))

    @classmethod
    def load(cls, path: Path | str | None = None) -> "Config":
        if path is None:
            return cls()
        import yaml

        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(_deep_merge(DEFAULTS, raw))

    def __getitem__(self, section: str) -> dict[str, Any]:
        return self.data[section]

    def get(self, dotted: str, default: Any = None) -> Any:
        """cfg.get('download.concurrency_per_host')"""
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node
