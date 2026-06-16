#!/usr/bin/env python3
"""Summarize TTS listening-review labels for a review pack TSV."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


PASS_VALUES = {"1", "true", "yes", "y", "pass", "passes", "keep", "clean", "match", "single", "ok"}
FAIL_VALUES = {"0", "false", "no", "n", "fail", "fails", "reject", "bad", "dirty", "mismatch", "multi", "overlap"}
REVIEW_VALUES = {"review", "unsure", "maybe", "check", "needs_review"}


def norm(value: Any) -> str:
    return str(value or "").strip().lower()


def label_state(value: Any) -> str:
    item = norm(value)
    if not item:
        return "unlabeled"
    if item in PASS_VALUES:
        return "pass"
    if item in FAIL_VALUES:
        return "fail"
    if item in REVIEW_VALUES:
        return "review"
    return "unknown"


def row_decision(row: dict[str, Any]) -> str:
    audio = label_state(row.get("label_audio_clean"))
    text = label_state(row.get("label_text_match"))
    speaker = label_state(row.get("label_single_speaker"))
    speaker_suitable = label_state(row.get("label_speaker_suitable_tts"))
    states = [audio, text, speaker]
    if "label_speaker_suitable_tts" in row:
        states.append(speaker_suitable)
    if any(state == "fail" for state in states):
        return "reject"
    if all(state == "pass" for state in states):
        return "keep"
    if any(state in {"review", "unknown"} for state in states):
        return "review"
    return "unlabeled"


def wilson(success: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return 0.0, 0.0
    phat = success / total
    denom = 1 + z * z / total
    center = (phat + z * z / (2 * total)) / denom
    half = z * math.sqrt((phat * (1 - phat) + z * z / (4 * total)) / total) / denom
    return max(0.0, center - half), min(1.0, center + half)


def read_rows(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def summarize(rows: list[dict[str, Any]], total_hours: float | None) -> dict[str, Any]:
    decisions = Counter()
    label_counts = {
        "label_audio_clean": Counter(),
        "label_text_match": Counter(),
        "label_single_speaker": Counter(),
    }
    if rows and "label_speaker_suitable_tts" in rows[0]:
        label_counts["label_speaker_suitable_tts"] = Counter()
    bucket_counts: dict[str, Counter] = defaultdict(Counter)
    channel_counts: dict[str, Counter] = defaultdict(Counter)
    duration_by_decision = Counter()

    for row in rows:
        decision = row_decision(row)
        decisions[decision] += 1
        duration = float(row.get("duration_sec") or row.get("duration") or 0.0)
        duration_by_decision[decision] += duration
        bucket_counts[row.get("review_bucket") or ""][decision] += 1
        channel_counts[row.get("channel") or row.get("scenario") or row.get("split") or ""][decision] += 1
        for key in label_counts:
            label_counts[key][label_state(row.get(key))] += 1

    labeled_rows = sum(decisions[key] for key in ("keep", "reject", "review"))
    decisive_rows = decisions["keep"] + decisions["reject"]
    keep_rate_labeled = decisions["keep"] / labeled_rows if labeled_rows else 0.0
    keep_rate_decisive = decisions["keep"] / decisive_rows if decisive_rows else 0.0
    keep_low, keep_high = wilson(decisions["keep"], labeled_rows) if labeled_rows else (0.0, 0.0)

    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "review_rows": len(rows),
        "labeled_rows": labeled_rows,
        "unlabeled_rows": decisions["unlabeled"],
        "decision_counts": dict(decisions),
        "label_counts": {key: dict(value) for key, value in label_counts.items()},
        "duration_hours_by_decision": {key: round(value / 3600.0, 6) for key, value in duration_by_decision.items()},
        "keep_rate_labeled_rows": round(keep_rate_labeled, 6),
        "keep_rate_decisive_rows": round(keep_rate_decisive, 6),
        "keep_rate_labeled_rows_wilson95": [round(keep_low, 6), round(keep_high, 6)],
        "projected_total_keep_hours_from_labeled_rate": None,
        "projected_total_keep_hours_wilson95": None,
        "bucket_decision_counts": {key: dict(value) for key, value in sorted(bucket_counts.items())},
        "top_channel_decision_counts": [
            {"channel": key, **dict(value)}
            for key, value in sorted(channel_counts.items(), key=lambda item: (-sum(item[1].values()), item[0]))[:25]
        ],
        "acceptance_rule": "A row is keep only if all present acceptance labels are pass-like. Any fail-like label rejects the row. Review/unknown labels block final acceptance. IndicVoices-R includes label_speaker_suitable_tts in addition to audio/text/single-speaker labels.",
    }
    if total_hours is not None:
        report["projected_total_keep_hours_from_labeled_rate"] = round(total_hours * keep_rate_labeled, 6)
        report["projected_total_keep_hours_wilson95"] = [round(total_hours * keep_low, 6), round(total_hours * keep_high, 6)]
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-sheet", required=True, type=Path, help="TSV with label_audio_clean, label_text_match, and label_single_speaker columns.")
    parser.add_argument("--total-hours", type=float, help="Full lane hours for projection, e.g. deduped_new_hours.")
    parser.add_argument("--out-json", type=Path)
    args = parser.parse_args()

    rows = read_rows(args.review_sheet)
    report = summarize(rows, args.total_hours)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
