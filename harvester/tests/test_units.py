"""Model-free unit tests. No GPU, no network, no model downloads.

These cover the logic that is easy to get silently wrong and expensive to discover
later: caption-track classification, the language gate, the state machine, and dedupe.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harvest import backfill, db, discover  # noqa: E402
from harvest.common import (devanagari_ratio, normalize_text, segment_id,  # noqa: E402
                            text_sha1, video_id_from_segment_id)
from harvest.config import Config  # noqa: E402
from harvest.langid import (HINDI_MARKERS, NEPALI_MARKERS,  # noqa: E402
                            blend_with_channel_prior, score_text)
from harvest.youtube_api import (COSTS, parse_iso8601_duration,  # noqa: E402
                                 uploads_playlist_id)
from harvest.ytdlp import (BlockedError, PermanentError,  # noqa: E402
                           classify_caption_tracks, classify_error, is_native_track)


@pytest.fixture()
def conn():
    with tempfile.TemporaryDirectory() as td:
        c = db.connect(Path(td) / "state.db")
        db.init_schema(c)
        yield c


# --- caption classification ---------------------------------------------------

def test_native_track_requires_lang_without_tlang():
    native = {"url": "https://youtube.com/api/timedtext?v=X&lang=ne", "name": "Nepali"}
    translated = {"url": "https://youtube.com/api/timedtext?v=X&lang=en&tlang=ne",
                  "name": "Nepali"}
    assert is_native_track(native, "ne") is True
    # The whole transcript policy rests on this: a tlang= track is a machine translation
    # of some other language and is not evidence of Nepali speech.
    assert is_native_track(translated, "ne") is False


def test_translated_only_video_has_no_native_caption():
    info = {"subtitles": {}, "automatic_captions": {
        "ne": [{"url": "...lang=hi&tlang=ne", "name": "Nepali"}]}}
    out = classify_caption_tracks(info)
    assert out["has_native_nepali"] is False
    assert out["caption_kind"] == "translated"
    assert out["auto_translated_nepali"] == ["ne"]


def test_manual_captions_outrank_auto():
    info = {"subtitles": {"ne": [{"url": "x"}]},
            "automatic_captions": {"ne": [{"url": "...lang=ne"}]}}
    out = classify_caption_tracks(info)
    assert out["caption_kind"] == "manual"
    assert out["has_native_nepali"] is True


def test_auto_language_list_is_bounded():
    # YouTube advertises ~200 translation targets; storing them all bloats every row.
    info = {"subtitles": {}, "automatic_captions": {f"l{i}": [] for i in range(200)}}
    assert len(classify_caption_tracks(info)["auto_all"]) <= 40


# --- language gate ------------------------------------------------------------

def test_marker_sets_are_disjoint():
    # A token in both sets scores for both sides and carries no signal. `आज` was in
    # both; the import-time guard in langid.py exists to stop that returning.
    assert not (NEPALI_MARKERS & HINDI_MARKERS)


@pytest.mark.parametrize("text", [
    "नेपालको अर्थतन्त्रको बारेमा कुरा गर्दै छौं, यो राम्रो हो",
    "हामीले नेपालमा के गर्नुपर्छ भन्ने छलफल",
])
def test_nepali_text_scores_high(text):
    assert score_text(text)[0] >= 0.6


@pytest.mark.parametrize("text", [
    "भारत की अर्थव्यवस्था के बारे में बात कर रहे हैं यह बहुत अच्छा है",
    "नमस्ते दोस्तों, हम आपको बताएंगे कि यह कैसे किया जाता है",
])
def test_hindi_text_scores_low(text):
    assert score_text(text)[0] <= 0.4


def test_channel_prior_fills_in_for_english_titles():
    # An English title carries no Devanagari evidence either way, so it should inherit
    # the channel's score rather than being penalised.
    assert blend_with_channel_prior(0.25, n_markers=0, p_channel=0.83) == pytest.approx(0.83)


def test_strong_hindi_title_overrides_a_nepali_channel():
    # The regression this guards: a plain max()/weighted blend let a high channel prior
    # drag clearly-Hindi videos past the gate, so the per-video check could never reject
    # anything on a good channel.
    p_text, ev = score_text("भारत की ताजा खबर, दिल्ली में क्या हुआ है और कैसे")
    blended = blend_with_channel_prior(p_text, ev["n_markers"], p_channel=0.83)
    assert blended < 0.4, f"Hindi video leaked through at {blended}"


# --- text helpers -------------------------------------------------------------

def test_normalize_text_is_punctuation_and_case_insensitive():
    assert normalize_text("नेपाल, को!  कुरा।") == normalize_text("नेपाल को कुरा")
    assert text_sha1("Hello,  World!") == text_sha1("hello world")


def test_devanagari_ratio_ignores_digits_and_empty():
    assert devanagari_ratio("नेपाल") == 1.0
    assert devanagari_ratio("hello") == 0.0
    assert devanagari_ratio("") == 0.0
    assert devanagari_ratio("1234 !!") == 0.0        # no letters at all
    assert 0.4 < devanagari_ratio("नेपाल nepal") < 0.6


def test_segment_id_roundtrips():
    sid = segment_id("QcCFFCsrHJA", 42)
    assert sid == "yt_QcCFFCsrHJA_000042"
    assert video_id_from_segment_id(sid) == "QcCFFCsrHJA"
    assert video_id_from_segment_id("garbage") is None


# --- youtube api --------------------------------------------------------------

@pytest.mark.parametrize("iso,secs", [
    ("PT1H2M3S", 3723), ("PT45M", 2700), ("PT30S", 30),
    ("P1DT2H", 93600), ("P0D", 0), (None, 0), ("nonsense", 0),
])
def test_iso8601_durations(iso, secs):
    assert parse_iso8601_duration(iso) == secs


def test_uploads_playlist_id_swaps_prefix():
    assert uploads_playlist_id("UCZbKwSM00cPCNCdJ-ClfqFQ") == "UUZbKwSM00cPCNCdJ-ClfqFQ"
    with pytest.raises(ValueError):
        uploads_playlist_id("not-a-channel")


def test_search_is_two_orders_of_magnitude_costlier_than_enumeration():
    # This ratio is why enumeration goes through the uploads playlist, not search.
    assert COSTS["search"] == 100 * COSTS["playlistItems"]


# --- error classification -----------------------------------------------------

def test_permanent_errors_are_not_retried_or_blamed_on_the_host():
    assert isinstance(classify_error("ERROR: Private video"), PermanentError)
    assert isinstance(classify_error("Video unavailable"), PermanentError)


def test_throttling_is_distinguished_from_ordinary_failure():
    assert isinstance(classify_error("HTTP Error 429: Too Many Requests"), BlockedError)
    assert isinstance(classify_error("Sign in to confirm you're not a bot"), BlockedError)
    assert type(classify_error("Connection reset by peer")) is RuntimeError


# --- state machine ------------------------------------------------------------

def test_claim_is_exclusive(conn):
    db.add_videos(conn, [{"video_id": f"v{i:010d}"[:11], "priority_score": i}
                         for i in range(5)])
    a = db.claim(conn, "probe", "worker-a", limit=3)
    b = db.claim(conn, "probe", "worker-b", limit=5)
    assert len(a) == 3 and len(b) == 2
    assert not ({r["video_id"] for r in a} & {r["video_id"] for r in b})


def test_claim_is_priority_ordered(conn):
    db.add_videos(conn, [{"video_id": "low00000000"[:11], "priority_score": 1.0},
                         {"video_id": "high0000000"[:11], "priority_score": 9.0}])
    assert db.claim(conn, "probe", "w", 1)[0]["video_id"] == "high0000000"[:11]


def test_full_stage_walk_reaches_done(conn):
    db.add_videos(conn, [{"video_id": "walk0000000"[:11]}])
    stage = db.first_stage()
    for _ in range(len(db.STAGE_ORDER)):
        assert db.claim(conn, stage, "w", 1), f"nothing claimable at {stage}"
        db.complete(conn, "walk0000000"[:11], stage)
        status = conn.execute("SELECT status FROM videos WHERE video_id=?",
                              ("walk0000000"[:11],)).fetchone()["status"]
        if status == db.TERMINAL:
            break
        stage = status.split(":", 1)[1]
    assert status == db.TERMINAL


def test_failures_requeue_then_dead_letter(conn):
    vid = "fail0000000"[:11]
    db.add_videos(conn, [{"video_id": vid}])
    for _ in range(2):
        db.claim(conn, "probe", "w", 1)
        assert db.fail(conn, vid, "probe", "boom", max_attempts=3) == "pending:probe"
    db.claim(conn, "probe", "w", 1)
    assert db.fail(conn, vid, "probe", "boom", max_attempts=3) == "failed:probe"
    # Dead-lettered, not lost: the sweep brings it back.
    assert db.retry_failed(conn, "probe") == 1
    assert db.claim(conn, "probe", "w", 1)


def test_dead_worker_rows_are_reclaimed(conn):
    vid = "zomb0000000"[:11]
    db.add_videos(conn, [{"video_id": vid}])
    db.claim(conn, "probe", "zombie", 1)
    conn.execute("UPDATE videos SET status_at=0 WHERE video_id=?", (vid,))
    assert db.reclaim_stale(conn, "probe", timeout_sec=60) == 1
    assert db.claim(conn, "probe", "live", 1)


def test_rejected_videos_are_terminal_and_keep_their_reason(conn):
    vid = "rej00000000"[:11]
    db.add_videos(conn, [{"video_id": vid}])
    db.reject(conn, vid, "probe", "not_nepali")
    assert not db.claim(conn, "probe", "w", 1)
    row = conn.execute("SELECT * FROM videos WHERE video_id=?", (vid,)).fetchone()
    assert row["status"] == "rejected" and row["reject_reason"] == "not_nepali"


# --- dedupe -------------------------------------------------------------------

def test_seen_video_blocks_requeue(conn):
    # The check that would have saved the 69%-duplicate batch.
    db.mark_seen_videos(conn, ["QcCFFCsrHJA"], source="v6_index")
    assert db.add_video(conn, "QcCFFCsrHJA") is False
    assert db.add_video(conn, "brandnew000"[:11]) is True


def test_hash_claim_has_exactly_one_winner(conn):
    assert db.claim_hash(conn, "seen_audio", "sha256", "abc", "seg1", kind="pcm") is True
    assert db.claim_hash(conn, "seen_audio", "sha256", "abc", "seg2", kind="pcm") is False


def test_backfill_reads_video_ids_and_segment_ids(tmp_path, conn):
    (tmp_path / "a.jsonl").write_text(
        json.dumps({"video_id": "QcCFFCsrHJA"}) + "\n"
        + json.dumps({"id": "yt_aaaaaaaaaaa_000001"}) + "\n"
        + json.dumps({"id": "yt_aaaaaaaaaaa_000002"}) + "\n"   # same video, one id
        + json.dumps({"id": "junk"}) + "\n")
    out = backfill.backfill_from_files(conn, [tmp_path / "a.jsonl"], "test")
    assert out["new"] == 2
    assert backfill.summary(conn)["total_seen_videos"] == 2


# --- discovery ----------------------------------------------------------------

def test_metadata_rejections_fire_before_any_download():
    cfg = Config()
    assert discover.video_reject_reason(30, None, 0.9, cfg) == "too_short"
    assert discover.video_reject_reason(99999999, None, 0.9, cfg) == "too_long"
    assert discover.video_reject_reason(3600, "live", 0.9, cfg) == "live_stream"
    assert discover.video_reject_reason(3600, None, 0.05, cfg) == "not_nepali_metadata"
    assert discover.video_reject_reason(3600, None, 0.9, cfg) is None


def test_priority_prefers_long_form_and_captions():
    cfg = Config()
    short = discover.priority_score(300, 0.9, False, False, cfg)
    long_ = discover.priority_score(3600, 0.9, False, False, cfg)
    captioned = discover.priority_score(3600, 0.9, True, False, cfg)
    assert short < long_ < captioned
    assert discover.priority_score(0, 0.9, True, True, cfg) == 0.0


def test_seed_tsv_parsing_handles_missing_channel_id(tmp_path):
    p = tmp_path / "seeds.tsv"
    p.write_text(
        "name\tchannel_id\turl\ttype\tpriority\tnotes\n"
        "Good\tUCZbKwSM00cPCNCdJ-ClfqFQ\thttps://youtube.com/channel/UCZbKwSM00cPCNCdJ-ClfqFQ\tpod\thigh\t-\n"
        "FromUrl\t\thttps://www.youtube.com/channel/UCa6Sl0jhPyEgkWVU43pVDgg\tpod\thigh\t-\n"
        "Unusable\t\thttps://example.com/nope\tpod\tlow\t-\n")
    rows = discover.load_seed_tsv(p)
    assert [r["channel_id"] for r in rows] == [
        "UCZbKwSM00cPCNCdJ-ClfqFQ", "UCa6Sl0jhPyEgkWVU43pVDgg"]


def test_repo_seed_files_parse():
    """The channel lists already in the repo must load without hand-editing."""
    repo = Path(__file__).resolve().parents[2]
    seeds = discover.default_seed_files(repo)
    if not seeds:
        pytest.skip("audio_cleaning/sources not present")
    rows = [r for p in seeds for r in discover.load_seed_tsv(p)]
    assert len(rows) >= 8
    assert all(r["channel_id"].startswith("UC") for r in rows)


def test_already_held_video_is_skipped_during_discovery(conn):
    """The seen_video check must fire in the discovery path, not just in isolation.

    Worth its own test because it is the single most expensive thing to get wrong: one
    batch was 69% duplicate and the overlap was only found after download, AST,
    diarization, promotion and audit had all run on it.

    The candidate here is a strong Nepali long-form video -- it passes every other gate,
    so if it is not skipped here, nothing else will stop it.
    """
    cfg = Config()
    db.mark_seen_videos(conn, ["vid00000000"], source="v6_index")

    class FakeAPI:
        def playlist_video_ids(self, pid, max_items=5000):
            yield from ("vid00000000", "vid00000001")

        def videos(self, ids):
            return [{
                "id": v,
                "snippet": {"title": "नेपालको अर्थतन्त्र छलफल, हामीले गर्नुपर्छ",
                            "description": "", "channelId": "UC" + "a" * 22,
                            "channelTitle": "NE", "publishedAt": "2026-03-04T00:00:00Z",
                            "liveBroadcastContent": "none"},
                "contentDetails": {"duration": "PT1H30M"},
                "status": {"license": "youtube"},
                "statistics": {"viewCount": "1"},
            } for v in ids]

    d = discover.Discoverer(conn, cfg, api=FakeAPI())
    d.gate_channel("UC" + "a" * 22, "NE", "नेपाली पोडकास्ट। हामी कुरा गर्छौं।", [])
    d.enumerate_channel("UC" + "a" * 22)

    queued = [r["video_id"] for r in conn.execute("SELECT video_id FROM videos")]
    assert "vid00000000" not in queued
    assert queued == ["vid00000001"]
    assert d.stats.get("skipped_already_in_corpus") == 1


# --- egress rate limiting -----------------------------------------------------

def test_hourly_budget_blocks_bursting(conn):
    """The measured bot wall came after ~11 unpaced downloads from one IP.

    The hourly budget is what stops a worker spending an IP's goodwill in one burst.
    """
    db.upsert_host(conn, "direct")
    assert db.host_budget_left(conn, "direct", per_hour=8) == 8
    db.record_host_use(conn, "direct", 5)
    assert db.host_budget_left(conn, "direct", per_hour=8) == 3
    db.record_host_use(conn, "direct", 3)
    assert db.host_budget_left(conn, "direct", per_hour=8) == 0


def test_hourly_budget_window_rolls_over(conn):
    db.upsert_host(conn, "direct")
    db.record_host_use(conn, "direct", 8)
    assert db.host_budget_left(conn, "direct", per_hour=8) == 0
    # Age the window past an hour.
    conn.execute("UPDATE hosts SET window_start=window_start-3700 WHERE host_id='direct'")
    assert db.host_budget_left(conn, "direct", per_hour=8) == 8


def test_blocked_host_is_skipped_until_cooldown_expires(conn):
    db.upsert_host(conn, "direct")
    db.record_host_result(conn, "direct", ok=False, cooldown_sec=1800)
    assert db.pick_host(conn) is None, "a cooling host must not be handed out"
    conn.execute("UPDATE hosts SET cooldown_until=0 WHERE host_id='direct'")
    assert db.pick_host(conn)["host_id"] == "direct"


def test_bot_wall_text_is_classified_as_blocking():
    """YouTube uses a curly apostrophe; a straight-quote-only match would miss it."""
    for msg in ("Sign in to confirm you’re not a bot",
                "Sign in to confirm you're not a bot",
                "unable to download video data: HTTP Error 403: Forbidden"):
        assert isinstance(classify_error(msg), BlockedError), msg


# --- probe pacing (PR #1 review: probe could get the IP banned) ---------------

def _probe_cfg(**over):
    cfg = Config()
    base = {"sleep_interval_sec": 0, "cooldown_sec": 1800,
            "max_requests_per_host_per_hour": 40, "concurrency_per_host": 2}
    cfg.data["download"].update({**base, **over})
    return cfg


def test_probe_respects_host_cooldown(conn):
    """Probe must not hammer an IP the download stage already got bot-walled.

    Review catch: probe had no host awareness at all, so it would keep issuing metadata
    requests from an IP that was already cooling down.
    """
    from harvest import probe as probe_mod

    db.add_videos(conn, [{"video_id": "cooldn00000"[:11]}])
    db.upsert_host(conn, "direct")
    db.record_host_result(conn, "direct", ok=False, cooldown_sec=1800)

    out = probe_mod.run(conn, _probe_cfg(), "w", limit=10)
    assert out["claimed"] == 0
    assert out.get("all_hosts_cooling") is True
    # The video must still be waiting, not consumed.
    assert conn.execute("SELECT status FROM videos WHERE video_id=?",
                        ("cooldn00000"[:11],)).fetchone()["status"] == "pending:probe"


def test_probe_and_download_share_one_request_budget(conn):
    """YouTube limits the IP, not the stage, so separate budgets would be meaningless."""
    from harvest import probe as probe_mod

    db.add_videos(conn, [{"video_id": f"b{i:010d}"[:11]} for i in range(10)])
    db.upsert_host(conn, "direct")
    # Download already spent the hour's allowance.
    db.record_host_use(conn, "direct", 40)

    out = probe_mod.run(conn, _probe_cfg(), "w", limit=10)
    assert out["claimed"] == 0
    assert out.get("hourly_budget_exhausted") is True


def test_probe_never_outpaces_download_concurrency(conn, monkeypatch):
    """A --threads value above concurrency_per_host is clamped, not honoured."""
    from harvest import probe as probe_mod

    db.add_videos(conn, [{"video_id": f"t{i:010d}"[:11]} for i in range(4)])
    monkeypatch.setattr(probe_mod, "probe_one",
                        lambda y, row, cfg, stop=None: {
                            "video_id": row["video_id"], "action": "reject",
                            "reason": "stub"})
    out = probe_mod.run(conn, _probe_cfg(concurrency_per_host=2), "w",
                        limit=4, threads=16)
    assert out["threads"] == 2, f"asked for 16 threads, got {out['threads']}"


def test_probe_block_cools_host_and_requeues_without_penalty(conn, monkeypatch):
    """A bot wall is the IP's fault, not the video's.

    Before the fix, probe routed a block through db.fail(): it charged the video an
    attempt (eventually dead-lettering an innocent video) and never cooled the IP down.
    """
    from harvest import probe as probe_mod

    vids = [f"k{i:010d}"[:11] for i in range(6)]
    db.add_videos(conn, [{"video_id": v} for v in vids])
    db.upsert_host(conn, "direct")

    def fake_probe(y, row, cfg, stop=None):
        if stop is not None and stop.is_set():
            return {"video_id": row["video_id"], "action": "aborted"}
        return {"video_id": row["video_id"], "action": "blocked",
                "detail": "Sign in to confirm you’re not a bot"}

    monkeypatch.setattr(probe_mod, "probe_one", fake_probe)
    out = probe_mod.run(conn, _probe_cfg(), "w", limit=6)

    assert out.get("blocked", 0) >= 1
    # Host cooled down, so the next call declines to probe at all.
    assert db.pick_host(conn) is None
    # Every video back in the queue with no attempt charged against it.
    for v in vids:
        row = conn.execute("SELECT status, attempts FROM videos WHERE video_id=?",
                           (v,)).fetchone()
        assert row["status"] == "pending:probe", (v, row["status"])
        assert row["attempts"] <= 1, (v, row["attempts"])
