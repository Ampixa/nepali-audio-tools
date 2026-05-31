#!/usr/bin/env python3
"""Build a local HTML dashboard for exact Bible Brain timed chunks."""

from __future__ import annotations

import argparse
import csv
import html
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def rel(path: str | Path, base: Path) -> str:
    value = Path(path).expanduser()
    try:
        return value.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return value.as_posix()


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def load_timing(path: Path) -> list[dict[str, Any]]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return rows if isinstance(rows, list) else []


def find_original(sample_root: Path, source_audio: str, book_id: str, chapter: str) -> Path | None:
    stem = Path(source_audio).parent.parent.name if source_audio else ""
    candidates = []
    if stem:
        candidates.extend(sample_root.glob(f"original/**/{stem}.mp3"))
        candidates.extend(sample_root.glob(f"original/**/{stem}.wav"))
    if book_id and chapter:
        candidates.extend(sample_root.glob(f"original/**/{book_id}/B*_{book_id}_{int(chapter):03d}.*"))
    return candidates[0] if candidates else None


def render_dashboard(rows: list[dict[str, str]], sample_root: Path, title: str) -> str:
    groups: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[(row.get("bible_id", ""), row.get("book_id", ""), row.get("chapter", ""))].append(row)

    group_html: list[str] = []
    for index, (key, chapter_rows) in enumerate(sorted(groups.items()), 1):
        bible_id, book_id, chapter = key
        chapter_rows.sort(key=lambda row: (float(row.get("start") or 0), row.get("verse", "")))
        first = chapter_rows[0]
        timing_path = Path(first.get("timing_source", ""))
        timing_rows = load_timing(timing_path) if timing_path.exists() else []
        original = find_original(sample_root, first.get("source_audio", ""), book_id, chapter)
        timing_preview = html.escape(json.dumps(timing_rows[:8], ensure_ascii=False, indent=2))

        original_html = ""
        if original:
            original_html = f"""
          <div class="chapter-audio">
            <div>
              <strong>Original chapter</strong>
              <span>{html.escape(book_id)} {html.escape(chapter)}</span>
            </div>
            <audio controls preload="none" src="{html.escape(rel(original, sample_root))}"></audio>
          </div>"""

        cards: list[str] = []
        for row_number, row in enumerate(chapter_rows, 1):
            audio = row.get("audio_filepath", "")
            text = row.get("text", "")
            cards.append(
                f"""
          <article class="verse-card">
            <div class="verse-meta">
              <strong>Verse {html.escape(row.get("verse", ""))}</strong>
              <span>{html.escape(row.get("start", ""))}s - {html.escape(row.get("end", ""))}s</span>
              <span>{html.escape(row.get("duration", ""))}s</span>
            </div>
            <audio controls preload="none" src="{html.escape(rel(audio, sample_root))}"></audio>
            <p>{html.escape(text)}</p>
          </article>"""
            )

        group_html.append(
            f"""
      <section class="chapter" id="chapter-{index}">
        <div class="chapter-head">
          <div>
            <h2>{html.escape(bible_id)} {html.escape(book_id)} {html.escape(chapter)}</h2>
            <p>{len(chapter_rows)} exact verse chunks from Bible Brain timestamps</p>
          </div>
          <a href="{html.escape(rel(timing_path, sample_root))}">Open timestamp JSON</a>
        </div>
        {original_html}
        <details>
          <summary>Timestamp JSON preview</summary>
          <pre>{timing_preview}</pre>
        </details>
        <div class="verse-grid">
          {''.join(cards)}
        </div>
      </section>"""
        )

    total_duration = sum(float(row.get("duration") or 0) for row in rows)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
  :root {{
    color-scheme: light;
    font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: #f6f7f7;
    color: #1c2327;
  }}
  body {{ margin: 0; }}
  header {{
    position: sticky;
    top: 0;
    z-index: 3;
    background: #ffffff;
    border-bottom: 1px solid #d8dddc;
    padding: 18px 24px;
  }}
  h1 {{ margin: 0 0 8px; font-size: 23px; line-height: 1.2; letter-spacing: 0; }}
  .summary {{ display: flex; flex-wrap: wrap; gap: 10px; color: #536064; font-size: 13px; }}
  .summary span {{ border: 1px solid #d8dddc; border-radius: 6px; padding: 4px 8px; background: #fafafa; }}
  main {{ max-width: 1220px; margin: 0 auto; padding: 18px 18px 38px; }}
  .chapter {{
    background: #ffffff;
    border: 1px solid #d8dddc;
    border-radius: 8px;
    margin: 0 0 16px;
    padding: 16px;
  }}
  .chapter-head {{ display: flex; justify-content: space-between; gap: 12px; align-items: start; margin-bottom: 12px; }}
  .chapter-head h2 {{ margin: 0 0 4px; font-size: 18px; letter-spacing: 0; }}
  .chapter-head p {{ margin: 0; color: #536064; font-size: 13px; }}
  a {{ color: #175f6a; }}
  .chapter-audio {{ display: grid; grid-template-columns: minmax(170px, 230px) 1fr; gap: 12px; align-items: center; margin: 12px 0; }}
  .chapter-audio span {{ display: block; color: #536064; font-size: 13px; margin-top: 3px; }}
  audio {{ width: 100%; height: 38px; }}
  details {{ border: 1px solid #e1e5e4; border-radius: 8px; padding: 10px 12px; margin: 12px 0; background: #fbfbfa; }}
  summary {{ cursor: pointer; font-weight: 650; }}
  pre {{ overflow: auto; white-space: pre-wrap; margin: 10px 0 0; font-size: 12px; line-height: 1.45; }}
  .verse-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 10px; }}
  .verse-card {{ border: 1px solid #e1e5e4; border-radius: 8px; padding: 10px; background: #ffffff; }}
  .verse-meta {{ display: grid; grid-template-columns: 86px 1fr 64px; gap: 8px; color: #536064; font-size: 12px; margin-bottom: 8px; align-items: center; }}
  .verse-meta strong {{ color: #1c2327; font-size: 13px; }}
  .verse-card p {{ margin: 8px 0 0; line-height: 1.55; font-size: 14px; }}
  @media (max-width: 640px) {{
    header {{ padding: 16px; }}
    main {{ padding: 12px; }}
    .chapter {{ padding: 12px; }}
    .chapter-head {{ display: block; }}
    .chapter-head a {{ display: inline-block; margin-top: 8px; }}
    .chapter-audio {{ grid-template-columns: 1fr; }}
    .verse-grid {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<header>
  <h1>{html.escape(title)}</h1>
  <div class="summary">
    <span>{len(groups)} chapters</span>
    <span>{len(rows)} verse chunks</span>
    <span>{total_duration / 60:.1f} minutes of chunk audio</span>
    <span>Mini-BS-RoFormer V2 + DeepFilterNet3</span>
  </div>
</header>
<main>
  {''.join(group_html)}
</main>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--sample-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--title", default="Timed Bible Audio Sample Dashboard")
    args = parser.parse_args()

    sample_root = args.sample_root.expanduser().resolve()
    rows = load_rows(args.manifest.expanduser().resolve())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_dashboard(rows, sample_root, args.title), encoding="utf-8")


if __name__ == "__main__":
    main()
