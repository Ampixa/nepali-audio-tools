#!/usr/bin/env python3
"""Build a local listening review pack for OpenSLR 43 Nepali TTS."""

from __future__ import annotations

import argparse
import csv
import html
import json
import random
import shutil
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
PACK = CATALOG / "openslr43_tts_audit_20260613" / "listening_review_pack_20260614"
DEFAULT_OPENSLR43 = CATALOG / "openslr43_tts_audit_20260613" / "summary.json"
DEFAULT_OUT_SUMMARY = PACK / "review_pack_summary.json"
DEFAULT_OUT_SHEET = PACK / "review_sheet.tsv"
DEFAULT_OUT_HTML = PACK / "review.html"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_SAMPLE_ROWS = 80


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_line_index(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    by_text: dict[str, list[str]] = defaultdict(list)
    with path.open("r", encoding="utf-8", newline="") as f:
        for line_no, parts in enumerate(csv.reader(f, delimiter="\t"), 1):
            if len(parts) < 2:
                continue
            row = {
                "id": parts[0],
                "text": parts[1],
                "source_line": line_no,
            }
            rows.append(row)
            by_text[parts[1]].append(parts[0])
    for row in rows:
        row["text_duplicate_count"] = len(by_text[row["text"]])
    return rows


def choose_rows(rows: list[dict[str, Any]], sample_rows: int, seed: int) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    selected: dict[str, dict[str, Any]] = {}
    duplicate_rows = [row for row in rows if int(row["text_duplicate_count"]) > 1]
    for row in sorted(duplicate_rows, key=lambda item: (-int(item["text_duplicate_count"]), item["id"])):
        if len(selected) >= sample_rows // 2:
            break
        selected[row["id"]] = {**row, "sample_bucket": "duplicate_text"}
    remaining = [row for row in rows if row["id"] not in selected]
    rng.shuffle(remaining)
    for row in remaining:
        if len(selected) >= min(sample_rows, len(rows)):
            break
        selected[row["id"]] = {**row, "sample_bucket": "random_fill"}
    return list(selected.values())


def scp_from_k2(host: str, password: str, remote: str, local: Path) -> None:
    local.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "sshpass",
        "-p",
        password,
        "scp",
        "-q",
        "-o",
        "PubkeyAuthentication=no",
        "-o",
        "PreferredAuthentications=password",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        f"{host}:{remote}",
        str(local),
    ]
    subprocess.run(cmd, check=True)


def write_sheet(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "review_index",
        "id",
        "sample_bucket",
        "text_duplicate_count",
        "text",
        "remote_audio_path",
        "local_audio_file",
        "label_audio_clean",
        "label_text_match",
        "label_single_speaker",
        "label_speaker_suitable_tts",
        "notes",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def render_html(rows: list[dict[str, Any]], out_html: Path) -> str:
    payload = []
    for row in rows:
        rel_audio = Path(row["local_audio_file"]).relative_to(out_html.parent)
        payload.append({**row, "audio_src": str(rel_audio)})
    rows_json = json.dumps(payload, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>OpenSLR 43 Nepali TTS Review</title>
<style>
body {{ margin: 0; font-family: system-ui, sans-serif; background: #f6f7f9; color: #111827; }}
header {{ display: flex; justify-content: space-between; gap: 16px; padding: 14px 18px; background: #ffffff; border-bottom: 1px solid #d7dce2; }}
main {{ display: grid; grid-template-columns: 320px 1fr; min-height: calc(100vh - 62px); }}
aside {{ border-right: 1px solid #d7dce2; background: #ffffff; overflow: auto; }}
button, select {{ font: inherit; }}
.row {{ display: block; width: 100%; text-align: left; border: 0; border-bottom: 1px solid #edf0f3; background: #fff; padding: 10px 12px; cursor: pointer; }}
.row.active {{ background: #e8f1ff; }}
.row small {{ display: block; color: #5b6472; margin-top: 4px; }}
.panel {{ max-width: 980px; padding: 24px; }}
.meta {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }}
.metric {{ background: #fff; border: 1px solid #d7dce2; border-radius: 6px; padding: 10px; }}
.metric b {{ display: block; font-size: 12px; color: #5b6472; margin-bottom: 4px; }}
audio {{ width: 100%; margin: 18px 0; }}
.text {{ background: #fff; border: 1px solid #d7dce2; border-radius: 6px; padding: 14px; font-size: 20px; line-height: 1.6; }}
.labels {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-top: 16px; }}
.card {{ background: #fff; border: 1px solid #d7dce2; border-radius: 6px; padding: 10px; }}
.seg {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 8px; }}
.seg button {{ border: 1px solid #c6ccd5; background: #fff; border-radius: 5px; padding: 7px 4px; cursor: pointer; }}
.seg button.selected {{ background: #0f766e; color: #fff; border-color: #0f766e; }}
textarea {{ width: 100%; min-height: 90px; margin-top: 14px; box-sizing: border-box; border: 1px solid #c6ccd5; border-radius: 6px; padding: 10px; }}
@media (max-width: 860px) {{ main {{ display: block; }} aside {{ max-height: 260px; }} .meta, .labels {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<header>
  <div><strong>OpenSLR 43 Nepali TTS Review</strong><div id="stats"></div></div>
  <button id="export">Export TSV</button>
</header>
<main>
<aside id="list"></aside>
<section class="panel" id="panel"></section>
</main>
<script>
const rows = {rows_json};
const key = "openslr43_tts_review_20260614";
let labels = JSON.parse(localStorage.getItem(key) || "{{}}");
let active = rows[0]?.id || "";
function save() {{ localStorage.setItem(key, JSON.stringify(labels)); }}
function merged(row) {{ return {{...row, ...(labels[row.id] || {{}})}}; }}
function state(v) {{
  v = String(v || "").toLowerCase();
  if (["pass","yes","ok","keep"].includes(v)) return "pass";
  if (["fail","no","reject"].includes(v)) return "fail";
  if (["review","unsure"].includes(v)) return "review";
  return "";
}}
function decision(row) {{
  const states = ["label_audio_clean","label_text_match","label_single_speaker","label_speaker_suitable_tts"].map(f => state(row[f]));
  if (states.includes("fail")) return "reject";
  if (states.every(s => s === "pass")) return "keep";
  if (states.some(s => s === "review")) return "review";
  return "unlabeled";
}}
function esc(v) {{ return String(v ?? "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#039;"}}[c])); }}
function setLabel(id, field, value) {{ labels[id] = {{...(labels[id] || {{}}), [field]: value}}; save(); render(); }}
function renderList() {{
  document.getElementById("list").innerHTML = rows.map(r => {{
    const row = merged(r);
    return `<button class="row ${{row.id === active ? "active" : ""}}" onclick="active='${{esc(row.id)}}';render()"><b>${{esc(row.id)}} · ${{esc(decision(row))}}</b><small>${{esc(row.sample_bucket)}} · dup text ${{esc(row.text_duplicate_count)}}</small></button>`;
  }}).join("");
}}
function metric(k, v) {{ return `<div class="metric"><b>${{esc(k)}}</b>${{esc(v)}}</div>`; }}
function labelCard(row, field, title) {{
  const cur = state(row[field]);
  return `<div class="card"><b>${{esc(title)}}</b><div class="seg">${{["","pass","fail","review"].map(v => `<button class="${{cur===v ? "selected" : ""}}" onclick="setLabel('${{esc(row.id)}}','${{field}}','${{v}}')">${{v || "clear"}}</button>`).join("")}}</div></div>`;
}}
function renderPanel() {{
  const row = merged(rows.find(r => r.id === active) || rows[0]);
  document.getElementById("panel").innerHTML = `<div class="meta">${{metric("ID", row.id)}}${{metric("Bucket", row.sample_bucket)}}${{metric("Duplicate text", row.text_duplicate_count)}}${{metric("Decision", decision(row))}}</div><audio controls src="${{esc(row.audio_src)}}"></audio><div class="text">${{esc(row.text)}}</div><div class="labels">${{labelCard(row,"label_audio_clean","Audio clean")}}${{labelCard(row,"label_text_match","Text match")}}${{labelCard(row,"label_single_speaker","Single speaker")}}${{labelCard(row,"label_speaker_suitable_tts","TTS speaker")}}</div><textarea id="notes" placeholder="Notes">${{esc(row.notes || "")}}</textarea>`;
  document.getElementById("notes").addEventListener("input", e => {{ labels[row.id] = {{...(labels[row.id] || {{}}), notes: e.target.value}}; save(); }});
}}
function renderStats() {{
  const counts = rows.map(merged).reduce((acc, row) => {{ acc[decision(row)] = (acc[decision(row)] || 0) + 1; return acc; }}, {{}});
  document.getElementById("stats").textContent = `keep ${{counts.keep || 0}} · reject ${{counts.reject || 0}} · review ${{counts.review || 0}} · unlabeled ${{counts.unlabeled || 0}}`;
}}
function exportTsv() {{
  const fields = ["review_index","id","sample_bucket","text_duplicate_count","text","remote_audio_path","local_audio_file","label_audio_clean","label_text_match","label_single_speaker","label_speaker_suitable_tts","notes"];
  const out = [fields.join("\\t")];
  rows.map(merged).forEach((row, idx) => out.push(fields.map(f => String(f === "review_index" ? idx + 1 : row[f] || "").replace(/\\t|\\r?\\n/g, " ")).join("\\t")));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([out.join("\\n") + "\\n"], {{type: "text/tab-separated-values"}}));
  a.download = "openslr43_tts_review_20260614.labeled.tsv";
  a.click();
}}
document.getElementById("export").addEventListener("click", exportTsv);
function render() {{ renderList(); renderPanel(); renderStats(); }}
render();
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--openslr43", type=Path, default=DEFAULT_OPENSLR43)
    parser.add_argument("--sample-rows", type=int, default=DEFAULT_SAMPLE_ROWS)
    parser.add_argument("--seed", type=int, default=20260614)
    parser.add_argument("--out-summary", type=Path, default=DEFAULT_OUT_SUMMARY)
    parser.add_argument("--out-sheet", type=Path, default=DEFAULT_OUT_SHEET)
    parser.add_argument("--out-html", type=Path, default=DEFAULT_OUT_HTML)
    args = parser.parse_args()

    openslr_summary = read_json(args.openslr43)
    row = openslr_summary["rows"][0]
    k2_summary = read_json(Path(openslr_summary["source_k2_summary"]))
    local_line_index = Path(row["local_line_index"])
    remote_manifest = k2_summary["manifest_path"]
    remote_wav_dir = remote_manifest.replace("/extracted_meta/ne_np_female/line_index.tsv", "/extracted/ne_np_female/wavs")
    rows = choose_rows(read_line_index(local_line_index), args.sample_rows, args.seed)
    audio_dir = args.out_summary.parent / "audio"
    if audio_dir.exists():
        shutil.rmtree(audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)

    out_rows = []
    missing = []
    for index, item in enumerate(rows, 1):
        remote_audio = f"{remote_wav_dir}/{item['id']}.wav"
        local_audio = audio_dir / f"{item['id']}.wav"
        try:
            scp_from_k2(args.host, args.password, remote_audio, local_audio)
        except subprocess.CalledProcessError:
            missing.append(remote_audio)
        out_rows.append(
            {
                "review_index": index,
                **item,
                "remote_audio_path": remote_audio,
                "local_audio_file": str(local_audio),
                "label_audio_clean": "",
                "label_text_match": "",
                "label_single_speaker": "",
                "label_speaker_suitable_tts": "",
                "notes": "",
            }
        )

    write_sheet(args.out_sheet, out_rows)
    args.out_html.write_text(render_html(out_rows, args.out_html), encoding="utf-8")
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_human_review" if not missing else "missing_audio",
        "source": "OpenSLR_43_high_quality_nepali_tts",
        "review_rows": len(out_rows),
        "duplicate_text_sample_rows": sum(1 for row in out_rows if row["sample_bucket"] == "duplicate_text"),
        "random_sample_rows": sum(1 for row in out_rows if row["sample_bucket"] == "random_fill"),
        "copied_audio_files": len(out_rows) - len(missing),
        "missing_audio_files": len(missing),
        "missing_audio_sample": missing[:10],
        "review_sheet": str(args.out_sheet),
        "review_html": str(args.out_html),
        "audio_dir": str(audio_dir),
        "counted_clean_hours": 0.0,
        "counting_rule": "Listening pack supports review only; OpenSLR 43 remains 0 counted clean hours until labels, license compatibility, and final packaging pass.",
    }
    args.out_summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if missing:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
