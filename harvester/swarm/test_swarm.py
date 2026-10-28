"""Checks for the rules the swarm must never silently break. No network, no YouTube.

    python -m pytest harvester/swarm/test_swarm.py      or      python harvester/swarm/test_swarm.py
"""
import pathlib
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import backfill_dates as bd  # noqa: E402
import coordinator as co  # noqa: E402
import label_channels as lc  # noqa: E402
import make_queue as mq  # noqa: E402
import reprioritize as rp  # noqa: E402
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


def test_short_videos_are_never_leased_but_unknown_length_is():
    c = _db()
    c.execute("UPDATE videos SET duration=? WHERE id='HINDU000001'", (co.MIN_SECONDS - 1,))
    c.execute("UPDATE videos SET duration=0 WHERE id='BUDDHIST001'")
    assert [co.lease(c, "w1")[1]["id"] for _ in range(2)] == ["BUDDHIST001", "CHRISTIAN01"]
    assert co.lease(c, "w2")[0] == 204


def test_low_yield_channel_goes_behind_every_untried_channel():
    path = pathlib.Path(tempfile.mkdtemp()) / "t.db"
    c = co.connect(path)
    rows = [(f"POOR{i:07d}", "UCpoor", "religious_hindu", "ok" if i < 3 else "wrong_lang") for i in range(60)]
    rows += [("POORQUEUED1", "UCpoor", "religious_hindu", "queued"), ("NEWCHRIST01", "UCnew", "religious_christian", "queued")]
    c.executemany("INSERT INTO videos(id, duration, channel_id, category, status, priority, seq) VALUES (?,900,?,?,?,0,0)", rows)
    c.commit()
    argv, sys.argv = sys.argv, ["reprioritize.py", str(path)]
    try:
        rp.main()
    finally:
        sys.argv = argv
    prio = dict(c.execute("SELECT id, priority FROM videos WHERE status='queued'"))
    assert prio == {"POORQUEUED1": 810, "NEWCHRIST01": 501}, prio


def test_channel_that_stopped_captioning_is_ranked_on_its_recent_tries():
    path = pathlib.Path(tempfile.mkdtemp()) / "t.db"
    c = co.connect(path)
    # 30 kept early in queue order, then 25 misses: lifetime 55% looks proven, the last 20 say otherwise
    rows = [(f"FADE{i:07d}", "religious_hindu", "ok" if i < 30 else "wrong_lang", i) for i in range(55)]
    rows += [("FADEQUEUED1", "religious_hindu", "queued", 99)]
    c.executemany("INSERT INTO videos(id, duration, channel_id, category, status, priority, seq) "
                  "VALUES (?,900,'UCfade',?,?,0,?)", rows)
    c.commit()
    argv, sys.argv = sys.argv, ["reprioritize.py", str(path)]
    try:
        rp.main()
    finally:
        sys.argv = argv
    assert c.execute("SELECT priority FROM videos WHERE id='FADEQUEUED1'").fetchone()[0] == 810


def test_pre_2025_uploads_are_never_leased_but_undated_ones_are():
    c = _db()
    c.execute("UPDATE videos SET upload_date='20240630' WHERE id='HINDU000001'")
    c.execute("UPDATE videos SET upload_date=? WHERE id='BUDDHIST001'", (co.MIN_UPLOAD,))
    assert [co.lease(c, "w1")[1]["id"] for _ in range(2)] == ["BUDDHIST001", "CHRISTIAN01"]  # CHRISTIAN01 undated
    assert co.lease(c, "w2")[0] == 204


def test_backfill_parses_dated_lines_only():
    out = "WARNING: [youtube:tab] Incomplete yt initial data\nAAAAAAAAAAA 20250312\nBBBBBBBBBBB NA\nshort 20250101\n"
    assert bd.parse(out) == {"AAAAAAAAAAA": "20250312"}


def test_misses_on_pre_2025_uploads_do_not_count_against_a_channel():
    path = pathlib.Path(tempfile.mkdtemp()) / "t.db"
    c = co.connect(path)
    # listing order is newest first, so older uploads have higher seq: 30 kept 2025 uploads, then 25 misses on 2024
    rows = [(f"DATE{i:07d}", "ok" if i < 30 else "wrong_lang", i, "20250601" if i < 30 else "20240601")
            for i in range(55)]
    rows += [("DATEQUEUED1", "queued", 99, None)]
    c.executemany("INSERT INTO videos(id, duration, channel_id, category, status, priority, seq, upload_date) "
                  "VALUES (?,900,'UCdate','religious_hindu',?,0,?,?)", rows)
    c.commit()
    argv, sys.argv = sys.argv, ["reprioritize.py", str(path)]
    try:
        rp.main()
    finally:
        sys.argv = argv
    assert c.execute("SELECT priority FROM videos WHERE id='DATEQUEUED1'").fetchone()[0] == 100


def test_poor_and_dead_channels_are_not_leased():
    c = _db()
    c.execute("UPDATE videos SET priority=? WHERE id='HINDU000001'", (co.MAX_LEASE_PRIORITY,))
    c.execute("UPDATE videos SET priority=910 WHERE id='BUDDHIST001'")
    assert co.lease(c, "w1")[1]["id"] == "CHRISTIAN01"
    assert co.lease(c, "w2")[0] == 204


def test_other_languages_only_go_to_workers_that_ask_and_stop_at_the_target():
    c = _db()
    c.execute("INSERT INTO videos(id, duration, lang, priority, seq) VALUES ('KHMERVIDEO1', 900, 'km', 5, 9)")
    c.execute("INSERT INTO videos(id, duration, lang, priority, seq) VALUES ('KHMERVIDEO2', 900, 'km', 5, 10)")
    assert co.lease(c, "old")[1] == {"id": "HINDU000001", "duration": 600, "lang": "ne"}  # no header: Nepali only
    got = co.lease(c, "ml", {"km"})[1]
    assert got["id"] == "KHMERVIDEO1" and got["lang"] == "km"  # ahead of every Nepali category
    c.execute("UPDATE videos SET status='ok', host='ml', seconds=? WHERE id='KHMERVIDEO1'", (co.LANG_TARGET_S,))
    assert co.lease(c, "ml", {"km"})[0] == 204  # km reached its target, and this identity never gets Nepali
    assert co.lease(c, "both", {"km", "ne"})[1]["lang"] == "ne"


def test_script_check_per_language():
    km = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nសួស្ដី អ្នកទាំងអស់គ្នា\n"
    en = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nhello everyone and welcome to the show\n"
    assert yh.script_ratio(km, "km") > 0.9 and yh.script_ratio(en, "km") == 0.0
    assert co.caption_script_share(km, "km") > 0.9 and co.caption_script_share(en, "km") == 0.0
    assert yh.script_ratio(en, "ro") == 1.0 and yh.script_ratio("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nda\n", "ro") == 0.0
    assert yh.has_ne_orig(["abcdefghijk.km-orig.vtt"], "km") and not yh.has_ne_orig(["abcdefghijk.km-orig.vtt"])


def test_make_queue_lang_round():
    cands = [{"id": "AAAAAAAAAAA", "channel_id": "UCkm", "channel": "k", "duration": 900}]
    queue, _ = mq.build(cands, {}, set(), {"HI"}, 600, 14400, lang="km")
    assert queue[0]["lang"] == "km" and queue[0]["category"] == "lang:km" and queue[0]["priority"] == mq.LANG_PRIORITY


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


# ------------------------------------------------------------------------------------------------ deliveries
def _opus(seconds: float, preskip: int = 312) -> bytes:
    """Smallest bytes opus_seconds() reads: an OpusHead page and a final page carrying the granule position."""
    first = b"OggS" + b"\0" * 22 + b"OpusHead" + bytes([1, 1]) + preskip.to_bytes(2, "little") + b"\0" * 8
    last = b"OggS\0\4" + int(seconds * 48000 + preskip).to_bytes(8, "little") + b"\0" * 20
    return first + b"\0" * 100 + last


VTT_NE = "WEBVTT\nKind: captions\nLanguage: ne\n\n00:00:00.000 --> 00:00:02.000\nनमस्कार सबैलाई\n"


def _shard(ids, extra=(), seconds=600.0, vtt=VTT_NE, meta_id=None, opus=None, lang="ne") -> bytes:
    import io
    import json
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        files = []
        for i in ids:
            files += [(f"{i}.opus", opus if opus is not None else _opus(seconds)), (f"{i}.{lang}-orig.vtt", vtt.encode()),
                      (f"{i}.json", json.dumps({"id": meta_id or i}).encode())]
        files += [(name, b"x") for name in extra]
        for name, data in files:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def _put(c, root, name, body, host="vol1", min_free=0, sha=None):
    import hashlib
    import io
    return co.accept_upload(c, root, min_free, host, name, len(body), sha or hashlib.sha256(body).hexdigest(),
                            io.BytesIO(body))


def _delivery_db():
    c = co.connect(pathlib.Path(tempfile.mkdtemp()) / "t.db")
    for vid, st, host in [("VOLONEOK001", "ok", "vol1"), ("VOLONEOK002", "ok", "vol1"),
                          ("OTHERSOK001", "ok", "vol2"), ("QUEUED00001", "queued", None)]:
        c.execute("INSERT INTO videos(id, status, host, seconds) VALUES (?,?,?,?)", (vid, st, host, 600))
    return c, pathlib.Path(tempfile.mkdtemp())


def test_delivery_accepts_own_ok_videos_and_completes_on_index():
    import json
    c, root = _delivery_db()
    assert _put(c, root, "vol1-d2610130000-00000.tar", _shard(["VOLONEOK001"]))[0] == 200
    assert _put(c, root, "vol1-d2610130000-00001.tar", _shard(["VOLONEOK002"]))[0] == 200
    index = "".join(json.dumps({"id": v, "shard": f"vol1-d2610130000-0000{n}.tar", "duration": 600}) + "\n"
                    for n, v in enumerate(["VOLONEOK001", "VOLONEOK002"])).encode()
    code, obj = _put(c, root, "vol1-d2610130000.jsonl", index)
    assert code == 200 and obj["videos"] == 2
    assert (co.batch_dir(root, "vol1", "d2610130000") / "COMPLETE.json").exists()
    assert {r[0] for r in c.execute("SELECT id FROM submitted")} == {"VOLONEOK001", "VOLONEOK002"}
    # a completed batch is closed, and its videos can never be delivered again
    assert _put(c, root, "vol1-d2610130000-00002.tar", _shard(["VOLONEOK001"]))[0] == 409
    assert _put(c, root, "vol1-d2610130001-00000.tar", _shard(["VOLONEOK001"]))[0] == 409


def test_delivery_of_another_language_needs_its_own_caption_in_its_own_script():
    c, root = _delivery_db()
    c.execute("INSERT INTO videos(id, status, host, seconds, lang) VALUES ('KHMEROK0001', 'ok', 'vol1', 600, 'km')")
    km = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nសួស្ដី អ្នកទាំងអស់គ្នា\n"
    assert _put(c, root, "vol1-d2610260000-00000.tar", _shard(["KHMEROK0001"], vtt=km))[0] == 422  # ne-orig name
    assert _put(c, root, "vol1-d2610260000-00001.tar", _shard(["KHMEROK0001"], lang="km"))[0] == 422  # Devanagari
    assert _put(c, root, "vol1-d2610260000-00002.tar", _shard(["KHMEROK0001"], vtt=km, lang="km"))[0] == 200


def test_delivery_rejects_forged_or_broken_uploads_and_leaves_nothing():
    c, root = _delivery_db()
    assert _put(c, root, "vol1-d2610130000-00000.tar", _shard(["OTHERSOK001"]))[0] == 422  # someone else's video
    assert _put(c, root, "vol1-d2610130000-00000.tar", _shard(["QUEUED00001"]))[0] == 422  # never reported ok
    assert _put(c, root, "vol1-d2610130000-00000.tar", _shard(["VOLONEOK001"], ["../evil"]))[0] == 422
    assert _put(c, root, "vol1-d2610130000-00000.tar", _shard(["VOLONEOK001"]), sha="0" * 64)[0] == 400
    assert _put(c, root, "vol2-d2610130000-00000.tar", _shard(["VOLONEOK001"]))[0] == 400  # not its own name
    assert _put(c, root, "vol1-d2610130000-00000.tar", _shard(["VOLONEOK001"]), min_free=10 ** 18)[0] == 507
    assert not list(root.rglob("*.tar")) and not list(root.rglob("*.part"))
    # index before shards, or an index that disagrees with the shards, never completes a batch
    assert _put(c, root, "vol1-d2610130002.jsonl", b'{"id": "VOLONEOK001", "shard": "x.tar"}\n')[0] == 409
    assert _put(c, root, "vol1-d2610130002-00000.tar", _shard(["VOLONEOK001", "VOLONEOK002"]))[0] == 200
    short = b'{"id": "VOLONEOK001", "shard": "vol1-d2610130002-00000.tar"}\n'
    assert _put(c, root, "vol1-d2610130002.jsonl", short)[0] == 422
    assert c.execute("SELECT COUNT(*) FROM submitted").fetchone()[0] == 0


def test_delivery_checks_content_not_just_structure():
    c, root = _delivery_db()
    name = "vol1-d2610130000-00000.tar"
    assert _put(c, root, name, _shard(["VOLONEOK001"], seconds=60))[0] == 422          # not the whole video
    assert _put(c, root, name, _shard(["VOLONEOK001"], opus=b"RIFF" + b"\0" * 200))[0] == 422  # not Ogg Opus
    latin = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nhello everyone this is english\n"
    assert _put(c, root, name, _shard(["VOLONEOK001"], vtt=latin))[0] == 422           # caption not Nepali
    assert _put(c, root, name, _shard(["VOLONEOK001"], vtt="garbage"))[0] == 422       # not WebVTT
    assert _put(c, root, name, _shard(["VOLONEOK001"], meta_id="VOLONEOK002"))[0] == 422  # metadata of another
    assert _put(c, root, name, _shard(["VOLONEOK001"], seconds=601.5))[0] == 200       # small drift is fine


def test_shard_bigger_than_reported_audio_is_refused_before_reading():
    import io
    c, root = _delivery_db()  # vol1 has 2 x 600 s undelivered -> ~5.3 MB + slack allowed
    big = co.QUOTA_SLACK + 20_000_000
    code, _ = co.accept_upload(c, root, 0, "vol1", "vol1-d2610130000-00000.tar", big, "0" * 64, io.BytesIO(b""))
    assert code == 413 and not list(root.rglob("*.part"))


def test_open_registration_one_worker_per_connection():
    c = co.connect(pathlib.Path(tempfile.mkdtemp()) / "t.db")
    code, a = co.register(c, "203.0.113.5", {"contact": "ram@example.com"})
    assert code == 200 and a["name"].startswith("v-") and len(a["token"]) > 30
    # a second device / second install on the same connection while the worker is active: refused, so the first
    # one's undelivered harvest is never stranded
    assert co.register(c, "203.0.113.5", {})[0] == 409
    c.execute("UPDATE workers SET last_seen=?", (time.time() - co.TAKEOVER_IDLE_S - 60,))
    code, again = co.register(c, "203.0.113.5", {})  # quiet for an hour (reinstalled): same worker, fresh token
    assert code == 200 and again["name"] == a["name"] and again["token"] != a["token"]
    assert c.execute("SELECT COUNT(*) FROM workers").fetchone()[0] == 1
    assert c.execute("SELECT 1 FROM workers WHERE token_sha256=?", (co.sha(a["token"]),)).fetchone() is None
    assert co.register(c, "198.51.100.7", {"name": a["name"]})[0] == 409    # name taken
    assert co.register(c, "198.51.100.7", {"name": "Bad Name!"})[0] == 400
    c.execute("INSERT INTO workers(name, token_sha256, created, last_seen, last_ip) VALUES ('ours','x',0,?,?)",
              (time.time(), "192.0.2.9"))
    assert co.register(c, "192.0.2.9", {})[0] == 409                        # our own machine's connection
    c.execute("UPDATE workers SET self_registered=1, created=?", (time.time(),))
    for i in range(co.REGISTRATIONS_PER_HOUR):
        c.execute("INSERT INTO workers(name, token_sha256, created, self_registered) VALUES (?,?,?,1)",
                  (f"bulk{i}", f"t{i}", time.time()))
    assert co.register(c, "198.51.100.99", {})[0] == 429


# ------------------------------------------------------------------------------------------------ review of PR #3
class _InProcessCoordinator:
    """submit.py's Coordinator, answered by the real coordinator functions (no HTTP)."""

    def __init__(self, c, root, host):
        self.c, self.root, self.host = c, root, host

    def get(self, path):
        if path.startswith("/batch/"):
            return 200, co.batch_status(self.c, self.host, path[len("/batch/"):])
        return co.file_receipt(self.c, self.root, self.host, path[len("/submit/"):])

    def put_file(self, path, sha):
        with path.open("rb") as fh:
            return co.accept_upload(self.c, self.root, 0, self.host, path.name, path.stat().st_size, sha, fh)


def _local_batch(tag, ids_per_shard):
    import json
    b = pathlib.Path(tempfile.mkdtemp()) / tag
    b.mkdir()
    rows = []
    for n, ids in enumerate(ids_per_shard):
        (b / f"vol1-{tag}-{n:05d}.tar").write_bytes(_shard(ids))
        rows += [{"id": i, "shard": f"vol1-{tag}-{n:05d}.tar", "duration": 600} for i in ids]
    (b / f"vol1-{tag}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return b


def test_review_p1_only_the_lease_holder_may_report():
    c = co.connect(pathlib.Path(tempfile.mkdtemp()) / "t.db")
    c.execute("INSERT INTO videos(id, duration) VALUES ('ONLYVIDEO01', 600)")
    assert co.lease(c, "owner")[1]["id"] == "ONLYVIDEO01"
    assert co.report(c, "stranger", {"id": "ONLYVIDEO01", "status": "gone"})[0] == 403
    assert c.execute("SELECT status, host FROM videos").fetchone() == ("leased", "owner")
    # owner's lease expires and someone else gets it: the owner's late "ok" still counts (it did the work),
    # but an earlier holder can never requeue the video under its new holder
    c.execute("UPDATE videos SET lease_until=0")
    assert co.lease(c, "other")[1]["id"] == "ONLYVIDEO01"
    assert co.report(c, "owner", {"id": "ONLYVIDEO01", "status": "challenged"})[1]["note"].startswith("no longer")
    assert c.execute("SELECT status, host FROM videos").fetchone() == ("leased", "other")
    assert co.report(c, "owner", {"id": "ONLYVIDEO01", "status": "ok", "seconds": 600})[0] == 200
    assert c.execute("SELECT status, host FROM videos").fetchone() == ("ok", "owner")
    # leases handed out before lease_history existed are backfilled at start-up
    c.execute("INSERT INTO videos(id, duration, status, host) VALUES ('OLDLEASE001', 600, 'leased', 'w9')")
    assert co.backfill_lease_history(c) == 1
    assert co.report(c, "w9", {"id": "OLDLEASE001", "status": "ok", "seconds": 600})[0] == 200


def test_review_p1_index_on_disk_is_not_completion_and_interrupted_completion_recovers():
    import sqlite3 as sq
    import submit as sb
    c, root = _delivery_db()
    batch = _local_batch("d2610130000", [["VOLONEOK001"], ["VOLONEOK002"]])
    remote = _InProcessCoordinator(c, root, "vol1")
    for f in sorted(batch.glob("*.tar")):
        assert remote.put_file(f, sb.sha256(f))[0] == 200
    real = co.complete_batch

    def crash(*a, **k):  # the database fails right where the index has been saved
        raise sq.OperationalError("database is locked")
    co.complete_batch = crash
    try:
        index = batch / "vol1-d2610130000.jsonl"
        try:
            remote.put_file(index, sb.sha256(index))
        except sq.OperationalError:
            pass
    finally:
        co.complete_batch = real
    assert co.batch_status(c, "vol1", "d2610130000")["status"] == "open"
    assert (co.batch_dir(root, "vol1", "d2610130000") / "vol1-d2610130000.jsonl").exists()
    assert c.execute("SELECT COUNT(*) FROM submitted").fetchone()[0] == 0
    # the client must not take the index on disk for delivery; re-sending it completes the batch
    done = sb.deliver(remote, batch, "vol1")
    assert done and done["status"] == "complete"
    assert (co.batch_dir(root, "vol1", "d2610130000") / "COMPLETE.json").exists()
    # crash between the database commit and COMPLETE.json: start-up repair writes the marker
    (co.batch_dir(root, "vol1", "d2610130000") / "COMPLETE.json").unlink()
    assert co.repair_batches(c, root) and (co.batch_dir(root, "vol1", "d2610130000") / "COMPLETE.json").exists()


def test_review_p1_concurrent_uploads_cannot_jointly_cross_the_floor_or_quota():
    root = pathlib.Path(tempfile.mkdtemp())
    real = co.shutil.disk_usage

    class Usage:
        free = 10_000
    co.shutil.disk_usage = lambda p: Usage
    try:
        assert co.reserve(root, "a", 4_000, 4_000, None) is None          # 10k free - 4k >= 4k floor
        assert co.reserve(root, "b", 4_000, 4_000, None)[0] == 507        # would leave 2k with the first in flight
        co.release("a", 4_000)
        assert co.reserve(root, "b", 4_000, 4_000, None) is None
        co.release("b", 4_000)
        assert co.reserve(root, "a", 3_000, 0, quota=5_000) is None       # per-worker quota counts in-flight bytes
        assert co.reserve(root, "a", 3_000, 0, quota=5_000)[0] == 413
        co.release("a", 3_000)
    finally:
        co.shutil.disk_usage = real
    assert co._in_flight == {}


def test_review_p2_missed_confirmation_after_pull_does_not_jam_the_worker():
    import submit as sb
    c, root = _delivery_db()
    batch = _local_batch("d2610130000", [["VOLONEOK001"]])
    remote = _InProcessCoordinator(c, root, "vol1")
    assert sb.deliver(remote, batch, "vol1")["status"] == "complete"  # ... but the worker never sees this reply
    c.execute("UPDATE batches SET status='pulled'")                    # operator pulls; coordinator copy removed
    import shutil as sh
    sh.rmtree(co.batch_dir(root, "vol1", "d2610130000"))
    again = sb.deliver(remote, batch, "vol1")                          # the worker's retry
    assert again and again["status"] == "pulled"


def _old_deliver(remote, batch, name):
    """submit.deliver() exactly as volunteers who joined before f7a5f6f have it (no /batch): the server must keep
    them safe, because their copy only changes when they run join.sh again."""
    import shutil
    import submit as sb
    tag = batch.name
    shards = sorted(batch.glob(f"{name}-{tag}-*.tar"))
    index = batch / f"{name}-{tag}.jsonl"
    if not shards or not index.is_file():
        shutil.rmtree(batch)
        return None
    for f in shards + [index]:
        sha = sb.sha256(f)
        code, have = remote.get(f"/submit/{f.name}")
        if code == 200 and have.get("sha256") == sha:
            if f == index:
                return {"note": "delivered earlier"}
            continue
        code, obj = remote.put_file(f, sha)
        if code != 200:
            return None
        if f == index:
            return obj
    return None


def test_review_rollout_old_clients_stay_safe_against_the_new_server():
    import shutil as sh
    import sqlite3 as sq
    import submit as sb
    # interrupted completion: the old client must not see "delivered earlier" while the batch is still open
    c, root = _delivery_db()
    batch = _local_batch("d2610130000", [["VOLONEOK001"]])
    remote = _InProcessCoordinator(c, root, "vol1")
    shard = next(batch.glob("*.tar"))
    assert remote.put_file(shard, sb.sha256(shard))[0] == 200
    real = co.complete_batch
    co.complete_batch = lambda *a, **k: (_ for _ in ()).throw(sq.OperationalError("locked"))
    try:
        index = batch / "vol1-d2610130000.jsonl"
        try:
            remote.put_file(index, sb.sha256(index))
        except sq.OperationalError:
            pass
    finally:
        co.complete_batch = real
    got = _old_deliver(remote, batch, "vol1")
    assert got and got.get("status") == "complete"  # it re-sent the index, which completed the batch
    # missed confirmation, then pulled: the old client finds its files in the batch record and moves on
    c.execute("UPDATE batches SET status='pulled'")
    sh.rmtree(co.batch_dir(root, "vol1", "d2610130000"))
    assert _old_deliver(remote, batch, "vol1") == {"note": "delivered earlier"}


def _serve(db, submit_dir, min_free):
    import http.server
    import threading
    co.Handler.db, co.Handler.submit_dir, co.Handler.min_free = db, submit_dir, min_free
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), co.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_review_two_concurrent_http_uploads_cannot_jointly_cross_the_floor():
    import hashlib
    import http.client
    import threading
    db = pathlib.Path(tempfile.mkdtemp()) / "t.db"
    c = co.connect(db)
    for vid, host in [("VOLAAAAAA01", "vola"), ("VOLBBBBBB01", "volb")]:
        c.execute("INSERT INTO videos(id, status, host, seconds) VALUES (?, 'ok', ?, 600)", (vid, host))
    tokens = {}
    for w in ("vola", "volb"):
        tokens[w] = w + "-token-" + "x" * 30
        c.execute("INSERT INTO workers(name, token_sha256, created) VALUES (?,?,0)", (w, co.sha(tokens[w])))
    bodies = {"vola": _shard(["VOLAAAAAA01"]), "volb": _shard(["VOLBBBBBB01"])}
    size = max(len(b) for b in bodies.values())
    real = co.shutil.disk_usage

    class Usage:
        free = 3 * size  # floor = 1.5 x size: one upload fits, two in flight do not
    co.shutil.disk_usage = lambda p: Usage
    srv = _serve(db, pathlib.Path(tempfile.mkdtemp()), int(1.5 * size))
    halfway, results = threading.Event(), {}

    def upload(w, pause):
        body = bodies[w]
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
        conn.putrequest("PUT", f"/submit/{w}-d2610130000-00000.tar")
        for k, v in {"Authorization": f"Bearer {tokens[w]}", "X-Sha256": hashlib.sha256(body).hexdigest(),
                     "Content-Length": str(len(body))}.items():
            conn.putheader(k, v)
        conn.endheaders()
        try:
            conn.send(body[:len(body) // 2])
            if pause:
                halfway.set()
                pause.wait(10)  # keep this upload in flight while the other one asks to be admitted
            conn.send(body[len(body) // 2:])
            results[w] = conn.getresponse().status
        except OSError:
            results[w] = "closed"
        conn.close()
    resume = threading.Event()
    try:
        ta = threading.Thread(target=upload, args=("vola", resume))
        ta.start()
        assert halfway.wait(10)
        tb = threading.Thread(target=upload, args=("volb", None))
        tb.start()
        tb.join(15)
        resume.set()
        ta.join(15)
    finally:
        co.shutil.disk_usage = real
        srv.shutdown()
    assert results["vola"] == 200 and results["volb"] in (507, "closed"), results
    assert co._in_flight == {}


def test_self_update_installs_published_files_and_refuses_broken_ones():
    import shutil as sh
    import submit as sb
    here = pathlib.Path(co.__file__).resolve().parent
    install = pathlib.Path(tempfile.mkdtemp())
    for n in ("submit.py", "pack_stage.py", "yt_harvest.py"):
        sh.copy2(here / n, install / n)
    (install / "pack_stage.py").write_text((here / "pack_stage.py").read_text() + "\n# old local copy\n")
    (install / "swarm.env").write_text("export SWARM_TOKEN='keep-me'\n")
    srv = _serve(pathlib.Path(tempfile.mkdtemp()) / "t.db", install, 0)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    old_here = sb.HERE
    sb.HERE = install
    try:
        assert sb.self_update(url) is False  # pack_stage.py replaced; submit.py was already current
        assert (install / "pack_stage.py").read_bytes() == (here / "pack_stage.py").read_bytes()
        assert (install / "swarm.env").read_text() == "export SWARM_TOKEN='keep-me'\n"
        assert not (install / "keepalive.sh").exists()  # never installs what was not installed
        real_read = co.Path.read_bytes  # now the coordinator publishes a submit.py that does not compile
        co.Path.read_bytes = lambda p: b"def broken(:\n" if p.name == "submit.py" else real_read(p)
        try:
            before = (install / "submit.py").read_bytes()
            assert sb.self_update(url) is False
            assert (install / "submit.py").read_bytes() == before and not (install / "submit.py.new").exists()
        finally:
            co.Path.read_bytes = real_read
    finally:
        sb.HERE = old_here
        srv.shutdown()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} checks passed")
