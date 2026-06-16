"""Build a Devanagari -> English loanword lexicon for Nepali-English code-switch.

Strategy:
  1. Define a curated set of English words that are commonly code-switched
     into Nepali speech.  Sources:
     - g2p/data/frontend/loanwords_latin.tsv (known English loanwords)
     - Bijay13/nepali-podcast-code-switch-asr-dataset Latin tokens that occur
       frequently in real Nepali-English code-switch speech
     Filter both by English zipf frequency (>= 4.5) and length (>= 4).
  2. Compute a deterministic roman key for Devanagari tokens in the project's
     word_frequency.tsv and fold it to absorb casual Nepali romanization.
  3. Keep Devanagari tokens whose folded key matches a curated English word.
  4. Use two native-word blocklists to reduce false positives:
     - g2p/data/frontend/candidates_lexicon.tsv (spoken-nepali lexicon)
     - Brihat Sabdakosh (downloaded to data/external/sabdakosh.json.gz)
     Short tokens (len <= 3) that appear in either blocklist are dropped.
  5. Output:
     - data/code_switch_lexicon.json  (devanagari -> canonical english)
     - data/code_switch_lexicon_candidates.tsv  (audit with scores/flags)

The resulting lexicon maps spans like "बिजनेस" -> "business" and can be used
by apply_code_switch.py to create parallel mixed-script transcripts.
"""

from __future__ import annotations

import csv
import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

try:
    from wordfreq import zipf_frequency
except ImportError:  # pragma: no cover
    zipf_frequency = None

# -----------------------------------------------------------------------------
# Transliteration helpers copied from g2p/nepali_frontend/transliterate.py
# so this script stays self-contained.
# -----------------------------------------------------------------------------
_DEV_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "w",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}

_DEV_INDEPENDENT_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ii", "उ": "u", "ऊ": "uu",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}

_DEV_MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ii", "ु": "u", "ू": "uu",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
}

_HALANT = "्"
_ANUSVARA = "ं"
_CHANDRABINDU = "ँ"
_VISARGA = "ः"
_NUKTA = "़"


def devanagari_to_roman_key(word: str) -> str:
    """Deterministic reverse romanization."""
    out: list[str] = []
    chars = list(word)
    for index, ch in enumerate(chars):
        if ch in _DEV_CONSONANTS:
            out.append(_DEV_CONSONANTS[ch])
            nxt = chars[index + 1] if index + 1 < len(chars) else ""
            if nxt not in _DEV_MATRAS and nxt != _HALANT:
                out.append("a")
        elif ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
        elif ch in _DEV_INDEPENDENT_VOWELS:
            out.append(_DEV_INDEPENDENT_VOWELS[ch])
        elif ch in (_ANUSVARA, _CHANDRABINDU):
            out.append("n")
        elif ch == _VISARGA:
            out.append("h")
        elif ch in (_HALANT, _NUKTA, "\u200c", "\u200d"):
            continue
        else:
            return ""
    return "".join(out)


def fold(roman: str) -> str:
    """Collapse spelling variation shared by both romanization directions."""
    s = roman.lower()
    for src, dst in (
        ("chh", "c"), ("ch", "c"),
        ("kh", "k"), ("gh", "g"), ("jh", "j"),
        ("th", "t"), ("dh", "d"), ("bh", "b"), ("ph", "f"),
        ("sh", "s"),
        ("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"),
        ("w", "b"), ("v", "b"), ("z", "j"),
    ):
        s = s.replace(src, dst)
    if s.endswith("a") and len(s) > 2:
        s = s[:-1]
    return s


# -----------------------------------------------------------------------------
# Resource loaders
# -----------------------------------------------------------------------------

def read_word_frequencies(path: Path) -> dict[str, int]:
    freqs: dict[str, int] = {}
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            token = row.get("token") or row.get("text")
            count = row.get("count")
            if not token or not count:
                continue
            try:
                freqs[token] = int(count)
            except ValueError:
                continue
    return freqs


def read_loanwords(path: Path) -> set[str]:
    words: set[str] = set()
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            w = (row.get("text") or row.get("word") or "").strip().lower()
            if w:
                words.add(w)
    return words


def read_candidates(path: Path) -> set[str]:
    words: set[str] = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            words.add(line.split("\t")[0])
    return words


def read_brihat_sabdakosh(path: Path) -> set[str]:
    words: set[str] = set()
    if not path.exists():
        return words
    with gzip.open(path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    for entry in data:
        w = entry.get("word")
        if w:
            words.add(w)
    return words


def read_seed_lexicon(path: Path) -> dict[str, str]:
    """Load manually-curated Devanagari -> English seed mappings."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_bijay13_latin_words(path: Path) -> Counter:
    counts: Counter = Counter()
    if not path.exists():
        return counts
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            for w in re.findall(r"[A-Za-z]+", row.get("text", "")):
                counts[w.lower()] += 1
    return counts


# -----------------------------------------------------------------------------
# Lexicon builder
# -----------------------------------------------------------------------------

def build_lexicon(
    word_freq_path: Path,
    loanwords_path: Path,
    candidates_path: Path,
    sabdakosh_path: Path,
    bijay13_path: Path,
    seed_path: Path,
    out_dir: Path,
    min_english_len: int = 4,
    min_english_zipf: float = 4.5,
    min_bijay13_count: int = 10,
    min_deva_len: int = 2,
    min_count: int = 2,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    if zipf_frequency is None:
        raise RuntimeError("wordfreq is required to build the lexicon")

    print("Loading Devanagari word frequencies...")
    freqs = read_word_frequencies(word_freq_path)
    print(f"  {len(freqs)} tokens loaded")

    print("Loading seed lexicon...")
    seed_lexicon = read_seed_lexicon(seed_path)
    print(f"  {len(seed_lexicon)} seed entries")

    print("Building curated English set...")
    curated: set[str] = set()
    for w in read_loanwords(loanwords_path):
        if w.isascii() and len(w) >= min_english_len and zipf_frequency(w, "en") >= min_english_zipf:
            curated.add(w)
    for w, c in read_bijay13_latin_words(bijay13_path).items():
        if c >= min_bijay13_count and w.isascii() and len(w) >= min_english_len and zipf_frequency(w, "en") >= min_english_zipf:
            curated.add(w)
    print(f"  {len(curated)} curated English words")

    # Folded English index -> set of canonical words; pick the one with highest zipf.
    english_folded: dict[str, set[str]] = defaultdict(set)
    for w in curated:
        english_folded[fold(w)].add(w)
    best_english = {
        fk: max(ws, key=lambda x: zipf_frequency(x, "en"))
        for fk, ws in english_folded.items()
    }

    print("Loading native-word blocklists...")
    candidates = read_candidates(candidates_path)
    dictionary = read_brihat_sabdakosh(sabdakosh_path)
    print(f"  candidates_lexicon: {len(candidates)}  sabdakosh: {len(dictionary)}")

    candidates_lower = {w.lower() for w in candidates}
    dictionary_lower = {w.lower() for w in dictionary}

    print("Matching Devanagari tokens...")
    auto_matches: list[dict] = []
    for token, count in freqs.items():
        if len(token) < min_deva_len or count < min_count:
            continue
        # Seed already covers this form; auto suggestions are not needed.
        if token in seed_lexicon:
            continue
        roman = devanagari_to_roman_key(token)
        if not roman:
            continue
        fk = fold(roman)
        if fk not in best_english:
            continue
        english = best_english[fk]
        in_candidates = token.lower() in candidates_lower
        in_dictionary = token.lower() in dictionary_lower
        # Short native-looking tokens are very likely false positives.
        if len(token) <= 3 and (in_candidates or in_dictionary):
            continue
        auto_matches.append({
            "devanagari": token,
            "count": count,
            "roman_key": roman,
            "folded_key": fk,
            "english": english,
            "english_zipf": zipf_frequency(english, "en"),
            "in_candidates": in_candidates,
            "in_dictionary": in_dictionary,
            "source": "auto",
        })

    # Collision resolution: one Devanagari form per folded key, keep most frequent.
    best_by_key: dict[str, dict] = {}
    for m in auto_matches:
        fk = m["folded_key"]
        cur = best_by_key.get(fk)
        if cur is None or m["count"] > cur["count"]:
            best_by_key[fk] = m

    auto_lexicon: dict[str, str] = {m["devanagari"]: m["english"] for m in best_by_key.values()}

    # The seed lexicon is manually curated and high-precision.  Auto matches are
    # kept in a separate audit file for manual review rather than being merged
    # into the production lexicon, because the fold-based matcher produces many
    # false positives on native Nepali words.
    lexicon: dict[str, str] = dict(seed_lexicon)

    lexicon_path = out_dir / "code_switch_lexicon.json"
    with open(lexicon_path, "w", encoding="utf-8") as f:
        json.dump(lexicon, f, ensure_ascii=False, indent=2, sort_keys=True)
    print(f"Wrote {lexicon_path}: {len(lexicon)} entries (seed only; {len(auto_lexicon)} auto candidates available for review)")

    audit_path = out_dir / "code_switch_lexicon_candidates.tsv"
    # Build seed rows for the audit as well.
    seed_rows = [
        {
            "devanagari": deva,
            "count": freqs.get(deva, 0),
            "roman_key": "",
            "folded_key": "",
            "english": eng,
            "english_zipf": zipf_frequency(eng, "en") if zipf_frequency else 0.0,
            "in_candidates": deva.lower() in candidates_lower,
            "in_dictionary": deva.lower() in dictionary_lower,
            "source": "seed",
        }
        for deva, eng in seed_lexicon.items()
    ]
    best_tokens = {m["devanagari"] for m in best_by_key.values()}
    for m in auto_matches:
        m["source"] = "auto"
    all_rows = seed_rows + auto_matches
    with open(audit_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(["devanagari", "count", "roman_key", "folded_key", "english",
                         "english_zipf", "in_candidates", "in_dictionary", "source", "is_best"])
        for m in sorted(all_rows, key=lambda x: (-x["count"], x["devanagari"])):
            is_best = ""
            if m["source"] == "auto":
                is_best = "yes" if m["devanagari"] in best_tokens else "no"
            writer.writerow([
                m["devanagari"], m["count"], m["roman_key"], m["folded_key"],
                m["english"], m["english_zipf"], m["in_candidates"], m["in_dictionary"],
                m["source"], is_best,
            ])
    print(f"Wrote {audit_path}: {len(all_rows)} rows")


if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parents[2]  # scripts/ -> audio_cleaning/ -> learnin/
    g2p_data = repo_root.parent / "g2p" / "data" / "frontend"
    build_lexicon(
        word_freq_path=g2p_data / "word_frequency.tsv",
        loanwords_path=g2p_data / "loanwords_latin.tsv",
        candidates_path=g2p_data / "candidates_lexicon.tsv",
        sabdakosh_path=repo_root / "audio_cleaning" / "data" / "external" / "sabdakosh.json.gz",
        bijay13_path=repo_root / "audio_cleaning" / "catalog" / "hf_machine_clean_unique_audio_manifest_20260614" / "Bijay13__nepali_podcast_code_switch_asr_dataset.machine_nonrisk_unique.jsonl",
        seed_path=repo_root / "audio_cleaning" / "data" / "code_switch_seed.json",
        out_dir=repo_root / "audio_cleaning" / "data",
    )
