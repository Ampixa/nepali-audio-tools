#!/usr/bin/env python3
"""Label channels from discovered videos: content category and title language.

usage:  label_channels.py OUT.csv INPUT [INPUT ...]
INPUT is discover.py's candidates.jsonl, or a CSV with the same columns
(video_id, channel_id, channel, title, duration_sec). One row per channel goes to OUT.csv:
channel_id, channel, category, category_hits, title_lang, ne_markers, hi_markers, videos, hours, url.

* category: keyword rules on the channel name (weighted 5x) plus its video titles; `category_hits` shows which
  keywords fired, so a wrong label is easy to spot and fix by editing the CSV.
* title_lang: Nepali vs Hindi function words in the titles (both are Devanagari, the grammar words differ).
  NE >= 70% Nepali markers, HI <= 30%, else mixed; "?" when titles have no markers at all.
make_queue.py reads this CSV to drop Hindi channels and to set download priority.
"""
import collections
import csv
import json
import re
import sys
from pathlib import Path

W = r"(?<![A-Za-zऀ-ॿ])"  # word start (Latin or Devanagari); stops "guru" matching "Gurung"
E = r"(?![A-Za-zऀ-ॿ])"   # word end

def kw(*words: str) -> re.Pattern:
    return re.compile(W + "(" + "|".join(words) + ")" + E, re.I)

# Order matters: the first category with any hit wins ties on equal hit counts.
CATEGORIES = [
    ("religious_buddhist", kw("buddha", "buddhist", "dhamma", "dharma desana", "desana", "lama", "rinpoche", "vipassana",
                              "cholling", "palyul", "gumba", "बुद्ध", "धम्म", "देशना", "बौद्ध", "गुम्बा")),
    ("religious_christian", kw("church", "sermon", "sermons", "ministries", "ministry", "jesus", "yeshu", "christ",
                               "christian", "gospel", "worship", "bible", "चर्च", "येशू", "येशु", "प्रभु येशू", "बाइबल")),
    ("religious_hindu", kw("katha", "bhagwat", "bhagavat", "bhagavad", "pravachan", "satsang", "satsanga", "krishna",
                           "radhe", "radha", "shiv", "shiva", "gita", "geeta", "bhakti", "bhajan", "kirtan", "swami",
                           "maharaj", "maharaja", "iskcon", "puran", "purana", "mandir", "dham", "sanatan", "vedic",
                           "brahma kumaris", "daasi", "dasi", "कथा", "भागवत", "प्रवचन", "सत्सङ्ग", "सत्संग", "कृष्ण", "राधा",
                           "शिव", "गीता", "भक्ति", "भजन", "कीर्तन", "स्वामी", "महाराज", "पुराण", "मन्दिर", "धाम", "सनातन")),
    ("news", kw("news", "khabar", "samachar", "headlines", "breaking", "bulletin", "समाचार", "खबर", "न्युज", "न्यूज")),
    ("kids", kw("kids", "kid", "children", "child", "nani babu", "bal", "school", "student", "बाल", "बालबालिका", "नानी",
                "बच्चा", "विद्यार्थी", "विद्यालय")),
    ("education", kw("science", "class", "tutorial", "lesson", "education", "loksewa", "lok sewa", "exam", "physics",
                     "math", "maths", "chemistry", "padhai", "शिक्षा", "कक्षा", "लोकसेवा", "पढाइ")),
    ("music", kw("music", "song", "songs", "geet", "lok geet", "dohori", "lyrics", "गीत", "दोहोरी", "लोकगीत")),
    ("film_entertainment", kw("films", "film", "movie", "movies", "comedy", "serial", "teleserial", "natak", "drama",
                              "episode", "फिल्म", "चलचित्र", "नाटक", "टेलिश्रृङ्खला", "कमेडी")),
    ("talk_vlog", kw("vlog", "vlogs", "podcast", "interview", "talk", "talks", "motivation", "motivational", "story",
                     "stories", "अन्तर्वार्ता", "कुराकानी", "कथा वाचन", "पोडकास्ट")),
]
NE = kw("छ", "छन्", "हो", "होइन", "गर्ने", "गर्नु", "गरेको", "भएको", "हुन्छ", "नेपाल", "नेपाली", "लाई", "पनि", "हुने", "भन्ने",
        "कसरी", "किन", "हामी", "तपाईं", "तपाई")
HI = kw("है", "हैं", "में", "और", "करें", "क्या", "कैसे", "क्यों", "नहीं", "होता", "जाता", "वाले", "करो")


def read_rows(path: Path):
    """Yield (video_id, channel_id, channel, title, duration_sec) from a candidates .jsonl or a .csv."""
    if path.suffix == ".jsonl":
        for line in path.open(encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                yield r.get("video_id") or r.get("id"), r.get("channel_id"), r.get("channel"), r.get("title"), r.get("duration_sec")
    else:
        for r in csv.DictReader(path.open(encoding="utf-8")):
            yield r.get("video_id"), r.get("channel_id"), r.get("channel"), r.get("title"), r.get("duration_sec")


def label(channel: str, titles: list[str]) -> tuple[str, str, str, int, int]:
    """(category, category_hits, title_lang, ne_markers, hi_markers) for one channel."""
    blob = channel + " \n " + " \n ".join(titles)
    hits, scores = {}, []
    for cat, pat in CATEGORIES:
        found = pat.findall(blob)
        score = len(found) + 4 * len(pat.findall(channel))  # the name counts 5x: deliberate, titles are noisy
        if found:
            hits[cat] = collections.Counter(h.lower() for h in found).most_common(3)
        scores.append((score, cat))
    best = max(scores, key=lambda s: s[0])
    category = best[1] if best[0] >= 2 else "other"
    text = " ".join(titles)
    ne, hi = len(NE.findall(text)), len(HI.findall(text))
    lang = "?" if ne + hi == 0 else ("NE" if ne / (ne + hi) >= 0.7 else "HI" if ne / (ne + hi) <= 0.3 else "mixed")
    hits_txt = "; ".join(f"{k}:{','.join(f'{t}x{n}' for t, n in v)}" for k, v in hits.items())
    return category, hits_txt, lang, ne, hi


def main() -> int:
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    out = Path(sys.argv[1])
    ch = collections.defaultdict(lambda: {"name": "", "titles": [], "sec": 0.0, "n": 0})
    seen = set()
    for inp in sys.argv[2:]:
        for vid, cid, name, title, dur in read_rows(Path(inp)):
            if not vid or not cid or vid in seen:
                continue
            seen.add(vid)
            c = ch[cid]
            c["name"] = c["name"] or (name or "")
            c["titles"].append(title or "")
            c["sec"] += float(dur or 0)
            c["n"] += 1
    tally = collections.Counter()
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["channel_id", "channel", "category", "category_hits", "title_lang", "ne_markers", "hi_markers",
                    "videos", "hours", "url"])
        for cid, c in sorted(ch.items(), key=lambda kv: -kv[1]["sec"]):
            category, hits, lang, ne, hi = label(c["name"], c["titles"])
            w.writerow([cid, c["name"], category, hits, lang, ne, hi, c["n"], round(c["sec"] / 3600, 1),
                        f"https://www.youtube.com/channel/{cid}"])
            tally[(category, lang)] += c["sec"] / 3600
    print(f"{len(ch)} channels from {len(seen)} videos -> {out}")
    for (cat, lang), h in tally.most_common(15):
        print(f"  {cat:20s} {lang:6s} {h:8.0f} h")
    return 0


if __name__ == "__main__":
    sys.exit(main())
