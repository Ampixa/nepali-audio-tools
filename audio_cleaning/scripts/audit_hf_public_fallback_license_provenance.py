#!/usr/bin/env python3
"""Audit license/provenance blockers for the HF public fallback pools."""

from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_HF_LARGE_DEEP = CATALOG / "hf_large_parquet_audio_sample_audit_20260614_deep.json"
DEFAULT_HF_COMPATIBLE_FULL = CATALOG / "hf_lilgoose777_full_audio_audit_20260614.json"
DEFAULT_HF_COMPATIBLE_FULL_EXTRA = [
    CATALOG / "hf_lilgoose777_nepali_english_speech_full_audio_audit_20260614.json",
]
DEFAULT_HF_PODCAST = CATALOG / "hf_bijay13_nepali_podcast_code_switch_audit_20260614.json"
DEFAULT_ADDITIVITY = CATALOG / "hf_public_fallback_additivity_audit_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "hf_public_fallback_license_provenance_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_public_fallback_license_provenance_20260614.tsv"


COMPATIBLE_LICENSE_TAGS = {"cc-by-4.0"}
POLICY_REVIEW_LICENSE_TAGS = {"mit"}


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def license_from_info(info: Any) -> tuple[str, str]:
    tags = list(getattr(info, "tags", None) or [])
    tag_license = ""
    for tag in tags:
        if tag.startswith("license:"):
            tag_license = tag.split(":", 1)[1]
            break
    card_license = ""
    card = getattr(info, "cardData", None)
    if card is not None:
        try:
            value = card.get("license")  # huggingface_hub DatasetCardData behaves like a mapping.
        except Exception:  # noqa: BLE001
            value = None
        if isinstance(value, str):
            card_license = value
    return tag_license, card_license


def status_for_license(license_value: str, fresh_hours: float) -> tuple[str, str, float]:
    if fresh_hours <= 0:
        return "not_gap_relevant_zero_fresh_hours", "zero fresh hours after local overlap estimate", 0.0
    if not license_value:
        return "blocked_missing_license", "no HF license tag/card license", 0.0
    if license_value in COMPATIBLE_LICENSE_TAGS:
        return "license_tag_compatible_policy_still_open", "explicit compatible HF license tag; source/audio provenance still needs review", fresh_hours
    if license_value in POLICY_REVIEW_LICENSE_TAGS:
        return "policy_review_required_license_tag", "HF license tag is permissive but may describe dataset metadata/code rather than upstream audio rights", 0.0
    return "blocked_license_policy_unknown", f"unclassified HF license tag: {license_value}", 0.0


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "pool",
        "repo_id",
        "fresh_hours",
        "license",
        "license_source",
        "status",
        "countable_after_license_policy_hours",
        "hole",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--hf-large-deep", type=Path, default=DEFAULT_HF_LARGE_DEEP)
    parser.add_argument("--hf-compatible-full", type=Path, default=DEFAULT_HF_COMPATIBLE_FULL)
    parser.add_argument("--hf-compatible-full-extra", type=Path, nargs="*", default=DEFAULT_HF_COMPATIBLE_FULL_EXTRA)
    parser.add_argument("--hf-podcast", type=Path, default=DEFAULT_HF_PODCAST)
    parser.add_argument("--additivity", type=Path, default=DEFAULT_ADDITIVITY)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    hf_large_deep = read_json(args.hf_large_deep)
    hf_compatible_full = read_json(args.hf_compatible_full) if args.hf_compatible_full.exists() else {}
    hf_compatible_full_extra = [read_json(path) for path in args.hf_compatible_full_extra if path.exists()]
    hf_podcast = read_json(args.hf_podcast)
    additivity = read_json(args.additivity)

    repo_fresh = {
        row["repo_id"]: float(row["estimated_locally_fresh_after_text_overlap_hours"])
        for row in hf_large_deep["repo_summaries"]
    }
    full_audited_repos: list[str] = []
    compatible_full_audits = [hf_compatible_full, *hf_compatible_full_extra]
    for audit in compatible_full_audits:
        for row in audit.get("repo_summaries", []):
            repo_id = row["repo_id"]
            repo_fresh[repo_id] = float(row["estimated_locally_fresh_after_text_overlap_hours"])
            if row.get("full_row_coverage") and repo_id not in full_audited_repos:
                full_audited_repos.append(repo_id)
    repo_fresh[hf_podcast["repo_id"]] = float(hf_podcast["locally_fresh_after_video_or_text_overlap_hours"])

    rows: list[dict[str, Any]] = []
    for repo_id, fresh_hours in repo_fresh.items():
        info = api.dataset_info(repo_id, token=token, files_metadata=False)
        tag_license, card_license = license_from_info(info)
        license_value = card_license or tag_license
        license_source = "card" if card_license else "tag" if tag_license else "missing"
        status, hole, countable_after_policy = status_for_license(license_value, fresh_hours)
        rows.append(
            {
                "pool": "hf_large_parquet" if repo_id != hf_podcast["repo_id"] else "hf_podcast_code_switch",
                "repo_id": repo_id,
                "fresh_hours": round(fresh_hours, 6),
                "license": license_value,
                "license_source": license_source,
                "status": status,
                "countable_after_license_policy_hours": round(countable_after_policy, 6),
                "hole": hole,
                "private": bool(getattr(info, "private", False)),
                "gated": getattr(info, "gated", ""),
                "downloads": getattr(info, "downloads", ""),
                "likes": getattr(info, "likes", ""),
                "last_modified": str(getattr(info, "last_modified", "")),
            }
        )

    missing_license_hours = round(sum(row["fresh_hours"] for row in rows if row["status"] == "blocked_missing_license"), 6)
    compatible_tag_hours = round(
        sum(row["fresh_hours"] for row in rows if row["status"] == "license_tag_compatible_policy_still_open"),
        6,
    )
    policy_review_hours = round(
        sum(row["fresh_hours"] for row in rows if row["status"] == "policy_review_required_license_tag"),
        6,
    )
    countable_after_license_policy_hours = round(
        sum(row["countable_after_license_policy_hours"] for row in rows),
        6,
    )
    gap_after_silver = float(additivity["gap_after_audio_unique_tts_silver_if_accepted_hours"])

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "source_hf_large_deep": str(args.hf_large_deep),
        "source_hf_compatible_full": str(args.hf_compatible_full),
        "source_hf_compatible_full_extra": [str(path) for path in args.hf_compatible_full_extra],
        "source_hf_podcast": str(args.hf_podcast),
        "source_additivity": str(args.additivity),
        "full_audited_compatible_repos": full_audited_repos,
        "repo_count": len(rows),
        "gap_after_audio_unique_tts_silver_if_accepted_hours": round(gap_after_silver, 6),
        "estimated_combined_fresh_hours": additivity["combined_deep_sample_plus_podcast_fresh_hours"],
        "missing_license_fresh_hours": missing_license_hours,
        "explicit_compatible_license_tag_fresh_hours": compatible_tag_hours,
        "policy_review_required_license_tag_fresh_hours": policy_review_hours,
        "countable_after_license_policy_hours": countable_after_license_policy_hours,
        "gap_after_license_policy_hours": round(max(0.0, gap_after_silver - countable_after_license_policy_hours), 6),
        "can_cover_post_silver_gap_after_license_policy": countable_after_license_policy_hours >= gap_after_silver,
        "status": "license_policy_blocked",
        "counted_clean_hours": 0.0,
        "rows": rows,
        "blocking_gates": ["license_policy", "source_provenance", "full_materialization_dedupe_listening_packaging"],
        "counting_rule": "HF fallback hours remain 0 counted. Missing or policy-review licenses cannot be used to close the 1000h gap until source/audio rights and downstream use policy are explicitly accepted.",
        "known_holes": [
            "HF license tags may describe the dataset card/repo and not upstream YouTube, podcast, or source-speaker audio rights.",
            "Repos without a license tag/card license are treated as blocked for clean-base accounting.",
            "MIT-tagged audio data is treated as policy-review-required, not automatically countable.",
            "License policy does not replace full materialization, exact PCM/text dedupe, listening, and final packaging.",
        ],
        "out_tsv": str(args.out_tsv),
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
