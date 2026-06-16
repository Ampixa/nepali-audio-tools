"""Apply a Devanagari->English code-switch lexicon to Nepali transcripts.

Reads a JSONL manifest, looks for Devanagari tokens that are English loanwords
(according to the lexicon), and writes a side-car field
`text_en_code_switched` where those tokens are replaced with their English
counterparts.  Nepali suffixes (postpositions, plural markers, case endings) are
preserved in Devanagari.

Example:
    input  : "मेरो मोबाइलमा एउटा एप छ"
    output : "मेरो mobileमा एउटा app छ"

Usage:
    python apply_code_switch.py \
        --lexicon data/code_switch_lexicon.json \
        --input  catalog/sample.jsonl \
        --output catalog/sample_code_switched.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Nepali suffixes/clitics that commonly attach to loan nouns/adjectives.
# Ordered longest-first so e.g. "हरूलाई" is stripped before "लाई".
_NEPALI_SUFFIXES = [
    # plural + postposition combinations
    "हरूलाईनै", "हरुलाईनै", "हरूलाई", "हरुलाई",
    "हरूले", "हरुले", "हरूको", "हरुको", "हरूका", "हरुका",
    "हरूमा", "हरुमा", "हरूबाट", "हरुबाट",
    "हरूसँग", "हरुसँग", "हरूसंग", "हरुसंग",
    "हरूमार्फत", "हरुमार्फत", "हरूसहित", "हरुसहित",
    "हरूअनुसार", "हरुअनुसार", "हरू", "हरु",
    # postpositions / clitics
    "लाईनै", "लाई", "लाइ", "सँगै", "सँग", "संगै", "संग",
    "मार्फत", "अनुसार", "सहित", "जस्तै", "जस्ता", "जस्तो", "जस्ती",
    "बाटैपनि", "बाटै", "बाट", "द्वारा", "मा", "मै", "को", "कै", "की", "का",
    "ले", "लै", "पनि", "मात्र", "तिर", "तर्फ", "पछि", "अघि", "बीच",
    "बारे", "विरुद्ध", "सम्म", "देखि", "समेत", "माथि", "मुनि",
    "भित्र", "बाहिर", "नजिक", "पट्टि", "पट्टी",
]

_DEVA_RUN = re.compile(r"[\u0900-\u097F]+")


def load_lexicon(path: Path) -> dict[str, str]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def replace_devanagari_token(token: str, lexicon: dict[str, str]) -> tuple[str, bool]:
    """Return (replacement, did_replace) for a single Devanagari token."""
    if token in lexicon:
        return lexicon[token], True

    # Try stripping a known suffix and looking up the stem.
    for suffix in _NEPALI_SUFFIXES:
        if token.endswith(suffix):
            stem = token[: -len(suffix)]
            if stem in lexicon:
                return lexicon[stem] + suffix, True
    return token, False


def apply_to_text(text: str, lexicon: dict[str, str]) -> tuple[str, list[dict]]:
    """Replace loanwords in `text`; return new text + list of replacements."""
    replacements: list[dict] = []
    out_parts: list[str] = []
    cursor = 0

    for match in _DEVA_RUN.finditer(text):
        start, end = match.span()
        token = match.group(0)
        out_parts.append(text[cursor:start])
        new_token, replaced = replace_devanagari_token(token, lexicon)
        out_parts.append(new_token)
        if replaced:
            replacements.append({
                "devanagari": token,
                "replacement": new_token,
                "start": start,
                "end": end,
            })
        cursor = end
    out_parts.append(text[cursor:])
    return "".join(out_parts), replacements


def process_manifest(
    input_path: Path,
    output_path: Path,
    lexicon: dict[str, str],
    text_field: str = "text",
    output_field: str = "text_en_code_switched",
) -> dict:
    total = replaced_any = total_replacements = 0
    out_path = output_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with open(input_path, encoding="utf-8") as fin, open(out_path, "w", encoding="utf-8") as fout:
        for line in fin:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            total += 1
            text = rec.get(text_field, "")
            new_text, reps = apply_to_text(text, lexicon)
            rec[output_field] = new_text
            rec["code_switch_replacements"] = reps
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if reps:
                replaced_any += 1
                total_replacements += len(reps)

    return {
        "records": total,
        "records_with_replacements": replaced_any,
        "total_replacements": total_replacements,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lexicon", required=True, type=Path, help="Path to code_switch_lexicon.json")
    parser.add_argument("--input", required=True, type=Path, help="Input JSONL manifest")
    parser.add_argument("--output", required=True, type=Path, help="Output JSONL manifest")
    parser.add_argument("--text-field", default="text", help="Field containing the transcript")
    parser.add_argument("--output-field", default="text_en_code_switched", help="Field to write")
    args = parser.parse_args(argv)

    lexicon = load_lexicon(args.lexicon)
    stats = process_manifest(
        args.input, args.output, lexicon,
        text_field=args.text_field, output_field=args.output_field,
    )
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
