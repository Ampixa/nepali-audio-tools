"""Checks for the rules the swarm must never silently break. No network, no YouTube.

    python -m pytest harvester/swarm/test_swarm.py      or      python harvester/swarm/test_swarm.py
"""
import pathlib
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import coordinator as co  # noqa: E402
import label_channels as lc  # noqa: E402
import make_queue as mq  # noqa: E402
import yt_harvest as yh  # noqa: E402


def _db() -> sqlite3.Connection:
    c = co.connect(pathlib.Path(tempfile.mkdtemp()) / "t.db")
    for i, (vid, prio) in enumerate([("CHRISTIAN01", 50), ("HINDU000001", 10), ("BUDDHIST001", 20)]):
        c.execute("INSERT INTO videos(id, duration, priority, seq) VALUES (?,?,?,?)", (vid, 600, prio, i))
    return c


# ------------------------------------------------------------------------------------------------ coordinator
def test_lease_follows_priority_and_skips_held():
    c = _db()
    c.execute("UPDATE videos SET status='hold' WHERE id='BUDDHIST001'")
    assert co.lease(c, "w1")[1]["id"] == "HINDU000001"
    assert co.lease(c, "w1")[1]["id"] == "CHRISTIAN01"  # held video is never handed out
    assert co.lease(c, "w2")[0] == 204


def test_challenged_goes_back_without_penalty_and_failed_parks_after_three():
    c = _db()
    vid = co.lease(c, "w1")[1]["id"]
    co.report(c, "w1", {"id": vid, "status": "challenged"})
    assert c.execute("SELECT status, attempts FROM videos WHERE id=?", (vid,)).fetchone() == ("queued", 0)
    for _ in range(co.MAX_ATTEMPTS):
        assert co.lease(c, "w1")[1]["id"] == vid
        co.report(c, "w1", {"id": vid, "status": "failed", "error": "x"})
    assert c.execute("SELECT status FROM videos WHERE id=?", (vid,)).fetchone()[0] == "failed"


def test_expired_lease_returns_to_queue_and_final_states_stick():
    c = _db()
    vid = co.lease(c, "w1")[1]["id"]
    c.execute("UPDATE videos SET lease_until=? WHERE id=?", (time.time() - 1, vid))
    assert co.lease(c, "w2")[1]["id"] == vid  # the machine that held it lost power; someone else gets it
    co.report(c, "w2", {"id": vid, "status": "ok", "seconds": 600})
    co.report(c, "w1", {"id": vid, "status": "failed"})  # a late report must not undo a final result
    assert c.execute("SELECT status, seconds FROM videos WHERE id=?", (vid,)).fetchone() == ("ok", 600.0)


def test_report_rejects_bad_input():
    c = _db()
    assert co.report(c, "w1", {"id": "short", "status": "ok"})[0] == 400
    assert co.report(c, "w1", {"id": "HINDU000001", "status": "maybe"})[0] == 400
    assert co.report(c, "w1", {"id": "HINDU000001", "status": "ok", "seconds": -5})[0] == 400


def test_status_shows_who_holds_what():
    c = _db()
    c.execute("INSERT INTO workers(name, token_sha256, created) VALUES ('w1', 'x', 0)")
    co.lease(c, "w1")
    assert co.status(c)["leases"]["w1"][0]["id"] == "HINDU000001"


# ------------------------------------------------------------------------------------------------ worker
def test_error_classification():
    bot = "Sign in to confirm you're not a bot. This helps protect our community"
    assert yh.CHALLENGE.search(bot) and not yh.UNAVAILABLE.search(bot)
    assert yh.CHALLENGE.search("HTTP Error 429: Too Many Requests")
    for per_video in ("ERROR: [youtube] x: Please sign in. Use --cookies",
                      "Sign in to confirm your age. This video may be inappropriate",
                      "ERROR: Video unavailable", "Private video"):
        assert yh.UNAVAILABLE.search(per_video) and not yh.CHALLENGE.search(per_video), per_video


def test_ne_orig_rule():
    assert yh.has_ne_orig(["abcdefghijk.ne-orig.vtt", "abcdefghijk.ne.vtt"])
    assert not yh.has_ne_orig(["abcdefghijk.ne.vtt"])  # translated / manual only: not saved
    assert not yh.has_ne_orig([])
    assert yh.devanagari_ratio("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nनमस्ते हजुर") > 0.9
    assert yh.devanagari_ratio("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nhello there") < 0.1


def test_pacer_backs_off_and_recovers():
    p = yh.Pacer(150, 900)
    for _ in range(4):
        p.challenged()
    assert p.delay == 900
    n = 0
    while p.delay > 150:
        p.ok()
        n += 1
    assert p.delay == 150 and n <= 25  # back to base within ~20 clean videos, not days


# ------------------------------------------------------------------------------------------------ choosing videos
def test_make_queue_drops_hindi_and_excluded_and_orders_by_priority():
    labels = {"UCchristian": {"category": "religious_christian", "title_lang": "NE"},
              "UChindu": {"category": "religious_hindu", "title_lang": "NE"},
              "UChindi": {"category": "religious_hindu", "title_lang": "HI"}}
    cands = [{"id": "AAAAAAAAAAA", "channel_id": "UCchristian", "channel": "c", "duration": 600},
             {"id": "BBBBBBBBBBB", "channel_id": "UChindu", "channel": "h", "duration": 600},
             {"id": "CCCCCCCCCCC", "channel_id": "UChindi", "channel": "x", "duration": 600},
             {"id": "DDDDDDDDDDD", "channel_id": "UChindu", "channel": "h", "duration": 600}]
    queue, why = mq.build(cands, labels, exclude={"DDDDDDDDDDD"}, drop_lang={"HI"}, min_dur=60, max_dur=14400)
    assert [r["id"] for r in queue] == ["BBBBBBBBBBB", "AAAAAAAAAAA"]
    assert why["channel titles HI"] == 1 and why["excluded (HF / already handled)"] == 1


def test_labeller():
    cat, _, lang, _, _ = lc.label("Radhika Daasi Official",
                                  ["मान्छेको बोली होइन, व्यवहार हेर्न सिक्नुहोस् श्रीमद् भागवत कथा",
                                   "एकदिन यही पीडाले तपाईको परिचय बदल्नेछ भागवत कथा"])
    assert (cat, lang) == ("religious_hindu", "NE")
    assert lc.label("Gurung Boy", ["Gurung village vlog"])[0] != "religious_hindu"  # "guru" must not match Gurung
    assert lc.label("Bhakti Path", ["भगवान की कथा क्या है और कैसे करें"])[2] == "HI"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} checks passed")
