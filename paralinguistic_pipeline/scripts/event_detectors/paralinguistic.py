#!/usr/bin/env python3
"""
Text-based paralinguistic event detectors.

These operate on the aligned transcript segments (words + speaker + timing)
rather than raw audio, so they are fast and deterministic.

Detected events:
  - Overlap: two or more speakers talking at the same time.
  - Backchannel: short acknowledgements like "हुन्छ", "है", "uh-huh".
  - Filler: filled pauses like "अ", "uh", "um", "hmm".
  - Repetition: immediate repetition of the same word (restart/prolongation cue).
"""
from __future__ import annotations


def detect_overlaps(segments: list[dict]) -> list[dict]:
    """Return Overlap events wherever two different speakers overlap in time."""
    events: list[dict] = []
    segs = sorted(segments, key=lambda s: s["start"])
    for i, a in enumerate(segs):
        for b in segs[i + 1 :]:
            if b["start"] >= a["end"]:
                break
            if a["speaker"] == b["speaker"]:
                continue
            start = max(a["start"], b["start"])
            end = min(a["end"], b["end"])
            if end > start:
                events.append(
                    {
                        "type": "Overlap",
                        "start": round(start, 3),
                        "end": round(end, 3),
                        "speakers": sorted({a["speaker"], b["speaker"]}),
                        "confidence": 1.0,
                    }
                )
    return events


def detect_backchannels(
    segments: list[dict],
    lexicon: set[str] | None = None,
    max_duration: float = 2.5,
) -> list[dict]:
    """
    Detect short acknowledgement utterances.

    A segment is labelled as Backchannel only if the whole segment is short
    and its normalized text exactly matches a backchannel token (e.g. "हुन्छ",
    "uh-huh", "hmm"). This avoids flagging common words like "हो" or "है"
    inside longer utterances.
    """
    lexicon = lexicon or {
        "huh",
        "uh-huh",
        "uhuh",
        "hmm",
        "umm",
        "um",
        "ah",
        "oh",
        "aha",
        "oho",
        "हुन्छ",
        "हुन्छ।",
        "आहा",
        "ओहो",
        "अह",
        "ठीक",
        "ठिक",
        "ठीकै",
        "ok",
        "okay",
    }
    events: list[dict] = []
    for seg in segments:
        duration = seg["end"] - seg["start"]
        if duration > max_duration:
            continue
        text = seg.get("text", "").strip()
        norm_text = _normalize(text)
        if norm_text in lexicon:
            events.append(
                {
                    "type": "Backchannel",
                    "start": seg["start"],
                    "end": seg["end"],
                    "confidence": 1.0,
                }
            )
    return events


def detect_fillers(
    segments: list[dict],
    lexicon: set[str] | None = None,
) -> list[dict]:
    """Detect filled pauses at the word level."""
    lexicon = lexicon or {
        "uh",
        "um",
        "ah",
        "eh",
        "hmm",
        "umm",
        "अ",
        "अह",
        "ए",
        "एह",
        "उ",
        "उह",
        "हँ",
        "हम्म",
        "हम्",
    }
    events: list[dict] = []
    for seg in segments:
        for w in seg.get("words", []):
            if _normalize(w["word"]) in lexicon:
                events.append(
                    {
                        "type": "Filler",
                        "start": w["start"],
                        "end": w["end"],
                        "confidence": 1.0,
                    }
                )
    return events


def detect_repetitions(
    segments: list[dict],
    min_repeat_count: int = 2,
) -> list[dict]:
    """
    Detect immediate word repetitions inside a segment (e.g. "i i i mean").

    These often signal a restart, prolongation, or disfluency.
    """
    events: list[dict] = []
    for seg in segments:
        words = seg.get("words", [])
        if len(words) < min_repeat_count:
            continue
        run_start = 0
        for i in range(1, len(words)):
            if _normalize(words[i]["word"]) == _normalize(words[i - 1]["word"]):
                continue
            run_len = i - run_start
            if run_len >= min_repeat_count:
                events.append(
                    {
                        "type": "Repetition",
                        "start": words[run_start]["start"],
                        "end": words[i - 1]["end"],
                        "repeated_word": words[run_start]["word"],
                        "repeat_count": run_len,
                        "confidence": 1.0,
                    }
                )
            run_start = i
        # trailing run
        run_len = len(words) - run_start
        if run_len >= min_repeat_count:
            events.append(
                {
                    "type": "Repetition",
                    "start": words[run_start]["start"],
                    "end": words[-1]["end"],
                    "repeated_word": words[run_start]["word"],
                    "repeat_count": run_len,
                    "confidence": 1.0,
                }
            )
    return events


def _normalize(token: str) -> str:
    """Lowercase and strip common punctuation for lexicon matching."""
    return token.strip().lower().rstrip("।.,;:!?")


def extract_paralinguistic_events(
    segments: list[dict],
    overlap: bool = True,
    backchannel: bool = True,
    filler: bool = True,
    repetition: bool = True,
    backchannel_lexicon: set[str] | None = None,
    filler_lexicon: set[str] | None = None,
) -> list[dict]:
    """Run all enabled text-based detectors and return merged events."""
    events: list[dict] = []
    if overlap:
        events.extend(detect_overlaps(segments))
    if backchannel:
        events.extend(detect_backchannels(segments, lexicon=backchannel_lexicon))
    if filler:
        events.extend(detect_fillers(segments, lexicon=filler_lexicon))
    if repetition:
        events.extend(detect_repetitions(segments))

    # Assign speaker to each event where applicable
    for ev in events:
        if "speaker" not in ev:
            # overlap already has speakers
            if ev.get("type") in {"Backchannel", "Filler", "Repetition"}:
                # find the segment that contains the event midpoint
                mid = (ev["start"] + ev["end"]) / 2.0
                for seg in segments:
                    if seg["start"] <= mid < seg["end"]:
                        ev["speaker"] = seg.get("speaker", "UNKNOWN")
                        break
                if "speaker" not in ev:
                    ev["speaker"] = "UNKNOWN"

    events.sort(key=lambda e: (e["start"], e["type"]))
    return events
