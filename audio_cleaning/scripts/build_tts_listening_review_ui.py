#!/usr/bin/env python3
"""Generate a standalone local HTML review UI for TTS listening labels."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_MASTER = CATALOG / "tts_listening_master_queue_20260613.tsv"
DEFAULT_OUT_HTML = CATALOG / "tts_listening_master_review_20260613.html"
DEFAULT_OUT_JSON = CATALOG / "tts_listening_master_review_20260613.json"
BASE_LABEL_FIELDS = ["label_audio_clean", "label_text_match", "label_single_speaker"]
OPTIONAL_LABEL_FIELDS = ["label_speaker_suitable_tts"]
NOTE_FIELDS = ["notes"]
LABEL_TITLES = {
    "label_audio_clean": "Audio clean",
    "label_text_match": "Text match",
    "label_single_speaker": "Single speaker",
    "label_speaker_suitable_tts": "TTS suitable",
}


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


def audio_file_for_row(master_row: dict[str, str]) -> str:
    return master_row.get("local_audio_file") or master_row.get("audio_file") or ""


def row_id_for_row(master_row: dict[str, str]) -> str:
    return master_row.get("master_review_id") or str(master_row.get("review_index") or master_row.get("id") or "")


def relative_audio_path(master_row: dict[str, str], html_path: Path) -> str:
    audio_file = Path(audio_file_for_row(master_row)).resolve()
    return audio_file.relative_to(html_path.parent.resolve()).as_posix()


def label_fields_for(fieldnames: list[str]) -> list[str]:
    fields = [field for field in BASE_LABEL_FIELDS if field in fieldnames]
    fields.extend(field for field in OPTIONAL_LABEL_FIELDS if field in fieldnames)
    return fields


def build_html(rows: list[dict[str, str]], fieldnames: list[str], html_path: Path, title: str, export_filename: str) -> str:
    payload: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["master_review_id"] = row_id_for_row(row)
        item["audio_src"] = relative_audio_path(row, html_path)
        payload.append(item)

    data_json = json.dumps(payload, ensure_ascii=False)
    fields_json = json.dumps(fieldnames, ensure_ascii=False)
    labels_json = json.dumps(label_fields_for(fieldnames), ensure_ascii=False)
    label_titles_json = json.dumps(LABEL_TITLES, ensure_ascii=False)

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f7f8fa;
      --panel: #ffffff;
      --ink: #16202a;
      --muted: #5d6b78;
      --line: #d7dde3;
      --pass: #1d7f4f;
      --fail: #b33a3a;
      --review: #8a6d1f;
      --active: #123f7a;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--ink);
      font-size: 14px;
    }}
    header {{
      position: sticky;
      top: 0;
      z-index: 10;
      display: grid;
      grid-template-columns: minmax(280px, 1fr) auto;
      gap: 16px;
      align-items: center;
      padding: 14px 18px;
      border-bottom: 1px solid var(--line);
      background: rgba(255, 255, 255, 0.96);
      backdrop-filter: blur(8px);
    }}
    h1 {{
      margin: 0;
      font-size: 18px;
      font-weight: 650;
      letter-spacing: 0;
    }}
    .stats {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      color: var(--muted);
      margin-top: 4px;
    }}
    .actions {{
      display: flex;
      gap: 8px;
      align-items: center;
      flex-wrap: wrap;
      justify-content: flex-end;
    }}
    button, select, input, textarea {{
      font: inherit;
    }}
    button, select {{
      border: 1px solid var(--line);
      background: var(--panel);
      color: var(--ink);
      border-radius: 6px;
      min-height: 34px;
      padding: 6px 10px;
    }}
    button {{
      cursor: pointer;
    }}
    button.primary {{
      border-color: var(--active);
      background: var(--active);
      color: white;
    }}
    main {{
      display: grid;
      grid-template-columns: 320px minmax(0, 1fr);
      min-height: calc(100vh - 64px);
    }}
    aside {{
      border-right: 1px solid var(--line);
      background: #eef2f6;
      overflow: auto;
      max-height: calc(100vh - 64px);
    }}
    .filters {{
      display: grid;
      gap: 8px;
      padding: 12px;
      border-bottom: 1px solid var(--line);
      background: #f9fafb;
    }}
    .list {{
      display: grid;
    }}
    .row {{
      display: grid;
      gap: 4px;
      padding: 10px 12px;
      border: 0;
      border-bottom: 1px solid var(--line);
      text-align: left;
      border-radius: 0;
      background: transparent;
    }}
    .row.active {{
      background: #dfe9f5;
      border-left: 4px solid var(--active);
      padding-left: 8px;
    }}
    .row-title {{
      font-weight: 650;
      overflow-wrap: anywhere;
    }}
    .row-meta {{
      color: var(--muted);
      font-size: 12px;
    }}
    .workspace {{
      padding: 18px;
      overflow: auto;
      max-height: calc(100vh - 64px);
    }}
    .review-panel {{
      display: grid;
      gap: 16px;
      max-width: 980px;
    }}
    .meta-grid {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 8px;
    }}
    .metric {{
      padding: 9px 10px;
      border: 1px solid var(--line);
      background: var(--panel);
      border-radius: 6px;
      min-width: 0;
    }}
    .metric-label {{
      color: var(--muted);
      font-size: 12px;
      margin-bottom: 3px;
    }}
    .metric-value {{
      overflow-wrap: anywhere;
      font-weight: 600;
    }}
    audio {{
      width: 100%;
    }}
    .text-box {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 14px;
      font-size: 18px;
      line-height: 1.55;
      overflow-wrap: anywhere;
    }}
    .label-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
    }}
    .label-card {{
      display: grid;
      gap: 8px;
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 12px;
    }}
    .label-title {{
      font-weight: 650;
    }}
    .segmented {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 6px;
    }}
    .segmented button {{
      min-width: 0;
      padding-inline: 6px;
    }}
    .segmented button.selected[data-value="pass"] {{
      border-color: var(--pass);
      background: var(--pass);
      color: white;
    }}
    .segmented button.selected[data-value="fail"] {{
      border-color: var(--fail);
      background: var(--fail);
      color: white;
    }}
    .segmented button.selected[data-value="review"] {{
      border-color: var(--review);
      background: var(--review);
      color: white;
    }}
    textarea {{
      width: 100%;
      min-height: 90px;
      resize: vertical;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 10px;
    }}
    .nav-buttons {{
      display: flex;
      justify-content: space-between;
      gap: 10px;
    }}
    @media (max-width: 820px) {{
      header, main {{
        display: block;
      }}
      aside {{
        max-height: 280px;
        border-right: 0;
        border-bottom: 1px solid var(--line);
      }}
      .workspace {{
        max-height: none;
      }}
      .meta-grid, .label-grid {{
        grid-template-columns: 1fr;
      }}
      .actions {{
        justify-content: flex-start;
        margin-top: 10px;
      }}
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>{escape(title)}</h1>
      <div class="stats">
        <span id="position"></span>
        <span id="progress"></span>
        <span id="hourProgress"></span>
        <span id="decision"></span>
      </div>
    </div>
    <div class="actions">
      <select id="laneFilter" aria-label="Lane filter"></select>
      <select id="statusFilter" aria-label="Status filter">
        <option value="all">All rows</option>
        <option value="unlabeled">Unlabeled</option>
        <option value="keep">Keep</option>
        <option value="reject">Reject</option>
        <option value="review">Review</option>
      </select>
      <select id="requiredFieldFilter" aria-label="Required field filter"></select>
      <select id="secondaryNoiseFilter" aria-label="Secondary noise filter"></select>
      <button id="exportBtn" class="primary">Export TSV</button>
    </div>
  </header>
  <main>
    <aside>
      <div class="filters">
        <input id="searchBox" type="search" placeholder="Search channel, title, text, id">
      </div>
      <div id="list" class="list"></div>
    </aside>
    <section class="workspace">
      <div id="panel" class="review-panel"></div>
    </section>
  </main>
  <script>
    const rows = {data_json};
    const fieldnames = {fields_json};
    const labelFields = {labels_json};
    const labelTitles = {label_titles_json};
    const storageKey = "tts-listening-review:" + location.pathname;
    const saved = JSON.parse(localStorage.getItem(storageKey) || "{{}}");
    let activeId = rows[0]?.master_review_id || "";

    function rowWithLabels(row) {{
      return {{...row, ...(saved[row.master_review_id] || {{}})}};
    }}
    function saveLabels(id, patch) {{
      saved[id] = {{...(saved[id] || {{}}), ...patch}};
      for (const key of Object.keys(saved[id])) {{
        if (!saved[id][key]) delete saved[id][key];
      }}
      if (!Object.keys(saved[id]).length) delete saved[id];
      localStorage.setItem(storageKey, JSON.stringify(saved));
      render();
    }}
    function labelState(value) {{
      const v = String(value || "").trim().toLowerCase();
      if (!v) return "unlabeled";
      if (["1", "true", "yes", "y", "pass", "passes", "keep", "clean", "match", "single", "ok"].includes(v)) return "pass";
      if (["0", "false", "no", "n", "fail", "fails", "reject", "bad", "dirty", "mismatch", "multi", "overlap"].includes(v)) return "fail";
      if (["review", "unsure", "maybe", "check", "needs_review"].includes(v)) return "review";
      return "review";
    }}
    function rowLabelFields(row) {{
      const required = String(row.human_required_fields || "").split(",").map((field) => field.trim()).filter(Boolean);
      if (!required.length) return labelFields;
      const relevant = new Set(required);
      for (const field of labelFields) {{
        if (String(row[field] || "").trim()) relevant.add(field);
      }}
      return labelFields.filter((field) => relevant.has(field));
    }}
    function editableLabelFields(row) {{
      const required = String(row.human_required_fields || "").split(",").map((field) => field.trim()).filter(Boolean);
      return required.length ? labelFields.filter((field) => required.includes(field)) : labelFields;
    }}
    function requiredFields(row) {{
      return String(row.human_required_fields || "").split(",").map((field) => field.trim()).filter(Boolean);
    }}
    function countBy(values) {{
      return values.reduce((acc, value) => {{
        if (!value) return acc;
        acc[value] = (acc[value] || 0) + 1;
        return acc;
      }}, {{}});
    }}
    function sumHoursBy(entries) {{
      return entries.reduce((acc, entry) => {{
        if (!entry.key) return acc;
        acc[entry.key] = (acc[entry.key] || 0) + numberValue(entry.hours);
        return acc;
      }}, {{}});
    }}
    function filterLabel(label, count, hours) {{
      return `${{label}} (${{count}} · ${{fmtHours(hours)}}h)`;
    }}
    function decision(row) {{
      const states = rowLabelFields(row).map((field) => labelState(row[field]));
      if (states.includes("fail")) return "reject";
      if (states.every((state) => state === "pass")) return "keep";
      if (states.some((state) => state === "review")) return "review";
      return "unlabeled";
    }}
    function numberValue(value) {{
      const n = Number(String(value || "").replace(/,/g, ""));
      return Number.isFinite(n) ? n : 0;
    }}
    function fmtHours(value) {{
      let text = Number(value || 0).toFixed(3);
      while (text.includes(".") && text.endsWith("0")) text = text.slice(0, -1);
      if (text.endsWith(".")) text = text.slice(0, -1);
      return text;
    }}
    function routeProgress() {{
      const first = rows[0] || {{}};
      const needed = numberValue(first.stop_go_exception_keep_needed_hours);
      const rejectBudget = numberValue(first.stop_go_reject_budget_hours);
      const totals = rows.map(rowWithLabels).reduce((acc, row) => {{
        const rowDecision = decision(row);
        const represented = numberValue(row.represented_duration_hours);
        if (rowDecision === "keep") acc.keep += represented;
        if (rowDecision === "reject") acc.reject += represented;
        return acc;
      }}, {{keep: 0, reject: 0}});
      return {{
        needed,
        rejectBudget,
        keep: totals.keep,
        reject: totals.reject,
        remaining: Math.max(0, needed - totals.keep),
        fallback: rejectBudget > 0 && totals.reject > rejectBudget,
        success: needed > 0 && totals.keep >= needed
      }};
    }}
    function filteredRows() {{
      const lane = document.getElementById("laneFilter").value;
      const status = document.getElementById("statusFilter").value;
      const requiredField = document.getElementById("requiredFieldFilter").value;
      const secondaryNoise = document.getElementById("secondaryNoiseFilter").value;
      const q = document.getElementById("searchBox").value.trim().toLowerCase();
      return rows.filter((raw) => {{
        const row = rowWithLabels(raw);
        if (lane !== "all" && row.lane !== lane) return false;
        if (status !== "all" && decision(row) !== status) return false;
        if (requiredField !== "all" && !requiredFields(row).includes(requiredField)) return false;
        if (secondaryNoise !== "all" && row.secondary_noise_bucket !== secondaryNoise) return false;
        if (!q) return true;
        return [row.master_review_id, row.channel, row.title, row.text, row.video_id, row.review_bucket, row.secondary_noise_bucket, row.secondary_noise_flags, row.asr_bucket]
          .some((value) => String(value || "").toLowerCase().includes(q));
      }});
    }}
    function setActive(id) {{
      activeId = id;
      render();
    }}
    function renderFilters() {{
      const laneFilter = document.getElementById("laneFilter");
      if (!laneFilter.options.length) {{
        const lanes = [...new Set(rows.map((row) => row.lane))];
        const laneCounts = countBy(rows.map((row) => row.lane));
        const laneHours = sumHoursBy(rows.map((row) => ({{key: row.lane, hours: row.represented_duration_hours}})));
        const totalHours = rows.reduce((sum, row) => sum + numberValue(row.represented_duration_hours), 0);
        laneFilter.innerHTML = `<option value="all">${{escapeHtml(filterLabel("All lanes", rows.length, totalHours))}}</option>` + lanes.map((lane) => `<option value="${{escapeHtml(lane)}}">${{escapeHtml(filterLabel(lane, laneCounts[lane] || 0, laneHours[lane] || 0))}}</option>`).join("");
      }}
      const requiredFieldFilter = document.getElementById("requiredFieldFilter");
      if (!requiredFieldFilter.options.length) {{
        const required = [...new Set(rows.flatMap(requiredFields))];
        const requiredCounts = countBy(rows.flatMap(requiredFields));
        const requiredHours = sumHoursBy(rows.flatMap((row) => requiredFields(row).map((field) => ({{key: field, hours: row.represented_duration_hours}}))));
        const totalHours = rows.reduce((sum, row) => sum + numberValue(row.represented_duration_hours), 0);
        requiredFieldFilter.innerHTML = `<option value="all">${{escapeHtml(filterLabel("All required fields", rows.length, totalHours))}}</option>` + required.map((field) => `<option value="${{escapeHtml(field)}}">${{escapeHtml(filterLabel(labelTitles[field] || field, requiredCounts[field] || 0, requiredHours[field] || 0))}}</option>`).join("");
      }}
      const secondaryNoiseFilter = document.getElementById("secondaryNoiseFilter");
      if (!secondaryNoiseFilter.options.length) {{
        const buckets = [...new Set(rows.map((row) => row.secondary_noise_bucket).filter(Boolean))];
        const bucketCounts = countBy(rows.map((row) => row.secondary_noise_bucket));
        const bucketHours = sumHoursBy(rows.map((row) => ({{key: row.secondary_noise_bucket, hours: row.represented_duration_hours}})));
        const totalHours = rows.reduce((sum, row) => sum + numberValue(row.represented_duration_hours), 0);
        secondaryNoiseFilter.innerHTML = `<option value="all">${{escapeHtml(filterLabel("All secondary", rows.length, totalHours))}}</option>` + buckets.map((bucket) => `<option value="${{escapeHtml(bucket)}}">${{escapeHtml(filterLabel(bucket, bucketCounts[bucket] || 0, bucketHours[bucket] || 0))}}</option>`).join("");
      }}
    }}
    function renderList(items) {{
      const list = document.getElementById("list");
      list.innerHTML = items.map((raw) => {{
        const row = rowWithLabels(raw);
        return `<button class="row ${{row.master_review_id === activeId ? "active" : ""}}" onclick="setActive('${{row.master_review_id}}')">
          <span class="row-title">${{escapeHtml(row.master_review_id)}} · ${{escapeHtml(decision(row))}}</span>
          <span class="row-meta">${{escapeHtml(row.channel)}} · ${{escapeHtml(row.review_bucket)}} · ${{escapeHtml(row.duration_sec)}}s · ${{escapeHtml(row.secondary_noise_bucket || "")}}</span>
        </button>`;
      }}).join("");
    }}
    function renderPanel(row) {{
      const panel = document.getElementById("panel");
      const labeled = rowWithLabels(row);
      panel.innerHTML = `
        <div class="meta-grid">
          ${{metric("ID", labeled.master_review_id)}}
          ${{metric("Lane", labeled.lane)}}
          ${{metric("Channel", labeled.channel)}}
          ${{metric("Bucket", labeled.review_bucket)}}
          ${{metric("Duration", `${{labeled.duration_sec}} sec`)}}
          ${{metric("Music", labeled.music_score)}}
          ${{metric("Noise", labeled.noise_score)}}
          ${{metric("Speech", labeled.speech_event_score)}}
          ${{metric("Secondary proxy", labeled.secondary_noise_bucket)}}
          ${{metric("Secondary flags", labeled.secondary_noise_flags)}}
          ${{metric("ASR bucket", labeled.asr_bucket)}}
        </div>
        <audio controls src="${{escapeHtml(labeled.audio_src)}}"></audio>
        <div class="text-box">${{escapeHtml(labeled.text)}}</div>
        <div class="label-grid">${{editableLabelFields(labeled).map((field) => labelCard(labeled, field, labelTitles[field] || field)).join("")}}</div>
        <textarea id="notes" placeholder="Notes">${{escapeHtml(labeled.notes || "")}}</textarea>
        <div class="nav-buttons">
          <button onclick="move(-1)">Previous</button>
          <button onclick="markAllPass()">Pass required</button>
          <button onclick="markAllPassAndNext()">Pass required and next</button>
          <button onclick="move(1)">Next</button>
        </div>
      `;
      document.getElementById("notes").addEventListener("input", (event) => saveLabels(labeled.master_review_id, {{notes: event.target.value}}));
    }}
    function metric(label, value) {{
      return `<div class="metric"><div class="metric-label">${{escapeHtml(label)}}</div><div class="metric-value">${{escapeHtml(value)}}</div></div>`;
    }}
    function labelCard(row, field, title) {{
      const current = labelState(row[field]);
      return `<div class="label-card">
        <div class="label-title">${{escapeHtml(title)}}</div>
        <div class="segmented">
          ${{labelButton(row, field, "", "Clear", current)}}
          ${{labelButton(row, field, "pass", "Pass", current)}}
          ${{labelButton(row, field, "fail", "Fail", current)}}
          ${{labelButton(row, field, "review", "Review", current)}}
        </div>
      </div>`;
    }}
    function labelButton(row, field, value, label, current) {{
      const selected = value ? current === value : current === "unlabeled";
      return `<button data-value="${{escapeHtml(value)}}" class="${{selected ? "selected" : ""}}" onclick="saveLabels('${{row.master_review_id}}', {{${{JSON.stringify(field)}}: '${{value}}'}})">${{label}}</button>`;
    }}
    function markAllPass() {{
      const row = rowWithLabels(rows.find((item) => item.master_review_id === activeId) || rows[0]);
      const patch = Object.fromEntries(editableLabelFields(row).map((field) => [field, "pass"]));
      saveLabels(activeId, patch);
    }}
    function markAllPassAndNext() {{
      const row = rowWithLabels(rows.find((item) => item.master_review_id === activeId) || rows[0]);
      const patch = Object.fromEntries(editableLabelFields(row).map((field) => [field, "pass"]));
      saveLabels(activeId, patch);
      move(1);
    }}
    function move(delta) {{
      const items = filteredRows();
      const index = items.findIndex((row) => row.master_review_id === activeId);
      const next = items[Math.max(0, Math.min(items.length - 1, index + delta))];
      if (next) setActive(next.master_review_id);
    }}
    function renderStats(items) {{
      const fullRows = rows.map(rowWithLabels);
      const counts = fullRows.reduce((acc, row) => {{
        acc[decision(row)] = (acc[decision(row)] || 0) + 1;
        return acc;
      }}, {{}});
      const activeIndex = rows.findIndex((row) => row.master_review_id === activeId) + 1;
      const route = routeProgress();
      document.getElementById("position").textContent = `${{activeIndex}} / ${{rows.length}}`;
      document.getElementById("progress").textContent = `keep ${{counts.keep || 0}} · reject ${{counts.reject || 0}} · review ${{counts.review || 0}} · unlabeled ${{counts.unlabeled || 0}}`;
      document.getElementById("hourProgress").textContent = route.needed ? `kept ${{fmtHours(route.keep)}}h / need ${{fmtHours(route.needed)}}h · remaining ${{fmtHours(route.remaining)}}h · rejected ${{fmtHours(route.reject)}}h / budget ${{fmtHours(route.rejectBudget)}}h${{route.success ? " · target reached" : ""}}${{route.fallback ? " · fallback needed" : ""}}` : "";
      const active = rowWithLabels(rows.find((row) => row.master_review_id === activeId) || rows[0]);
      document.getElementById("decision").textContent = `current: ${{decision(active)}} · filtered ${{items.length}}`;
    }}
    function exportTsv() {{
      const outRows = rows.map(rowWithLabels);
      const lines = [fieldnames.join("\\t")];
      for (const row of outRows) {{
        lines.push(fieldnames.map((field) => cleanCell(row[field])).join("\\t"));
      }}
      const blob = new Blob([lines.join("\\n") + "\\n"], {{type: "text/tab-separated-values;charset=utf-8"}});
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "{escape(export_filename)}";
      a.click();
      URL.revokeObjectURL(url);
    }}
    function cleanCell(value) {{
      return String(value || "").replace(/\\t/g, " ").replace(/\\r?\\n/g, " ");
    }}
    function escapeHtml(value) {{
      return String(value ?? "").replace(/[&<>"']/g, (char) => ({{"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"}}[char]));
    }}
    function render() {{
      renderFilters();
      const items = filteredRows();
      if (!items.some((row) => row.master_review_id === activeId) && items[0]) activeId = items[0].master_review_id;
      renderList(items);
      const active = rows.find((row) => row.master_review_id === activeId) || rows[0];
      if (active) renderPanel(active);
      renderStats(items);
    }}
    document.getElementById("laneFilter").addEventListener("change", render);
    document.getElementById("statusFilter").addEventListener("change", render);
    document.getElementById("requiredFieldFilter").addEventListener("change", render);
    document.getElementById("secondaryNoiseFilter").addEventListener("change", render);
    document.getElementById("searchBox").addEventListener("input", render);
    document.getElementById("exportBtn").addEventListener("click", exportTsv);
    window.addEventListener("keydown", (event) => {{
      if (event.target.matches("input, textarea")) return;
      if (event.key === "ArrowLeft") move(-1);
      if (event.key === "ArrowRight") move(1);
      if (event.key.toLowerCase() === "p") markAllPassAndNext();
      const numeric = Number(event.key);
      const activeRow = rowWithLabels(rows.find((row) => row.master_review_id === activeId) || rows[0]);
      const editableFields = editableLabelFields(activeRow);
      if (Number.isInteger(numeric) && numeric >= 1 && numeric <= editableFields.length) {{
        saveLabels(activeId, {{[editableFields[numeric - 1]]: "pass"}});
      }}
    }});
    render();
  </script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--title", default="TTS Listening Review")
    parser.add_argument("--export-filename", default="tts_listening_master_queue_20260613.labeled.tsv")
    args = parser.parse_args()

    fieldnames, rows = read_tsv(args.master)
    missing_audio = [audio_file_for_row(row) for row in rows if not audio_file_for_row(row) or not Path(audio_file_for_row(row)).exists()]
    args.out_html.parent.mkdir(parents=True, exist_ok=True)
    args.out_html.write_text(build_html(rows, fieldnames, args.out_html, args.title, args.export_filename), encoding="utf-8")

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready" if rows and not missing_audio else "blocked",
        "master": str(args.master),
        "html": str(args.out_html),
        "rows": len(rows),
        "missing_audio_files": len(missing_audio),
        "missing_audio_sample": missing_audio[:10],
        "label_fields": label_fields_for(fieldnames) + NOTE_FIELDS,
        "export_filename": args.export_filename,
        "usage_note": "Open the HTML file locally, enter labels, export TSV, then run sync_tts_master_labels_to_source_sheets.py --master <exported.tsv> first dry-run and then with --write.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["status"] != "ready":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
