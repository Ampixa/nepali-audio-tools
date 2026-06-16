"""Lightweight human-listening review dashboard for the Nepali TTS-ready dataset.

Uses only the Python standard library. Run on the host that holds the local
WebDataset package (e.g. k2):

    /Volumes/T9/asr_work/venvs/tts_clean/bin/python app.py

Then access http://<host>:8123/  (port-forward if needed).
"""
import io
import json
import os
import random
import tarfile
import time
import urllib.parse
from collections import Counter
from pathlib import Path
from wsgiref.simple_server import make_server, WSGIServer, WSGIRequestHandler
from socketserver import ThreadingMixIn

# ----------------------------- config -----------------------------
DATA_ROOT = Path(os.environ.get("TTS_READY_ROOT", "/Volumes/T9/asr_work/tts_ready_sharded_upload_20260615"))
METADATA_PATH = Path(os.environ.get("TTS_READY_METADATA", DATA_ROOT / "metadata.jsonl"))
SHARD_DIR = Path(os.environ.get("TTS_READY_SHARDS", DATA_ROOT / "audio_shards"))
LABEL_PATH = Path(os.environ.get("TTS_READY_LABELS", DATA_ROOT / "human_listening_labels.jsonl"))
PORT = int(os.environ.get("TTS_READY_DASHBOARD_PORT", "8123"))

APP_DIR = Path(__file__).resolve().parent

# ----------------------------- load metadata -----------------------------
print(f"Loading metadata from {METADATA_PATH} ...", flush=True)
rows = []
with open(METADATA_PATH, "r", encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
print(f"Loaded {len(rows):,} rows", flush=True)

source_counts = Counter(r.get("source", "unknown") for r in rows)
lane_counts = Counter(r.get("package_lane", "unknown") for r in rows)

# ----------------------------- load listening pack (640 samples) -----------------------------
LISTENING_PACK_PATH = APP_DIR / "listening_pack_combined.jsonl"
listening_pack = []
listening_pack_lane_counts = Counter()
if LISTENING_PACK_PATH.exists():
    print(f"Loading listening pack from {LISTENING_PACK_PATH} ...", flush=True)
    with open(LISTENING_PACK_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            listening_pack.append(r)
            listening_pack_lane_counts[r.get("lane", "unknown")] += 1
    print(f"Loaded {len(listening_pack):,} listening-pack rows", flush=True)

# ----------------------------- shard helpers -----------------------------
def shard_path(shard_idx: int) -> Path:
    return SHARD_DIR / f"shard_{shard_idx:05d}.tar"

_tar_cache = {}

def get_tar(shard_idx: int):
    if shard_idx not in _tar_cache:
        p = shard_path(shard_idx)
        if not p.exists():
            raise FileNotFoundError(f"Shard not found: {p}")
        _tar_cache[shard_idx] = tarfile.open(p, "r")
    return _tar_cache[shard_idx]


def extract_audio_bytes(shard_idx: int, shard_key: str) -> bytes:
    tar = get_tar(shard_idx)
    m = tar.getmember(f"{shard_key}.bin")
    return tar.extractfile(m).read()


# ----------------------------- response helpers -----------------------------
def json_response(data, status="200 OK"):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    return status, [("Content-Type", "application/json"), ("Content-Length", str(len(body)))], [body]


def text_response(text, content_type="text/plain", status="200 OK"):
    body = text.encode("utf-8")
    return status, [("Content-Type", content_type), ("Content-Length", str(len(body)))], [body]


def file_response(path, content_type):
    data = path.read_bytes()
    return "200 OK", [("Content-Type", content_type), ("Content-Length", str(len(data)))], [data]


def bad_request(msg):
    return text_response(msg, status="400 Bad Request")


def not_found(msg):
    return text_response(msg, status="404 Not Found")


# ----------------------------- api handlers -----------------------------
def handle_stats():
    labeled_ids = set()
    listening_labeled = 0
    if LABEL_PATH.exists():
        with open(LABEL_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    item = json.loads(line)
                    labeled_ids.add(item.get("id"))
                    if item.get("listening_pack"):
                        listening_labeled += 1
    return json_response({
        "total_rows": len(rows),
        "labeled_rows": len(labeled_ids),
        "sources": dict(source_counts.most_common()),
        "lanes": dict(lane_counts.most_common()),
        "listening_pack_rows": len(listening_pack),
        "listening_pack_lanes": dict(listening_pack_lane_counts.most_common()),
        "listening_pack_labeled": listening_labeled,
    })


def handle_sample(query):
    n = min(int(query.get("n", ["10"])[0]), 50)
    source = query.get("source", [""])[0]
    lane = query.get("lane", [""])[0]
    min_snr = float(query["min_snr"][0]) if "min_snr" in query else None
    max_snr = float(query["max_snr"][0]) if "max_snr" in query else None
    stratify = query.get("stratify", ["source"])[0]

    def _match(value, selected):
        if selected in ("null", "None"):
            return value is None
        return value == selected

    pool = rows
    if source:
        pool = [r for r in pool if _match(r.get("source"), source)]
    if lane:
        pool = [r for r in pool if _match(r.get("package_lane"), lane)]
    if min_snr is not None:
        pool = [r for r in pool if (r.get("estimated_snr_db") or 0) >= min_snr]
    if max_snr is not None:
        pool = [r for r in pool if (r.get("estimated_snr_db") or 999) <= max_snr]

    if not pool:
        return json_response({"samples": []})

    key_fn = {
        "source": lambda r: r.get("source", "unknown"),
        "lane": lambda r: r.get("package_lane", "unknown"),
    }.get(stratify, lambda r: "all")

    buckets = {}
    for r in pool:
        buckets.setdefault(key_fn(r), []).append(r)

    bucket_keys = list(buckets.keys())
    random.shuffle(bucket_keys)
    picked = []
    i = 0
    while len(picked) < n and any(buckets[k] for k in bucket_keys):
        k = bucket_keys[i % len(bucket_keys)]
        if buckets[k]:
            r = buckets[k].pop(random.randrange(len(buckets[k])))
            picked.append(r)
        i += 1

    out = []
    for r in picked:
        out.append({
            "id": r["id"],
            "text": r["text"],
            "source": r.get("source"),
            "package_lane": r.get("package_lane"),
            "duration_sec": r.get("duration_sec"),
            "estimated_snr_db": r.get("estimated_snr_db"),
            "emotion_top": r.get("emotion_top"),
            "diarization_status": r.get("diarization_status"),
            "shard_idx": r["shard_idx"],
            "shard_key": r["shard_key"],
        })
    return json_response({"samples": out})


def handle_audio(path_parts):
    # /api/audio/<shard_idx>/<shard_key>
    # path_parts = ['', 'api', 'audio', '<shard_idx>', '<shard_key>']
    if len(path_parts) != 5:
        return not_found("bad audio path")
    try:
        shard_idx = int(path_parts[3])
        shard_key = urllib.parse.unquote(path_parts[4])
        data = extract_audio_bytes(shard_idx, shard_key)
    except Exception as e:
        return not_found(str(e))
    return "200 OK", [("Content-Type", "audio/wav"), ("Content-Length", str(len(data)))], [data]


def handle_listening_pack(query):
    lane = query.get("lane", [""])[0]
    def _match(value, selected):
        if selected in ("null", "None"):
            return value is None
        return value == selected

    out = []
    for r in listening_pack:
        if lane and not _match(r.get("lane"), lane):
            continue
        out.append({
            "id": r["id"],
            "text": r["text"],
            "lane": r.get("lane"),
            "source": r.get("source"),
            "duration_sec": r.get("duration_sec"),
            "bucket": r.get("bucket"),
            "risk_flags": r.get("risk_flags"),
            "audio_url": "/api/audio_file?path=" + urllib.parse.quote(r["audio_path"], safe=""),
        })
    return json_response({"samples": out})


def handle_audio_file(query):
    path_str = query.get("path", [""])[0]
    if not path_str:
        return bad_request("missing path")
    path = Path(urllib.parse.unquote(path_str))
    # Restrict to expected audio roots to avoid path traversal
    allowed_roots = (
        Path("/Volumes/T9/asr_work"),
        APP_DIR,
    )
    if not any(str(path).startswith(str(root)) for root in allowed_roots):
        return bad_request("disallowed path")
    if not path.exists() or not path.is_file():
        return not_found(f"audio not found: {path}")
    data = path.read_bytes()
    return "200 OK", [("Content-Type", "audio/wav"), ("Content-Length", str(len(data)))], [data]


def handle_labels_post(environ):
    try:
        length = int(environ.get("CONTENT_LENGTH", 0))
    except ValueError:
        length = 0
    raw = environ["wsgi.input"].read(length).decode("utf-8")
    payload = json.loads(raw)
    if not isinstance(payload, list):
        payload = [payload]

    LABEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LABEL_PATH, "a", encoding="utf-8") as f:
        for item in payload:
            item["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    return json_response({"saved": len(payload)})


def handle_labels_get():
    labels = []
    if LABEL_PATH.exists():
        with open(LABEL_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    labels.append(json.loads(line))
    return json_response({"labels": labels})


# ----------------------------- wsgi app -----------------------------
def application(environ, start_response):
    method = environ["REQUEST_METHOD"]
    path = environ.get("PATH_INFO", "/")
    query_string = environ.get("QUERY_STRING", "")
    query = urllib.parse.parse_qs(query_string)

    # static / index
    if path == "/":
        return finish(start_response, file_response(APP_DIR / "templates" / "index.html", "text/html"))
    if path == "/static/style.css":
        return finish(start_response, file_response(APP_DIR / "static" / "style.css", "text/css"))
    if path == "/static/app.js":
        return finish(start_response, file_response(APP_DIR / "static" / "app.js", "application/javascript"))

    # api
    if path == "/api/stats":
        return finish(start_response, handle_stats())
    if path == "/api/sample":
        return finish(start_response, handle_sample(query))
    if path == "/api/listening_pack":
        return finish(start_response, handle_listening_pack(query))
    if path == "/api/audio_file":
        return finish(start_response, handle_audio_file(query))
    if path.startswith("/api/audio/"):
        return finish(start_response, handle_audio(path.split("/")))
    if path == "/api/labels":
        if method == "POST":
            return finish(start_response, handle_labels_post(environ))
        return finish(start_response, handle_labels_get())

    return finish(start_response, not_found("Not found"))


def finish(start_response, result):
    status, headers, body = result
    start_response(status, headers)
    return body


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    server = make_server("0.0.0.0", PORT, application, server_class=ThreadingWSGIServer)
    print(f"Dashboard running on http://0.0.0.0:{PORT}/", flush=True)
    server.serve_forever()
