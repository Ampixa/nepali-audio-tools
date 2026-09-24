#!/usr/bin/env python3
"""Build a standalone HTML review sheet for audio/text sample annotation."""

from __future__ import annotations

import argparse
import csv
import html
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_qc(path: Path) -> dict[str, dict]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return {row["id"]: row for row in csv.DictReader(f, delimiter="\t")}


def rel(path: str, base: Path) -> str:
    try:
        return Path(path).resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return path


def build_rows(manifest: Path, qc_path: Path, output: Path) -> list[dict]:
    qc = read_qc(qc_path)
    base = output.parent
    rows = []
    for row in read_jsonl(manifest):
        q = qc.get(row["id"], {})
        rows.append(
            {
                "id": row.get("id"),
                "video_id": row.get("video_id"),
                "audio": rel(row.get("review_audio_file") or row.get("audio_filepath", ""), base),
                "text": row.get("text", ""),
                "duration": row.get("duration_sec"),
                "title": row.get("title") or "",
                "source_url": row.get("source_url") or "",
                "rms_dbfs": q.get("rms_dbfs", ""),
                "peak_dbfs": q.get("peak_dbfs", ""),
                "silence_ratio": q.get("silence_ratio", ""),
                "clipping_ratio": q.get("clipping_ratio", ""),
            }
        )
    return rows


def render(rows: list[dict], title: str) -> str:
    payload = json.dumps(rows, ensure_ascii=False)
    escaped_title = html.escape(title)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escaped_title}</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f7f7f4;
      --panel: #ffffff;
      --line: #d8d8d2;
      --text: #1f2528;
      --muted: #667074;
      --keep: #16794c;
      --reject: #b42318;
      --review: #915e00;
    }}
    body {{ margin: 0; font: 14px/1.45 system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: var(--bg); color: var(--text); }}
    header {{ position: sticky; top: 0; z-index: 2; padding: 14px 20px; background: rgba(247,247,244,.96); border-bottom: 1px solid var(--line); backdrop-filter: blur(8px); }}
    h1 {{ margin: 0 0 8px; font-size: 20px; }}
    .bar {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    button, select {{ border: 1px solid var(--line); background: var(--panel); color: var(--text); padding: 7px 10px; border-radius: 6px; font: inherit; }}
    button {{ cursor: pointer; }}
    button.keep {{ border-color: #9fd8bd; }}
    button.reject {{ border-color: #efb4ad; }}
    button.review {{ border-color: #e6cb8e; }}
    button.active.keep {{ background: #dff5e9; color: var(--keep); }}
    button.active.reject {{ background: #fee4e2; color: var(--reject); }}
    button.active.review {{ background: #fff2c7; color: var(--review); }}
    main {{ padding: 16px 20px 40px; }}
    .item {{ display: grid; grid-template-columns: 88px minmax(280px, 1fr) 250px; gap: 14px; padding: 12px; margin-bottom: 10px; border: 1px solid var(--line); background: var(--panel); border-radius: 8px; }}
    .idx {{ color: var(--muted); font-variant-numeric: tabular-nums; }}
    .text {{ font-size: 16px; line-height: 1.55; }}
    .meta {{ color: var(--muted); font-size: 12px; margin-top: 6px; }}
    audio {{ width: 100%; height: 34px; }}
    textarea {{ width: 100%; min-height: 38px; resize: vertical; box-sizing: border-box; border: 1px solid var(--line); border-radius: 6px; padding: 6px; font: inherit; }}
    .controls {{ display: grid; gap: 8px; }}
    .choice {{ display: flex; gap: 6px; }}
    .choice button {{ flex: 1; }}
    .hidden {{ display: none; }}
    .stats {{ color: var(--muted); }}
    @media (max-width: 900px) {{ .item {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
<header>
  <h1>{escaped_title}</h1>
  <div class="bar">
    <span class="stats" id="stats"></span>
    <select id="filter">
      <option value="all">all</option>
      <option value="unlabeled">unlabeled</option>
      <option value="keep">keep</option>
      <option value="reject">reject</option>
      <option value="review">review</option>
    </select>
    <button id="export">export labels</button>
    <button id="copy">copy JSONL</button>
    <button id="clear">clear labels</button>
  </div>
</header>
<main id="list"></main>
<script>
const rows = {payload};
const key = "audio-review:" + location.pathname;
let labels = JSON.parse(localStorage.getItem(key) || "{{}}");

function save() {{
  localStorage.setItem(key, JSON.stringify(labels));
}}

function setLabel(id, value) {{
  labels[id] = labels[id] || {{}};
  labels[id].decision = value;
  save();
  render();
}}

function setNote(id, value) {{
  labels[id] = labels[id] || {{}};
  labels[id].note = value;
  save();
}}

function labelOf(id) {{
  return (labels[id] && labels[id].decision) || "";
}}

function render() {{
  const filter = document.getElementById("filter").value;
  const list = document.getElementById("list");
  list.innerHTML = "";
  let shown = 0;
  let counts = {{keep:0, reject:0, review:0, unlabeled:0}};
  for (const row of rows) {{
    const label = labelOf(row.id);
    if (label) counts[label]++; else counts.unlabeled++;
    if (filter !== "all" && (filter === "unlabeled" ? label : label !== filter)) continue;
    shown++;
    const note = (labels[row.id] && labels[row.id].note) || "";
    const div = document.createElement("section");
    div.className = "item";
    div.innerHTML = `
      <div class="idx"><strong>${{shown}}</strong><br>${{row.id}}</div>
      <div>
        <audio controls preload="none" src="${{row.audio}}"></audio>
        <div class="text">${{escapeHtml(row.text)}}</div>
        <div class="meta">
          ${{escapeHtml(row.video_id)}} · ${{row.duration}}s · rms ${{row.rms_dbfs}} dBFS · silence ${{row.silence_ratio}} · <a href="${{row.source_url}}" target="_blank" rel="noreferrer">source</a><br>
          ${{escapeHtml(row.title)}}
        </div>
      </div>
      <div class="controls">
        <div class="choice">
          <button class="keep ${{label === "keep" ? "active" : ""}}" data-label="keep">keep</button>
          <button class="reject ${{label === "reject" ? "active" : ""}}" data-label="reject">reject</button>
          <button class="review ${{label === "review" ? "active" : ""}}" data-label="review">review</button>
        </div>
        <textarea placeholder="note">${{escapeHtml(note)}}</textarea>
      </div>`;
    div.querySelectorAll("button[data-label]").forEach(btn => btn.addEventListener("click", () => setLabel(row.id, btn.dataset.label)));
    div.querySelector("textarea").addEventListener("input", e => setNote(row.id, e.target.value));
    list.appendChild(div);
  }}
  document.getElementById("stats").textContent = `${{rows.length}} rows · shown ${{shown}} · keep ${{counts.keep}} · reject ${{counts.reject}} · review ${{counts.review}} · unlabeled ${{counts.unlabeled}}`;
}}

function exportJsonl() {{
  return rows.map(row => JSON.stringify({{id: row.id, video_id: row.video_id, duration_sec: row.duration, text: row.text, audio_filepath: row.audio, ...(labels[row.id] || {{}})}})).join("\\n") + "\\n";
}}

function escapeHtml(s) {{
  return String(s || "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[c]));
}}

document.getElementById("filter").addEventListener("change", render);
document.getElementById("export").addEventListener("click", () => {{
  const blob = new Blob([exportJsonl()], {{type: "application/jsonl"}});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "review_labels.jsonl";
  a.click();
  URL.revokeObjectURL(a.href);
}});
document.getElementById("copy").addEventListener("click", async () => {{
  await navigator.clipboard.writeText(exportJsonl());
}});
document.getElementById("clear").addEventListener("click", () => {{
  if (confirm("Clear all labels for this page?")) {{
    labels = {{}};
    save();
    render();
  }}
}});
render();
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--qc", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--title", default="Audio Review")
    args = parser.parse_args()

    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = build_rows(Path(args.manifest), Path(args.qc), output)
    output.write_text(render(rows, args.title), encoding="utf-8")
    print(f"wrote rows={len(rows)} out={output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
