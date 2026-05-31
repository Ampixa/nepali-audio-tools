#!/usr/bin/env python3
"""Build a local audio review dashboard for a Piper-style dataset manifest."""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import random
from collections import Counter, defaultdict
from pathlib import Path


CHRIST_REFERENCE_TERMS = (
    "ख्रिस्त",
    "ख्रीस्त",
    "क्रिस्त",
    "ये़सु",
    "येसु",
    "येशु",
    "ईसु",
)


def rel(path: str | Path, base: Path) -> str:
    value = Path(path).expanduser()
    return Path(os.path.relpath(value.resolve(), base.resolve())).as_posix()


def load_manifest(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def has_blocked_reference(text: str, terms: tuple[str, ...]) -> bool:
    lowered = text.casefold()
    return any(term.casefold() in lowered for term in terms)


def choose_samples(
    rows: list[dict[str, str]],
    max_samples: int,
    seed: int,
    avoid_terms: tuple[str, ...],
    samples_per_speaker: int,
) -> tuple[list[dict[str, str]], int]:
    candidates = [row for row in rows if not has_blocked_reference(row.get("text", ""), avoid_terms)]
    rng = random.Random(seed)

    if samples_per_speaker > 0:
        selected: list[dict[str, str]] = []
        speaker_counts = Counter(row.get("speaker_id") or "unknown" for row in candidates)
        for speaker, _ in sorted(speaker_counts.items(), key=lambda item: (-item[1], item[0])):
            speaker_rows = [row for row in candidates if (row.get("speaker_id") or "unknown") == speaker]
            selected.extend(choose_from_pool(speaker_rows, samples_per_speaker, rng))
        selected.sort(
            key=lambda row: (
                row.get("speaker_id", ""),
                row.get("book_id", ""),
                int(row.get("chapter") or 0),
                int(row.get("verse") or 0),
                row.get("audio_path", ""),
            )
        )
        return selected, len(candidates)

    return choose_from_pool(candidates, max_samples, rng), len(candidates)


def choose_from_pool(rows: list[dict[str, str]], max_samples: int, rng: random.Random) -> list[dict[str, str]]:
    if len(rows) <= max_samples:
        return sorted(
            rows,
            key=lambda row: (
                row.get("book_id", ""),
                int(row.get("chapter") or 0),
                int(row.get("verse") or 0),
                row.get("audio_path", ""),
            ),
        )

    def bucket(row: dict[str, str]) -> str:
        duration = float(row.get("duration_sec") or 0)
        if duration < 5:
            return "short"
        if duration <= 10:
            return "medium"
        return "long"

    by_bucket: dict[str, list[dict[str, str]]] = {"short": [], "medium": [], "long": []}
    for row in rows:
        by_bucket[bucket(row)].append(row)

    selected: list[dict[str, str]] = []
    per_bucket = max(1, max_samples // 3)
    for name in ("short", "medium", "long"):
        bucket_rows = by_bucket[name]
        rng.shuffle(bucket_rows)
        selected.extend(bucket_rows[:per_bucket])

    if len(selected) < max_samples:
        selected_ids = {row.get("audio_path", "") for row in selected}
        remaining = [row for row in rows if row.get("audio_path", "") not in selected_ids]
        rng.shuffle(remaining)
        selected.extend(remaining[: max_samples - len(selected)])

    selected = selected[:max_samples]
    selected.sort(
        key=lambda row: (
            row.get("book_id", ""),
            int(row.get("chapter") or 0),
            int(row.get("verse") or 0),
            row.get("audio_path", ""),
        )
    )
    return selected


def speaker_summary(rows: list[dict[str, str]]) -> list[tuple[str, int, float]]:
    totals: dict[str, list[float]] = {}
    for row in rows:
        speaker = row.get("speaker_id") or "unknown"
        totals.setdefault(speaker, [0.0, 0.0])
        totals[speaker][0] += 1
        totals[speaker][1] += float(row.get("duration_sec") or 0)
    return sorted((speaker, int(count), seconds / 3600) for speaker, (count, seconds) in totals.items())


def render(rows: list[dict[str, str]], all_rows: list[dict[str, str]], candidate_count: int, out: Path, title: str) -> str:
    stats = speaker_summary(all_rows)
    total_hours = sum(float(row.get("duration_sec") or 0) for row in all_rows) / 3600
    cards_by_speaker: dict[str, list[str]] = defaultdict(list)
    for index, row in enumerate(rows, 1):
        speaker = row.get("speaker_id") or "unknown"
        audio_path = row.get("audio_path", "")
        book = row.get("book_id", "")
        chapter = row.get("chapter", "")
        verse = row.get("verse", "")
        duration = float(row.get("duration_sec") or 0)
        phones = row.get("phones", "")
        phone_preview = phones if len(phones) <= 260 else f"{phones[:260]}..."
        cards_by_speaker[speaker].append(
            f"""
      <article class="sample-card" data-book="{html.escape(book)}" data-duration="{duration:.3f}">
        <div class="sample-head">
          <div>
            <strong>{index:02d}. {html.escape(book)} {html.escape(chapter)}:{html.escape(verse)}</strong>
            <span>{duration:.2f}s · {html.escape(row.get("speaker_id", ""))}</span>
          </div>
          <code>{html.escape(Path(audio_path).stem)}</code>
        </div>
        <audio controls preload="none" src="{html.escape(rel(audio_path, out.parent))}"></audio>
        <p>{html.escape(row.get("text", ""))}</p>
        <details>
          <summary>Phones</summary>
          <p class="phones">{html.escape(phone_preview)}</p>
        </details>
      </article>"""
        )

    sections: list[str] = []
    for speaker, count, hours in stats:
        speaker_cards = cards_by_speaker.get(speaker, [])
        if not speaker_cards:
            continue
        sections.append(
            f"""
  <section class="speaker-section">
    <h2>{html.escape(speaker)} <span>{count:,} utt · {hours:.2f}h</span></h2>
    <div class="grid">
      {''.join(speaker_cards)}
    </div>
  </section>"""
        )

    stats_html = "".join(
        f"<span><strong>{html.escape(speaker)}</strong> {count:,} utt · {hours:.2f}h</span>"
        for speaker, count, hours in stats
    )
    embedded = html.escape(
        json.dumps(
            {
                "sample_count": len(rows),
                "candidate_count_without_christ_reference_terms": candidate_count,
                "total_count": len(all_rows),
                "total_hours": round(total_hours, 4),
            },
            ensure_ascii=False,
        )
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{
  color-scheme: light;
  --bg: #f5f6f2;
  --paper: #ffffff;
  --ink: #202523;
  --muted: #5c6661;
  --line: #d9ddd4;
  --accent: #236b58;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}}
header {{
  position: sticky;
  top: 0;
  z-index: 2;
  background: rgba(255,255,255,.96);
  border-bottom: 1px solid var(--line);
  padding: 16px 22px;
}}
h1 {{
  font-size: 22px;
  line-height: 1.2;
  margin: 0 0 8px;
  letter-spacing: 0;
}}
.summary {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  color: var(--muted);
  font-size: 13px;
}}
.summary span {{
  white-space: nowrap;
}}
main {{
  max-width: 1220px;
  margin: 0 auto;
  padding: 18px;
}}
.toolbar {{
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 14px;
}}
input {{
  width: min(460px, 100%);
  height: 40px;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 0 12px;
  font: inherit;
  background: white;
}}
h2 {{
  font-size: 17px;
  line-height: 1.25;
  letter-spacing: 0;
  margin: 22px 0 10px;
}}
h2 span {{
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
}}
.grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(350px, 1fr));
  gap: 12px;
}}
.sample-card {{
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px;
}}
.sample-head {{
  display: grid;
  grid-template-columns: 1fr;
  gap: 5px;
  margin-bottom: 8px;
}}
.sample-head strong {{
  display: block;
  font-size: 14px;
}}
.sample-head span, code {{
  color: var(--muted);
  font-size: 12px;
}}
code {{
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
audio {{
  width: 100%;
  height: 38px;
}}
p {{
  font-size: 14px;
  line-height: 1.55;
  margin: 8px 0 0;
}}
details {{
  margin-top: 8px;
  color: var(--muted);
  font-size: 12px;
}}
summary {{
  cursor: pointer;
}}
.phones {{
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.45;
}}
.hidden {{
  display: none;
}}
@media (max-width: 560px) {{
  header {{ padding: 14px 16px; }}
  main {{ padding: 14px; }}
  .grid {{ grid-template-columns: 1fr; }}
}}
</style>
</head>
<body>
<header>
  <h1>{html.escape(title)}</h1>
  <div class="summary">
    <span>{len(all_rows):,} utterances</span>
    <span>{total_hours:.2f} hours</span>
    <span>{len(rows)} review samples</span>
    <span>{candidate_count:,} samples after reference filter</span>
    {stats_html}
  </div>
</header>
<main>
  <div class="toolbar">
    <input id="filter" type="search" placeholder="Filter by book, verse, id, or text">
  </div>
  <div id="samples">
    {''.join(sections)}
  </div>
  <script type="application/json" id="dashboard-data">{embedded}</script>
</main>
<script>
const filter = document.getElementById('filter');
const cards = Array.from(document.querySelectorAll('.sample-card'));
filter.addEventListener('input', () => {{
  const needle = filter.value.trim().toLowerCase();
  for (const card of cards) {{
    card.classList.toggle('hidden', needle && !card.innerText.toLowerCase().includes(needle));
  }}
}});
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--title", default="Piper Dataset Review")
    parser.add_argument("--samples", type=int, default=36)
    parser.add_argument("--samples-per-speaker", type=int, default=0)
    parser.add_argument("--seed", type=int, default=1337)
    parser.add_argument(
        "--allow-christ-references",
        action="store_true",
        help="Do not filter out samples with obvious Jesus/Christ references.",
    )
    args = parser.parse_args()

    rows = load_manifest(args.manifest)
    avoid_terms = () if args.allow_christ_references else CHRIST_REFERENCE_TERMS
    selected, candidate_count = choose_samples(rows, args.samples, args.seed, avoid_terms, args.samples_per_speaker)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(selected, rows, candidate_count, args.out, args.title), encoding="utf-8")


if __name__ == "__main__":
    main()
