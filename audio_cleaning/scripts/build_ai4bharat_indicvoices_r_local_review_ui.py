#!/usr/bin/env python3
"""Build a local HTML review UI for the IndicVoices-R listening pack."""

from __future__ import annotations

import argparse
import csv
import html
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "catalog" / "k2_ai4bharat_indicvoices_r_listening_review_pack_20260614"
DEFAULT_REVIEW_SHEET = PACK / "review_sheet.local_audio.tsv"
DEFAULT_OUT_HTML = PACK / "review.html"
DEFAULT_OUT_JSON = PACK / "review_ui_summary.json"


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def rel(path: str, base: Path) -> str:
    try:
        return Path(path).resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return path


def render(rows: list[dict[str, Any]], title: str) -> str:
    payload = json.dumps(rows, ensure_ascii=False)
    escaped_title = html.escape(title)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escaped_title}</title>
  <style>
    :root {{ --bg:#f6f5f1; --panel:#fff; --line:#d7d3ca; --text:#1f2528; --muted:#687175; --ok:#146c43; --bad:#b42318; --warn:#8a5a00; }}
    body {{ margin:0; font:14px/1.45 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; color:var(--text); background:var(--bg); }}
    header {{ position:sticky; top:0; z-index:2; padding:12px 18px; border-bottom:1px solid var(--line); background:rgba(246,245,241,.96); backdrop-filter:blur(8px); }}
    h1 {{ margin:0 0 8px; font-size:20px; }}
    .bar {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; }}
    button, select {{ border:1px solid var(--line); background:var(--panel); color:var(--text); border-radius:6px; padding:7px 10px; font:inherit; }}
    button {{ cursor:pointer; }}
    main {{ padding:14px 18px 40px; }}
    .item {{ display:grid; grid-template-columns:76px minmax(260px,1fr) 330px; gap:12px; padding:12px; margin-bottom:10px; border:1px solid var(--line); border-radius:8px; background:var(--panel); }}
    .idx {{ color:var(--muted); font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }}
    audio {{ width:100%; height:34px; }}
    .text {{ margin-top:8px; font-size:17px; line-height:1.55; }}
    .verbatim {{ margin-top:6px; color:var(--muted); }}
    .meta {{ margin-top:7px; color:var(--muted); font-size:12px; }}
    .controls {{ display:grid; gap:8px; }}
    .group {{ display:grid; grid-template-columns:120px repeat(3,1fr); gap:6px; align-items:center; }}
    .choice {{ display:contents; }}
    .label {{ color:var(--muted); font-size:12px; }}
    button.active.pass {{ background:#dcf5e7; color:var(--ok); border-color:#9bd7b7; }}
    button.active.fail {{ background:#fee4e2; color:var(--bad); border-color:#efb4ad; }}
    button.active.review {{ background:#fff1c2; color:var(--warn); border-color:#e2c673; }}
    textarea {{ width:100%; min-height:44px; box-sizing:border-box; border:1px solid var(--line); border-radius:6px; padding:6px; font:inherit; }}
    .hidden {{ display:none; }}
    .stats {{ color:var(--muted); }}
    @media (max-width:980px) {{ .item {{ grid-template-columns:1fr; }} .group {{ grid-template-columns:1fr repeat(3,1fr); }} }}
  </style>
</head>
<body>
<header>
  <h1>{escaped_title}</h1>
  <div class="bar">
    <span class="stats" id="stats"></span>
    <select id="filter"><option value="all">all</option><option value="unlabeled">unlabeled</option><option value="complete">complete</option><option value="needs_review">needs review</option><option value="reject">reject</option></select>
    <button id="export">export JSONL</button>
    <button id="copy">copy JSONL</button>
    <button id="clear">clear local labels</button>
  </div>
</header>
<main id="list"></main>
<script>
const rows = {payload};
const labelKeys = ["label_audio_clean","label_text_match","label_single_speaker","label_speaker_suitable_tts"];
const key = "indicvoices-review:" + location.pathname;
let labels = JSON.parse(localStorage.getItem(key) || "{{}}");
function save() {{ localStorage.setItem(key, JSON.stringify(labels)); }}
function state(row) {{
  const item = labels[row.id] || {{}};
  const vals = labelKeys.map(k => item[k] || "");
  if (vals.some(v => v === "fail")) return "reject";
  if (vals.some(v => v === "review")) return "needs_review";
  if (vals.every(v => v === "pass")) return "complete";
  return "unlabeled";
}}
function setLabel(id, k, v) {{ labels[id] = labels[id] || {{}}; labels[id][k] = v; save(); render(); }}
function setNote(id, v) {{ labels[id] = labels[id] || {{}}; labels[id].notes = v; save(); }}
function btn(id, k, v, text) {{
  const active = ((labels[id] || {{}})[k] || "") === v ? " active " + v : "";
  return `<button class="${{active}}" data-id="${{id}}" data-key="${{k}}" data-val="${{v}}">${{text}}</button>`;
}}
function render() {{
  const filter = document.getElementById("filter").value;
  const list = document.getElementById("list");
  list.innerHTML = "";
  const counts = {{unlabeled:0, complete:0, needs_review:0, reject:0}};
  let shown = 0;
  for (const row of rows) {{
    const s = state(row); counts[s]++;
    if (filter !== "all" && s !== filter) continue;
    shown++;
    const item = labels[row.id] || {{}};
    const div = document.createElement("section");
    div.className = "item";
    div.innerHTML = `
      <div class="idx"><strong>${{row.review_index}}</strong><br>${{escapeHtml(row.review_bucket)}}<br>${{escapeHtml(row.id)}}</div>
      <div>
        <audio controls preload="none" src="${{row.audio_file}}"></audio>
        <div class="text">${{escapeHtml(row.text)}}</div>
        <div class="verbatim">${{escapeHtml(row.verbatim)}}</div>
        <div class="meta">${{escapeHtml(row.split)}} · ${{escapeHtml(row.scenario)}} · ${{escapeHtml(row.gender)}} · ${{escapeHtml(row.age_group)}} · ${{row.duration}}s · SNR ${{row.snr}} · CER ${{row.cer}}<br>${{escapeHtml(row.speaker_id)}}</div>
      </div>
      <div class="controls">
        <button data-pass-row="${{row.id}}">pass row</button>
        ${{choice(row.id, "label_audio_clean", "audio clean")}}
        ${{choice(row.id, "label_text_match", "text match")}}
        ${{choice(row.id, "label_single_speaker", "single speaker")}}
        ${{choice(row.id, "label_speaker_suitable_tts", "TTS suitable")}}
        <textarea placeholder="notes">${{escapeHtml(item.notes || "")}}</textarea>
      </div>`;
    div.querySelectorAll("button[data-id]").forEach(b => b.addEventListener("click", () => setLabel(b.dataset.id, b.dataset.key, b.dataset.val)));
    div.querySelector("button[data-pass-row]").addEventListener("click", b => markRowPass(b.target.dataset.passRow));
    div.querySelector("textarea").addEventListener("input", e => setNote(row.id, e.target.value));
    list.appendChild(div);
  }}
  document.getElementById("stats").textContent = `${{rows.length}} rows · shown ${{shown}} · complete ${{counts.complete}} · review ${{counts.needs_review}} · reject ${{counts.reject}} · unlabeled ${{counts.unlabeled}}`;
}}
function markRowPass(id) {{
  labels[id] = labels[id] || {{}};
  for (const k of labelKeys) labels[id][k] = "pass";
  save();
  render();
}}
function choice(id, k, label) {{ return `<div class="group"><div class="label">${{label}}</div>${{btn(id,k,"pass","pass")}}${{btn(id,k,"fail","fail")}}${{btn(id,k,"review","review")}}</div>`; }}
function exportJsonl() {{ return rows.map(r => JSON.stringify({{id:r.id, review_index:r.review_index, ...(labels[r.id] || {{}})}})).join("\\n") + "\\n"; }}
function escapeHtml(s) {{ return String(s || "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[c])); }}
document.getElementById("filter").addEventListener("change", render);
document.getElementById("export").addEventListener("click", () => {{ const blob = new Blob([exportJsonl()], {{type:"application/jsonl"}}); const a=document.createElement("a"); a.href=URL.createObjectURL(blob); a.download="indicvoices_review_labels.jsonl"; a.click(); URL.revokeObjectURL(a.href); }});
document.getElementById("copy").addEventListener("click", async () => navigator.clipboard.writeText(exportJsonl()));
document.getElementById("clear").addEventListener("click", () => {{ if (confirm("Clear local labels?")) {{ labels={{}}; save(); render(); }} }});
render();
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-sheet", type=Path, default=DEFAULT_REVIEW_SHEET)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    rows = read_rows(args.review_sheet)
    base = args.out_html.parent
    payload = []
    missing_audio = 0
    for row in rows:
        audio_path = Path(row["audio_file"])
        if not audio_path.exists():
            missing_audio += 1
        item = {
            "review_index": row.get("review_index", ""),
            "review_bucket": row.get("review_bucket", ""),
            "id": row.get("id", ""),
            "split": row.get("split", ""),
            "scenario": row.get("scenario", ""),
            "speaker_id": row.get("speaker_id", ""),
            "gender": row.get("gender", ""),
            "age_group": row.get("age_group", ""),
            "duration": row.get("duration", ""),
            "snr": row.get("snr", ""),
            "cer": row.get("cer", ""),
            "audio_file": rel(row.get("audio_file", ""), base),
            "text": row.get("text", ""),
            "verbatim": row.get("verbatim", ""),
        }
        payload.append(item)
    args.out_html.write_text(render(payload, "IndicVoices-R Nepali Review"), encoding="utf-8")
    summary = {
        "status": "ready" if missing_audio == 0 else "missing_audio",
        "review_sheet": str(args.review_sheet),
        "html": str(args.out_html),
        "rows": len(payload),
        "missing_audio_files": missing_audio,
        "counted_clean_hours": 0.0,
        "counting_rule": "Review UI supports human labels only. It does not promote IndicVoices-R hours without exported labels and final acceptance.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
