#!/usr/bin/env python3
"""Build a source-bound standalone UI for one queryable review assignment sheet."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import assemble_queryable_listening_reviews as review_assembler  # noqa: E402
import build_queryable_listening_assignments as assignment_builder  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


UI_BUILDER_VERSION = "queryable_listening_review_ui_builder_v3"
SOURCE_PINS_VERSION = "queryable_listening_review_ui_builder_source_pins_v1"
UI_BUILDER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "assignment_builder": Path(assignment_builder.__file__).resolve(),
    "review_assembler": Path(review_assembler.__file__).resolve(),
    "ui_builder": UI_BUILDER_SOURCE_PATH,
}
LABEL_FIELDS = (
    "label_audio_clean",
    "label_text_match",
    "label_single_speaker",
)
LABEL_TITLES = {
    "label_audio_clean": "Audio clean",
    "label_text_match": "Text match",
    "label_single_speaker": "Single speaker",
}
DEFAULT_MAXIMUM_ROWS_PER_SHARD = 500
DEFAULT_MAXIMUM_AUDIO_HOURS_PER_SHARD = 1.0
HTML_FILENAME = "review-00001.html"
HTML_FILENAME_TEMPLATE = "review-{shard_index:05d}.html"
EXPORT_FILENAME_TEMPLATE = "{reviewer_id}.part-{shard_index:05d}.jsonl"
SUMMARY_FILENAME = "summary.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError(f"{label} is not a lowercase SHA-256")
    return text


def verify_hash(path: Path, expected: str, label: str) -> str:
    expected = require_sha256(expected, f"expected {label} hash")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} is not a regular non-symlink file: {path}")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {expected}, got {actual}"
        )
    return actual


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    pins_hash = verify_hash(path, expected_sha256, "source pins")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {"version", "sources"}:
        raise ValueError("source pins keys mismatch")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("source pins source keys mismatch")
    result = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"source pin {label} must contain only sha256")
        result[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return result, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def require_reviewer_id(value: str) -> str:
    reviewer_id = str(value or "").strip()
    if assignment_builder.REVIEWER_ID_PATTERN.fullmatch(reviewer_id) is None:
        raise ValueError("reviewer_id is invalid")
    return reviewer_id


def require_positive_int(value: Any, label: str) -> int:
    text = str(value or "").strip()
    try:
        parsed = int(text)
    except ValueError as exc:
        raise ValueError(f"{label} must be a positive integer") from exc
    if parsed < 1 or str(parsed) != text:
        raise ValueError(f"{label} must be a positive integer")
    return parsed


def require_positive_float(value: Any, label: str) -> float:
    text = str(value or "").strip()
    try:
        parsed = float(text)
    except ValueError as exc:
        raise ValueError(f"{label} must be a positive finite number") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise ValueError(f"{label} must be a positive finite number")
    return parsed


def read_protocol(path: Path, expected_sha256: str) -> tuple[dict[str, Any], str]:
    protocol_hash = verify_hash(path, expected_sha256, "review protocol")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("review protocol must be a JSON object")
    environment = value.get("review_environment")
    labels = value.get("labels")
    if (
        not isinstance(environment, dict)
        or environment.get("listen_to_entire_clip") is not True
        or environment.get("playback_speed") != 1.0
        or not isinstance(labels, dict)
        or not all(field in labels for field in LABEL_FIELDS)
        or not str(value.get("version") or "").strip()
    ):
        raise ValueError("review protocol is incompatible with full normal-speed review")
    return value, protocol_hash


def read_review_rows(
    path: Path,
    reviewer_id: str,
    protocol_version: str,
    protocol_sha256: str,
) -> tuple[list[dict[str, Any]], float]:
    rows: list[dict[str, Any]] = []
    seen_assignments: set[str] = set()
    seen_segments: set[str] = set()
    total_duration = 0.0
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if tuple(reader.fieldnames or ()) != assignment_builder.SHEET_FIELDS:
            raise ValueError("reviewer sheet columns mismatch")
        for expected_index, row in enumerate(reader, 1):
            review_index = require_positive_int(
                row.get("review_index"), f"row {expected_index} review_index"
            )
            if review_index != expected_index:
                raise ValueError("reviewer sheet order is not contiguous")
            assignment_id = str(row.get("assignment_id") or "").strip()
            segment_id = str(row.get("id") or "").strip()
            if not assignment_id or assignment_id in seen_assignments:
                raise ValueError(f"row {review_index} assignment_id is blank or duplicate")
            if not segment_id or segment_id in seen_segments:
                raise ValueError(f"row {review_index} id is blank or duplicate")
            seen_assignments.add(assignment_id)
            seen_segments.add(segment_id)
            pass_index = require_positive_int(
                row.get("pass_index"), f"row {review_index} pass_index"
            )
            if (
                str(row.get("review_protocol_version") or "").strip()
                != protocol_version
                or str(row.get("review_protocol_sha256") or "").strip()
                != protocol_sha256
            ):
                raise ValueError(f"row {review_index} review protocol mismatch")
            if any(str(row.get(field) or "").strip() for field in (*LABEL_FIELDS, "notes")):
                raise ValueError(f"row {review_index} contains prefilled human decisions")
            audio_text = str(row.get("audio_file") or "")
            audio_path = Path(audio_text)
            if (
                not audio_path.is_absolute()
                or audio_path.resolve() != audio_path
                or not audio_path.is_file()
                or audio_path.is_symlink()
            ):
                raise ValueError(
                    f"row {review_index} audio_file is not a canonical regular file"
                )
            duration = require_positive_float(
                row.get("duration_sec"), f"row {review_index} duration_sec"
            )
            text = str(row.get("text") or "")
            if not text.strip():
                raise ValueError(f"row {review_index} text is blank")
            rows.append(
                {
                    "review_index": review_index,
                    "assignment_id": assignment_id,
                    "pass_index": pass_index,
                    "id": segment_id,
                    "audio_src": audio_path.as_uri(),
                    "text": text,
                    "duration_sec": str(row.get("duration_sec")),
                    "speaker_global_id": str(row.get("speaker_global_id") or ""),
                    "source": str(row.get("source") or ""),
                }
            )
            total_duration += duration
    if not rows:
        raise ValueError(f"reviewer {reviewer_id} has no assignments")
    return rows, total_duration


def partition_review_rows(
    rows: list[dict[str, Any]],
    maximum_rows_per_shard: int,
    maximum_audio_hours_per_shard: float,
) -> list[tuple[list[dict[str, Any]], float]]:
    maximum_duration_sec = maximum_audio_hours_per_shard * 3600
    shards: list[tuple[list[dict[str, Any]], float]] = []
    shard_rows: list[dict[str, Any]] = []
    shard_duration_sec = 0.0
    for row in rows:
        duration_sec = float(row["duration_sec"])
        if shard_rows and (
            len(shard_rows) >= maximum_rows_per_shard
            or shard_duration_sec + duration_sec > maximum_duration_sec
        ):
            shards.append((shard_rows, shard_duration_sec))
            shard_rows = []
            shard_duration_sec = 0.0
        shard_rows.append(row)
        shard_duration_sec += duration_sec
    if shard_rows:
        shards.append((shard_rows, shard_duration_sec))
    return shards


def json_for_script(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def build_html(
    rows: list[dict[str, Any]],
    reviewer_id: str,
    sheet_sha256: str,
    protocol: dict[str, Any],
    protocol_sha256: str,
    shard_index: int,
    shard_count: int,
    export_filename: str,
) -> str:
    protocol_labels = {
        field: {
            "title": LABEL_TITLES[field],
            "pass": str(protocol["labels"][field].get("pass") or ""),
            "fail": str(protocol["labels"][field].get("fail") or ""),
        }
        for field in LABEL_FIELDS
    }
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Listening review - {escape(reviewer_id)} - shard {shard_index}</title>
  <style>
    :root {{
      color-scheme: light;
      --canvas: #f4f5f6;
      --surface: #ffffff;
      --sidebar: #e9edf0;
      --ink: #172027;
      --muted: #5d6870;
      --line: #cbd2d7;
      --accent: #006c78;
      --pass: #197443;
      --fail: #aa3038;
      --warn: #936914;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-width: 320px;
      background: var(--canvas);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 14px;
    }}
    button, input, select, textarea {{ font: inherit; letter-spacing: 0; }}
    button, select, input, textarea {{ border-radius: 5px; }}
    header {{
      position: sticky;
      top: 0;
      z-index: 5;
      display: grid;
      grid-template-columns: minmax(220px, 1fr) auto;
      gap: 16px;
      align-items: center;
      min-height: 68px;
      padding: 10px 16px;
      border-bottom: 1px solid var(--line);
      background: rgba(255, 255, 255, 0.98);
    }}
    h1 {{ margin: 0; font-size: 18px; font-weight: 680; letter-spacing: 0; }}
    .summary {{ display: flex; gap: 12px; margin-top: 4px; color: var(--muted); flex-wrap: wrap; }}
    .header-actions {{ display: flex; gap: 8px; align-items: center; }}
    button, select, input {{ min-height: 36px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); padding: 7px 10px; }}
    button {{ cursor: pointer; }}
    button.primary {{ border-color: var(--accent); background: var(--accent); color: #fff; }}
    button:disabled {{ cursor: not-allowed; opacity: 0.48; }}
    main {{ display: grid; grid-template-columns: 310px minmax(0, 1fr); min-height: calc(100vh - 68px); }}
    aside {{ border-right: 1px solid var(--line); background: var(--sidebar); }}
    .filters {{ position: sticky; top: 68px; padding: 10px; border-bottom: 1px solid var(--line); background: var(--sidebar); }}
    .filters input, .filters select {{ width: 100%; margin-bottom: 7px; }}
    .queue {{ display: grid; }}
    .queue button {{
      display: grid;
      gap: 3px;
      width: 100%;
      min-height: 62px;
      border: 0;
      border-bottom: 1px solid var(--line);
      border-radius: 0;
      background: transparent;
      text-align: left;
    }}
    .queue button.active {{ border-left: 4px solid var(--accent); background: #dbe7e9; padding-left: 6px; }}
    .queue-title {{ font-weight: 650; overflow-wrap: anywhere; }}
    .queue-meta {{ color: var(--muted); font-size: 12px; }}
    .workspace {{ min-width: 0; padding: 20px; }}
    .review {{ display: grid; gap: 18px; max-width: 1020px; margin: 0 auto; }}
    .meta {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); border-top: 1px solid var(--line); border-left: 1px solid var(--line); }}
    .metric {{ min-width: 0; padding: 9px 10px; border-right: 1px solid var(--line); border-bottom: 1px solid var(--line); background: var(--surface); }}
    .metric-label {{ color: var(--muted); font-size: 12px; }}
    .metric-value {{ margin-top: 2px; font-weight: 620; overflow-wrap: anywhere; }}
    audio {{ width: 100%; min-height: 44px; }}
    .playback {{ display: grid; gap: 7px; }}
    progress {{ width: 100%; height: 8px; accent-color: var(--accent); }}
    .playback-state {{ color: var(--warn); font-weight: 650; }}
    .playback-state.complete {{ color: var(--pass); }}
    .transcript {{ padding: 14px 0; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); font-size: 18px; line-height: 1.55; overflow-wrap: anywhere; }}
    .labels {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}
    .label {{ display: grid; gap: 8px; }}
    .label-name {{ font-weight: 650; }}
    .segmented {{ display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }}
    .segmented button.selected.pass {{ border-color: var(--pass); background: var(--pass); color: #fff; }}
    .segmented button.selected.fail {{ border-color: var(--fail); background: var(--fail); color: #fff; }}
    textarea {{ width: 100%; min-height: 90px; resize: vertical; border: 1px solid var(--line); background: var(--surface); color: var(--ink); padding: 10px; }}
    .navigation {{ display: flex; justify-content: space-between; gap: 8px; }}
    @media (max-width: 760px) {{
      header {{ position: static; display: block; }}
      .header-actions {{ margin-top: 10px; flex-wrap: wrap; }}
      main {{ display: block; }}
      aside {{ border-right: 0; border-bottom: 1px solid var(--line); max-height: 260px; overflow: auto; }}
      .filters {{ position: sticky; top: 0; }}
      .workspace {{ padding: 14px; }}
      .meta {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .labels {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Listening review</h1>
      <div class="summary"><span>{escape(reviewer_id)}</span><span>shard {shard_index} of {shard_count}</span><span id="position"></span><span id="progressText"></span></div>
    </div>
    <div class="header-actions">
      <select id="statusFilter" aria-label="Filter review status">
        <option value="all">All assignments</option>
        <option value="pending">Pending</option>
        <option value="pass">Pass</option>
        <option value="reject">Reject</option>
      </select>
      <button id="exportButton" class="primary" type="button">Export JSONL</button>
    </div>
  </header>
  <main>
    <aside>
      <div class="filters"><input id="search" type="search" placeholder="Search ID or transcript"></div>
      <div id="queue" class="queue"></div>
    </aside>
    <section class="workspace"><div id="review" class="review"></div></section>
  </main>
  <script>
    const rows = {json_for_script(rows)};
    const labelFields = {json_for_script(LABEL_FIELDS)};
    const labelInfo = {json_for_script(protocol_labels)};
    const reviewerId = {json_for_script(reviewer_id)};
    const sheetSha256 = {json_for_script(sheet_sha256)};
    const protocolSha256 = {json_for_script(protocol_sha256)};
    const shardIndex = {shard_index};
    const storageKey = `queryable-review-v3:${{sheetSha256}}:${{reviewerId}}:${{shardIndex}}`;
    let saved = {{}};
    try {{ saved = JSON.parse(localStorage.getItem(storageKey) || "{{}}") || {{}}; }} catch (_) {{ saved = {{}}; }}
    let activeIndex = 0;
    let playbackSession = null;

    function stateFor(row) {{ return saved[row.assignment_id] || {{}}; }}
    function persist() {{ localStorage.setItem(storageKey, JSON.stringify(saved)); }}
    function setState(row, patch) {{
      saved[row.assignment_id] = {{...stateFor(row), ...patch}};
      persist();
    }}
    function labelsComplete(row) {{ return labelFields.every((field) => ["pass", "fail"].includes(stateFor(row)[field])); }}
    function timestampComplete(row) {{ return Boolean(stateFor(row).reviewed_at); }}
    function rowStatus(row) {{
      const state = stateFor(row);
      if (state.full_playback_confirmed !== true || !labelsComplete(row) || !timestampComplete(row)) return "pending";
      return labelFields.every((field) => state[field] === "pass") ? "pass" : "reject";
    }}
    function saveDecision(row, field, value) {{
      const next = {{...stateFor(row), [field]: value}};
      const complete = next.full_playback_confirmed === true && labelFields.every((name) => ["pass", "fail"].includes(next[name]));
      if (complete) next.reviewed_at = new Date().toISOString(); else delete next.reviewed_at;
      saved[row.assignment_id] = next;
      persist();
      render();
    }}
    function filteredIndexes() {{
      const status = document.getElementById("statusFilter").value;
      const query = document.getElementById("search").value.trim().toLowerCase();
      return rows.map((row, index) => [row, index]).filter(([row]) => {{
        if (status !== "all" && rowStatus(row) !== status) return false;
        if (!query) return true;
        return [row.assignment_id, row.id, row.text, row.source].some((value) => String(value || "").toLowerCase().includes(query));
      }}).map(([, index]) => index);
    }}
    function escapeHtml(value) {{
      return String(value ?? "").replace(/[&<>"']/g, (char) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#039;"}}[char]));
    }}
    function metric(label, value) {{ return `<div class="metric"><div class="metric-label">${{escapeHtml(label)}}</div><div class="metric-value">${{escapeHtml(value)}}</div></div>`; }}
    function renderQueue(indexes) {{
      const queue = document.getElementById("queue");
      queue.innerHTML = indexes.map((index) => {{
        const row = rows[index];
        return `<button type="button" data-index="${{index}}" class="${{index === activeIndex ? "active" : ""}}"><span class="queue-title">${{escapeHtml(row.review_index)}}. ${{escapeHtml(row.id)}}</span><span class="queue-meta">${{escapeHtml(rowStatus(row))}} · ${{escapeHtml(row.duration_sec)}} sec</span></button>`;
      }}).join("");
      queue.querySelectorAll("button").forEach((button) => button.addEventListener("click", () => {{ activeIndex = Number(button.dataset.index); render(); }}));
    }}
    function invalidatePlayback(row) {{
      playbackSession = {{assignmentId: row.assignment_id, eligible: false}};
      if (stateFor(row).full_playback_confirmed === true) setState(row, {{full_playback_confirmed: false, reviewed_at: ""}});
      render();
    }}
    function bindAudio(row) {{
      const audio = document.getElementById("audio");
      const progress = document.getElementById("playbackProgress");
      audio.defaultPlaybackRate = 1;
      audio.playbackRate = 1;
      audio.addEventListener("play", () => {{
        if (playbackSession?.assignmentId === row.assignment_id && playbackSession.eligible) return;
        playbackSession = {{assignmentId: row.assignment_id, eligible: audio.currentTime <= 0.15 && audio.playbackRate === 1}};
      }});
      audio.addEventListener("timeupdate", () => {{
        progress.value = audio.duration > 0 ? Math.min(1, audio.currentTime / audio.duration) : 0;
        if (audio.playbackRate !== 1 && playbackSession?.assignmentId === row.assignment_id) playbackSession.eligible = false;
      }});
      audio.addEventListener("seeking", () => invalidatePlayback(row));
      audio.addEventListener("ratechange", () => {{
        if (audio.playbackRate !== 1) {{ audio.playbackRate = 1; invalidatePlayback(row); }}
      }});
      audio.addEventListener("ended", () => {{
        if (playbackSession?.assignmentId === row.assignment_id && playbackSession.eligible && audio.playbackRate === 1 && audio.duration > 0 && audio.currentTime >= audio.duration - 0.2) {{
          const patch = {{full_playback_confirmed: true}};
          if (labelsComplete(row)) patch.reviewed_at = new Date().toISOString();
          setState(row, patch);
          playbackSession = null;
          render();
        }}
      }});
    }}
    function renderReview(row) {{
      const state = stateFor(row);
      const playbackComplete = state.full_playback_confirmed === true;
      document.getElementById("review").innerHTML = `
        <div class="meta">${{metric("Assignment", row.assignment_id)}}${{metric("Segment", row.id)}}${{metric("Pass", row.pass_index)}}${{metric("Source", row.source)}}</div>
        <div class="playback">
          <audio id="audio" controls preload="metadata" controlsList="nodownload noplaybackrate" src="${{escapeHtml(row.audio_src)}}"></audio>
          <progress id="playbackProgress" max="1" value="${{playbackComplete ? 1 : 0}}"></progress>
          <div class="playback-state ${{playbackComplete ? "complete" : ""}}">${{playbackComplete ? "Full normal-speed playback confirmed" : "Full normal-speed playback required"}}</div>
        </div>
        <div class="transcript">${{escapeHtml(row.text)}}</div>
        <div class="labels">${{labelFields.map((field) => {{
          const current = state[field] || "";
          const info = labelInfo[field];
          return `<div class="label"><div class="label-name" title="${{escapeHtml(info.pass)}}">${{escapeHtml(info.title)}}</div><div class="segmented"><button type="button" data-field="${{field}}" data-value="pass" title="${{escapeHtml(info.pass)}}" class="${{current === "pass" ? "selected pass" : ""}}" ${{playbackComplete ? "" : "disabled"}}>Pass</button><button type="button" data-field="${{field}}" data-value="fail" title="${{escapeHtml(info.fail)}}" class="${{current === "fail" ? "selected fail" : ""}}" ${{playbackComplete ? "" : "disabled"}}>Fail</button></div></div>`;
        }}).join("")}}</div>
        <textarea id="notes" aria-label="Review notes" placeholder="Notes" ${{playbackComplete ? "" : "disabled"}}>${{escapeHtml(state.notes || "")}}</textarea>
        <div class="navigation"><button id="previous" type="button">Previous</button><button id="next" type="button">Next pending</button></div>`;
      bindAudio(row);
      document.querySelectorAll("[data-field]").forEach((button) => button.addEventListener("click", () => saveDecision(row, button.dataset.field, button.dataset.value)));
      document.getElementById("notes").addEventListener("input", (event) => {{ setState(row, {{notes: event.target.value}}); }});
      document.getElementById("previous").addEventListener("click", () => move(-1));
      document.getElementById("next").addEventListener("click", moveToNextPending);
    }}
    function move(delta) {{ activeIndex = Math.max(0, Math.min(rows.length - 1, activeIndex + delta)); render(); }}
    function moveToNextPending() {{
      const next = rows.findIndex((row, index) => index > activeIndex && rowStatus(row) === "pending");
      const wrapped = rows.findIndex((row) => rowStatus(row) === "pending");
      if (next >= 0) activeIndex = next; else if (wrapped >= 0) activeIndex = wrapped; else move(1);
      render();
    }}
    function exportJsonl() {{
      const incomplete = rows.findIndex((row) => rowStatus(row) === "pending");
      if (incomplete >= 0) {{ activeIndex = incomplete; render(); alert("Every assignment requires full playback and three decisive labels before export."); return; }}
      const lines = rows.map((row) => {{
        const state = stateFor(row);
        const record = {{assignment_id: row.assignment_id, id: row.id, review_index: row.review_index, reviewer_id: reviewerId, reviewed_at: state.reviewed_at, full_playback_confirmed: true, label_audio_clean: state.label_audio_clean, label_text_match: state.label_text_match, label_single_speaker: state.label_single_speaker}};
        if (String(state.notes || "").trim()) record.notes = String(state.notes);
        return JSON.stringify(record);
      }});
      const blob = new Blob([lines.join("\\n") + "\\n"], {{type: "application/x-ndjson;charset=utf-8"}});
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = {json_for_script(export_filename)};
      link.click();
      URL.revokeObjectURL(url);
    }}
    function render() {{
      const indexes = filteredIndexes();
      if (!indexes.includes(activeIndex) && indexes.length) activeIndex = indexes[0];
      renderQueue(indexes);
      renderReview(rows[activeIndex]);
      const counts = rows.reduce((acc, row) => {{ acc[rowStatus(row)] += 1; return acc; }}, {{pending:0, pass:0, reject:0}});
      document.getElementById("position").textContent = `${{activeIndex + 1}} / ${{rows.length}}`;
      document.getElementById("progressText").textContent = `pending ${{counts.pending}} · pass ${{counts.pass}} · reject ${{counts.reject}}`;
    }}
    document.getElementById("statusFilter").addEventListener("change", render);
    document.getElementById("search").addEventListener("input", render);
    document.getElementById("exportButton").addEventListener("click", exportJsonl);
    render();
  </script>
</body>
</html>
"""


def build(
    assignment_summary_path: Path,
    assignment_summary_sha256: str,
    reviewer_id_value: str,
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_value: Path,
    maximum_rows_per_shard_value: Any = DEFAULT_MAXIMUM_ROWS_PER_SHARD,
    maximum_audio_hours_per_shard_value: Any = DEFAULT_MAXIMUM_AUDIO_HOURS_PER_SHARD,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening review UI construction"
    )
    reviewer_id = require_reviewer_id(reviewer_id_value)
    maximum_rows_per_shard = require_positive_int(
        maximum_rows_per_shard_value, "maximum_rows_per_shard"
    )
    maximum_audio_hours_per_shard = require_positive_float(
        maximum_audio_hours_per_shard_value, "maximum_audio_hours_per_shard"
    )
    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    summary, assignment_summary_hash, _, sheets, assignment_evidence = (
        review_assembler.read_assignment_summary(
            assignment_summary_path,
            assignment_summary_sha256,
            source_hashes["assignment_builder"],
        )
    )
    if reviewer_id not in summary["active_reviewers"]:
        raise ValueError("reviewer_id is not active in the assignment summary")
    sheet_path, sheet_hash = sheets[reviewer_id]
    protocol_path, protocol_hash = assignment_evidence["review_protocol"]
    protocol, protocol_hash = read_protocol(protocol_path, protocol_hash)
    rows, total_duration_sec = read_review_rows(
        sheet_path,
        reviewer_id,
        str(protocol["version"]),
        protocol_hash,
    )
    shards = partition_review_rows(
        rows,
        maximum_rows_per_shard,
        maximum_audio_hours_per_shard,
    )

    output_root = output_root_value.resolve()
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_root):
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.review-ui.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"review UI lock already exists: {lock_path}") from exc

    staging_root: Path | None = None
    try:
        staging_root = Path(
            tempfile.mkdtemp(prefix=f".{output_root.name}.staging-", dir=output_parent)
        )
        shard_records = []
        for shard_index, (shard_rows, shard_duration_sec) in enumerate(shards, 1):
            html_filename = HTML_FILENAME_TEMPLATE.format(shard_index=shard_index)
            export_filename = EXPORT_FILENAME_TEMPLATE.format(
                reviewer_id=reviewer_id,
                shard_index=shard_index,
            )
            html_path = staging_root / html_filename
            html_path.write_text(
                build_html(
                    shard_rows,
                    reviewer_id,
                    sheet_hash,
                    protocol,
                    protocol_hash,
                    shard_index,
                    len(shards),
                    export_filename,
                ),
                encoding="utf-8",
            )
            shard_records.append(
                {
                    "shard_index": shard_index,
                    "start_review_index": shard_rows[0]["review_index"],
                    "end_review_index": shard_rows[-1]["review_index"],
                    "review_rows": len(shard_rows),
                    "assigned_audio_hours": round(shard_duration_sec / 3600, 9),
                    "html": {
                        "path": str(output_root / html_filename),
                        "sha256": sha256_file(html_path),
                    },
                    "export_filename": export_filename,
                }
            )
        inputs = {
            "assignment_summary": evidence(
                assignment_summary_path, assignment_summary_hash
            ),
            "reviewer_sheet": evidence(sheet_path, sheet_hash),
            "review_protocol": evidence(protocol_path, protocol_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
        }
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        for label, record in {**inputs, **sources}.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before UI builder completion")
        result = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "ui_builder_version": UI_BUILDER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "reviewer_id": reviewer_id,
            "review_rows": len(rows),
            "assigned_audio_hours": round(total_duration_sec / 3600, 9),
            "shard_count": len(shards),
            "maximum_rows_per_shard": maximum_rows_per_shard,
            "maximum_audio_hours_per_shard": maximum_audio_hours_per_shard,
            "shards": shard_records,
            "inputs": inputs,
            "sources": sources,
            "playback_contract": {
                "entire_clip_required": True,
                "playback_speed": 1.0,
                "seeking_invalidates_confirmation": True,
                "rate_change_invalidates_confirmation": True,
                "labels_locked_until_playback_confirmation": True,
                "export_requires_all_confirmations_and_decisions": True,
            },
            "audio_copied_or_decoded": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "ready_for_human_review": True,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "The UI emits reviewer attestations and counts zero hours. Its export "
                "must still pass assignment-bound assembly, independent listening audit, "
                "and the v4 counting receipt."
            ),
        }
        (staging_root / SUMMARY_FILENAME).write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.rename(staging_root, output_root)
        staging_root = None
        return result
    except BaseException:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assignment-summary", required=True, type=Path)
    parser.add_argument("--assignment-summary-sha256", required=True)
    parser.add_argument("--reviewer-id", required=True)
    parser.add_argument("--source-pins", required=True, type=Path)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument(
        "--maximum-rows-per-shard",
        default=DEFAULT_MAXIMUM_ROWS_PER_SHARD,
    )
    parser.add_argument(
        "--maximum-audio-hours-per-shard",
        default=DEFAULT_MAXIMUM_AUDIO_HOURS_PER_SHARD,
    )
    args = parser.parse_args()
    result = build(
        args.assignment_summary,
        args.assignment_summary_sha256,
        args.reviewer_id,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
        args.maximum_rows_per_shard,
        args.maximum_audio_hours_per_shard,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
