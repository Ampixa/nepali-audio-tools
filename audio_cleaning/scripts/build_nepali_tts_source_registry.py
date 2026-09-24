#!/usr/bin/env python3
"""Merge curated source candidates and direct channel inventories into JSONL."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
GENDERS = {"M", "F", "mixed", "unknown"}
SPEAKER_STRUCTURES = {"single_speaker", "host_recurring", "multi_speaker"}
RIGHTS_STATUSES = {
    "redistributable",
    "research_only",
    "permission_required",
    "unknown_do_not_train",
}


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def clean_int(value: str | None) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def clean_float(value: str | None) -> float | None:
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


def load_inventory(paths: list[Path]) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for path in paths:
        for row in read_tsv(path):
            channel_id = row.get("channel_id") or ""
            if not channel_id:
                continue
            current = rows.get(channel_id)
            if current is None or clean_int(row.get("sampled_uploads")) is not None:
                rows[channel_id] = row
    return rows


def validate_candidate(row: dict[str, str], seen: set[str]) -> None:
    channel_id = row.get("channel_id") or ""
    if not channel_id.startswith("UC") or len(channel_id) != 24:
        raise ValueError(f"invalid channel_id for {row.get('name')}: {channel_id}")
    if channel_id in seen:
        raise ValueError(f"duplicate channel_id: {channel_id}")
    seen.add(channel_id)
    if row.get("primary_voice_gender") not in GENDERS:
        raise ValueError(f"invalid gender for {channel_id}: {row.get('primary_voice_gender')}")
    if row.get("speaker_structure") not in SPEAKER_STRUCTURES:
        raise ValueError(f"invalid speaker structure for {channel_id}: {row.get('speaker_structure')}")
    if row.get("rights_status") not in RIGHTS_STATUSES:
        raise ValueError(f"invalid rights status for {channel_id}: {row.get('rights_status')}")


def depth_value(row: dict[str, str], gross_hours: float | None) -> str:
    structure = row["speaker_structure"]
    if gross_hours is None:
        return f"{structure} candidate; catalog duration unavailable"
    return (
        f"{gross_hours:.2f} gross catalog hours inventoried; {structure} is a candidate "
        "and must be verified after diarization and global speaker linking"
    )


def build_row(
    candidate: dict[str, str],
    inventory: dict[str, str] | None,
    generated_at: str,
) -> dict[str, Any]:
    inventory = inventory or {}
    sampled_uploads = clean_int(inventory.get("sampled_uploads"))
    known_duration_uploads = clean_int(inventory.get("known_duration_uploads"))
    gross_hours = clean_float(inventory.get("gross_hours_first_200"))
    inventory_error = inventory.get("inventory_error") or None
    directly_inventoried = sampled_uploads is not None and not inventory_error
    confidence = "high" if candidate["verification_status"] in {"canonical_seed", "prior_corpus"} else "med"
    if not directly_inventoried:
        confidence = "low"

    return {
        "name": candidate["name"],
        "channel_id": candidate["channel_id"],
        "url": candidate["url"],
        "platform": "youtube",
        "type": candidate["type"],
        "speaker_structure": candidate["speaker_structure"],
        "primary_voice_gender": candidate["primary_voice_gender"],
        "est_hours": (
            f"{gross_hours:.2f} gross hours in first {sampled_uploads} uploads; direct inventory"
            if gross_hours is not None and sampled_uploads is not None
            else None
        ),
        "catalog_gross_hours": gross_hours,
        "catalog_sampled_uploads": sampled_uploads,
        "catalog_known_duration_uploads": known_duration_uploads,
        "catalog_long_uploads_ge30m": clean_int(inventory.get("long_uploads_ge30m")),
        "caption_likelihood": "unknown",
        "depth_value": depth_value(candidate, gross_hours),
        "priority": int(candidate["priority"]),
        "confidence": confidence,
        "rights_status": candidate["rights_status"],
        "rights_evidence_url": None,
        "verification_status": (
            "channel_inventory_verified" if directly_inventoried else candidate["verification_status"]
        ),
        "inventory_error": inventory_error,
        "notes": candidate["notes"],
        "verified_at": generated_at if directly_inventoried else None,
    }


def write_summary(path: Path, rows: list[dict[str, Any]], generated_at: str) -> None:
    gender = Counter(row["primary_voice_gender"] for row in rows)
    structure = Counter(row["speaker_structure"] for row in rows)
    priority = Counter(row["priority"] for row in rows)
    verified = sum(row["verification_status"] == "channel_inventory_verified" for row in rows)
    gross = sum(float(row["catalog_gross_hours"] or 0) for row in rows)
    female_single = sum(
        row["primary_voice_gender"] == "F" and row["speaker_structure"] == "single_speaker"
        for row in rows
    )
    female_host = sum(
        row["primary_voice_gender"] == "F" and row["speaker_structure"] == "host_recurring"
        for row in rows
    )
    lines = [
        "# Nepali TTS source registry summary",
        "",
        f"Generated: {generated_at}",
        "",
        f"- Curated sources: **{len(rows)}**",
        f"- Direct channel inventories completed: **{verified}**",
        f"- Female single-speaker candidates: **{female_single}**",
        f"- Female recurring-host candidates: **{female_host}**",
        f"- Priority 1 sources: **{priority[1]}**",
        f"- Inventoried gross duration: **{gross:.2f} h**",
        "",
        "Gross duration is discovery evidence, not accepted corpus duration. It is not additive across",
        "mirrored audiobook channels and must not be counted before rights, exact-audio dedupe, quality,",
        "speaker, transcript, listening, and final-promotion gates pass.",
        "",
        "## Speaker structure",
        "",
    ]
    for key in sorted(structure):
        lines.append(f"- `{key}`: {structure[key]}")
    lines.extend(["", "## Primary voice gender", ""])
    for key in sorted(gender):
        lines.append(f"- `{key}`: {gender[key]}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--candidates",
        type=Path,
        default=ROOT / "sources" / "nepali_tts_source_candidates_20260714.tsv",
    )
    parser.add_argument("--inventory", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()

    candidates = read_tsv(args.candidates)
    inventories = load_inventory(args.inventory)
    seen: set[str] = set()
    generated_at = datetime.now(timezone.utc).isoformat()
    rows = []
    for candidate in candidates:
        validate_candidate(candidate, seen)
        rows.append(build_row(candidate, inventories.get(candidate["channel_id"]), generated_at))
    rows.sort(key=lambda row: (row["priority"], -float(row["catalog_gross_hours"] or 0), row["name"]))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    write_summary(args.summary, rows, generated_at)
    print(f"sources={len(rows)} inventoried={sum(r['verification_status'] == 'channel_inventory_verified' for r in rows)}")
    print(f"out={args.out}")
    print(f"summary={args.summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
