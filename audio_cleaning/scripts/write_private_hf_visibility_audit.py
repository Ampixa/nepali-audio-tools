#!/usr/bin/env python3
"""Audit private/token-visible HF dataset search scope without exposing tokens."""

from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_VISIBLE_DATASETS = CATALOG / "hf_visible_20260613" / "visible_datasets.tsv"
DEFAULT_OUT_JSON = CATALOG / "private_hf_visibility_audit_20260615.json"
DEFAULT_OUT_TSV = CATALOG / "private_hf_visibility_audit_20260615.tsv"
DEFAULT_OUT_MD = CATALOG / "private_hf_visibility_audit_20260615.md"
DEFAULT_QUERIES = [
    "nepali audio",
    "nepali speech",
    "nepali asr",
    "nepali tts",
    "nepali podcast",
    "clean nepali",
    "ampixa audio",
    "voidash audio",
    "sushant nepali",
]
AUDIO_HINTS = ("audio", "speech", "asr", "tts", "wav", "flac", "mp3", "podcast", "voice")
NON_TRAINING_HINTS = ("benchmark", "eval", "evaluation", "synthetic", "mos")


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def read_tsv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def clean_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(item) for item in value)
    return str(value)


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean_cell(row.get(field)) for field in fieldnames})


def owner(repo_id: str) -> str:
    return repo_id.split("/", 1)[0] if "/" in repo_id else ""


def classify(repo_id: str, tags: list[str], private: bool, owner_inventory_ids: set[str]) -> tuple[str, str]:
    text = " ".join([repo_id, *tags]).lower()
    has_audio_signal = any(hint in text for hint in AUDIO_HINTS)
    non_training = any(hint in text for hint in NON_TRAINING_HINTS)
    if repo_id in owner_inventory_ids and private and has_audio_signal:
        return "owner_private_audio_already_inventory", "Already covered by owner/org HF-visible inventory."
    if repo_id in owner_inventory_ids:
        return "owner_repo_already_inventory", "Already covered by owner/org HF-visible inventory."
    if private and has_audio_signal and not non_training:
        return "private_audio_search_hit_needs_access_audit", "Token-visible private search hit with audio signal; inspect files before counting."
    if has_audio_signal and not non_training:
        return "public_audio_search_hit", "Public search hit; route through public HF source/provenance audits."
    if non_training:
        return "benchmark_or_synthetic_search_hit", "Benchmark/eval/synthetic signal; do not count as clean human TTS-base source without a separate audit."
    return "search_hit_not_audio_candidate", "No strong clean-human-audio signal from repo id/tags."


def model_row(dataset: Any, query: str, owner_inventory_ids: set[str]) -> dict[str, Any]:
    repo_id = str(getattr(dataset, "id", "") or "")
    tags = list(getattr(dataset, "tags", []) or [])
    private = bool(getattr(dataset, "private", False))
    classification, next_action = classify(repo_id, tags, private, owner_inventory_ids)
    return {
        "query": query,
        "repo_id": repo_id,
        "owner": owner(repo_id),
        "private": private,
        "gated": getattr(dataset, "gated", ""),
        "downloads": getattr(dataset, "downloads", ""),
        "likes": getattr(dataset, "likes", ""),
        "created_at": clean_cell(getattr(dataset, "created_at", "")),
        "last_modified": clean_cell(getattr(dataset, "last_modified", "")),
        "tags": tags,
        "in_owner_inventory": repo_id in owner_inventory_ids,
        "classification": classification,
        "counted_clean_hours": 0.0,
        "next_action": next_action,
    }


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--visible-datasets", type=Path, default=DEFAULT_VISIBLE_DATASETS)
    parser.add_argument("--query", action="append", dest="queries")
    parser.add_argument("--limit-per-query", type=int, default=25)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    who = api.whoami(token=token)
    username = str(who.get("name") or "")
    orgs = [str(org.get("name") or "") for org in who.get("orgs", []) if org.get("name")]
    owners = [owner for owner in [username, *orgs] if owner]
    owner_inventory = read_tsv(args.visible_datasets)
    owner_inventory_ids = {row["id"] for row in owner_inventory if row.get("id")}

    by_repo: dict[str, dict[str, Any]] = {}
    query_errors: list[dict[str, str]] = []
    for query in args.queries or DEFAULT_QUERIES:
        try:
            for dataset in api.list_datasets(search=query, token=token, limit=args.limit_per_query):
                row = model_row(dataset, query, owner_inventory_ids)
                existing = by_repo.get(row["repo_id"])
                if existing:
                    existing["query"] = ",".join(sorted(set(str(existing["query"]).split(",")) | {query}))
                else:
                    by_repo[row["repo_id"]] = row
        except Exception as exc:  # noqa: BLE001
            query_errors.append({"query": query, "error": f"{type(exc).__name__}: {exc}"})

    rows = sorted(by_repo.values(), key=lambda row: (row["classification"], row["repo_id"]))
    private_search_hits = [row for row in rows if row["private"]]
    private_audio_search_hits = [row for row in rows if row["classification"] == "private_audio_search_hit_needs_access_audit"]
    owner_private_audio_rows = [
        row
        for row in owner_inventory
        if row.get("private") == "True" and int(row.get("audio_file_count") or 0) > 0
    ]

    fieldnames = [
        "query",
        "repo_id",
        "owner",
        "private",
        "gated",
        "downloads",
        "likes",
        "created_at",
        "last_modified",
        "tags",
        "in_owner_inventory",
        "classification",
        "counted_clean_hours",
        "next_action",
    ]
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    write_tsv(args.out_tsv, rows, fieldnames)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_private_hf_visibility_audit_not_acceptance",
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "username": username,
        "owners": owners,
        "queries": args.queries or DEFAULT_QUERIES,
        "search_hit_repos": len(rows),
        "private_search_hit_repos": len(private_search_hits),
        "private_audio_search_hit_repos_needing_access_audit": len(private_audio_search_hits),
        "owner_inventory_repos": len(owner_inventory_ids),
        "owner_private_audio_repos": len(owner_private_audio_rows),
        "classification_counts": dict(Counter(row["classification"] for row in rows)),
        "counted_clean_hours": 0.0,
        "additive_private_hf_clean_hours_now": 0.0,
        "rows": rows,
        "query_errors": query_errors,
        "counting_rule": "Search visibility adds 0 clean hours. Private/token-visible hits must pass file/schema access, source/license, clean-audio sampling, dedupe, packaging, and final acceptance before counting.",
        "known_holes": [
            "HF search may not return every shared private dataset; owner/org inventory remains the authoritative owned-repo check.",
            "Search tags and names do not prove audio payload availability or cleanliness.",
            "Benchmark/evaluation repos are not clean human TTS-base data without separate source and listening audits.",
        ],
        "source_artifacts": {
            "visible_datasets": str(args.visible_datasets),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Private HF visibility audit",
        "",
        f"Status: **{summary['status']}**",
        "",
        f"Owner inventory repos: **{summary['owner_inventory_repos']}**",
        f"Owner private audio repos: **{summary['owner_private_audio_repos']}**",
        f"Targeted search hit repos: **{summary['search_hit_repos']}**",
        f"Private search-hit repos: **{summary['private_search_hit_repos']}**",
        f"Private audio search hits needing access audit: **{summary['private_audio_search_hit_repos_needing_access_audit']}**",
        f"Additive private-HF clean hours now: **{summary['additive_private_hf_clean_hours_now']}h**",
        "",
        *line_table(
            ["Class", "Repos"],
            [[key, value] for key, value in sorted(summary["classification_counts"].items())],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({key: summary[key] for key in ["status", "search_hit_repos", "private_search_hit_repos", "private_audio_search_hit_repos_needing_access_audit"]}, indent=2))


if __name__ == "__main__":
    main()
