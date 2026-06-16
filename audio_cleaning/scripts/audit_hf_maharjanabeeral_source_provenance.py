#!/usr/bin/env python3
"""Audit source/license provenance for the maharjanabeeral Nepali ASR cluster."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi, HfFileSystem


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_AUDIO_AUDIT = CATALOG / "hf_maharjanabeeral_parquet_audio_candidates_audit_20260614.json"
DEFAULT_CLUSTER_UNIQUENESS = CATALOG / "hf_maharjanabeeral_cluster_uniqueness_20260614.json"
DEFAULT_CROSS_PCM = CATALOG / "hf_maharjanabeeral_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "hf_maharjanabeeral_source_provenance_20260614.json"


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


def card_value(card_data: Any, key: str) -> Any:
    try:
        return card_data.get(key)
    except Exception:
        return None


def markdown_body(readme: str) -> str:
    if readme.startswith("---"):
        end = readme.find("\n---", 3)
        if end >= 0:
            return readme[end + 4 :]
    return readme


def source_signals(readme: str) -> dict[str, bool]:
    body = markdown_body(readme).lower()
    keywords = {
        "source": ["source", "recorded", "recordings", "common voice", "mozilla", "openslr"],
        "speaker": ["speaker", "speakers", "voice"],
        "consent": ["consent", "permission", "rights"],
        "attribution": ["attribution", "citation", "cite", "credit"],
        "license": ["license", "cc-by", "creative commons", "mit", "apache"],
    }
    return {key: any(term in body for term in terms) for key, terms in keywords.items()}


def file_summary(siblings: list[Any]) -> dict[str, Any]:
    files = [
        {"path": sibling.rfilename, "size": int(getattr(sibling, "size", 0) or 0)}
        for sibling in siblings
        if getattr(sibling, "rfilename", "")
    ]
    suffix_counts = Counter(Path(row["path"]).suffix or "<none>" for row in files)
    return {
        "file_count": len(files),
        "total_bytes": sum(row["size"] for row in files),
        "suffix_counts": dict(sorted(suffix_counts.items())),
        "files": files,
    }


def read_readme(fs: HfFileSystem, repo_id: str) -> tuple[str, str]:
    for name in ("README.md", "readme.md"):
        try:
            with fs.open(f"datasets/{repo_id}/{name}", "r") as f:
                return f.read(), name
        except FileNotFoundError:
            continue
    return "", ""


def repo_audit(api: HfApi, fs: HfFileSystem, repo_id: str, token: str) -> dict[str, Any]:
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    tags = list(getattr(info, "tags", None) or [])
    card_data = getattr(info, "cardData", None)
    license_tag = next((tag.split(":", 1)[1] for tag in tags if tag.startswith("license:")), "")
    card_license_value = card_value(card_data, "license")
    card_license = card_license_value if isinstance(card_license_value, str) else ""
    readme, readme_name = read_readme(fs, repo_id)
    body = markdown_body(readme)
    signals = source_signals(readme)
    has_named_upstream_source = bool(
        re.search(r"https?://|common voice|mozilla|openslr|youtube|podcast|ai4bharat", body, re.I)
    )
    has_attribution_detail = bool(re.search(r"attribution|citation|cite|credit", body, re.I))
    has_consent_or_rights_detail = bool(re.search(r"consent|permission|rights|release", body, re.I))
    license_evidence_status = "missing_license" if not (license_tag or card_license) else "license_evidence_present"
    provenance_status = (
        "missing_license_and_upstream_source_incomplete"
        if license_evidence_status == "missing_license" and not has_named_upstream_source
        else "upstream_source_incomplete"
        if not has_named_upstream_source
        else "needs_policy_review"
    )
    return {
        "repo_id": repo_id,
        "repo_url": f"https://huggingface.co/datasets/{repo_id}",
        "hf_sha": getattr(info, "sha", ""),
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "created_at": str(getattr(info, "created_at", "")),
        "last_modified": str(getattr(info, "last_modified", "")),
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "license_tag": license_tag,
        "card_license": card_license,
        "license_evidence_status": license_evidence_status,
        "card_languages": card_value(card_data, "language") or [],
        "card_task_categories": card_value(card_data, "task_categories") or [],
        "tags": tags,
        "readme_file": readme_name,
        "readme_sha256": hashlib.sha256(readme.encode("utf-8")).hexdigest() if readme else "",
        "readme_bytes": len(readme.encode("utf-8")),
        "readme_source_signals": signals,
        "readme_has_named_upstream_source": has_named_upstream_source,
        "readme_has_attribution_detail": has_attribution_detail,
        "readme_has_consent_or_rights_detail": has_consent_or_rights_detail,
        "file_summary": file_summary(list(getattr(info, "siblings", None) or [])),
        "provenance_status": provenance_status,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--audio-audit", type=Path, default=DEFAULT_AUDIO_AUDIT)
    parser.add_argument("--cluster-uniqueness", type=Path, default=DEFAULT_CLUSTER_UNIQUENESS)
    parser.add_argument("--cross-pcm", type=Path, default=DEFAULT_CROSS_PCM)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    audio_audit = read_json(args.audio_audit)
    cluster = read_json(args.cluster_uniqueness)
    cross_pcm = read_json(args.cross_pcm)

    repo_rows = [repo_audit(api, fs, repo_id, token) for repo_id in audio_audit["repos"]]
    license_statuses = Counter(row["license_evidence_status"] for row in repo_rows)
    provenance_statuses = Counter(row["provenance_status"] for row in repo_rows)
    any_named_source = any(row["readme_has_named_upstream_source"] for row in repo_rows)
    status = (
        "missing_license_source_incomplete"
        if license_statuses.get("missing_license", 0) == len(repo_rows) and not any_named_source
        else "source_policy_review_required"
    )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "repo_count": len(repo_rows),
        "repos": repo_rows,
        "license_evidence_counts": dict(sorted(license_statuses.items())),
        "provenance_status_counts": dict(sorted(provenance_statuses.items())),
        "raw_duration_hours": cluster["raw_duration_hours"],
        "unique_pcm_fresh_after_text_overlap_hours": cluster["unique_pcm_fresh_after_text_overlap_hours_first_seen"],
        "unique_pcm_fresh_after_text_overlap_hashes": cluster["unique_pcm_fresh_after_text_overlap_hashes"],
        "cross_corpus_pcm_status": cross_pcm["status"],
        "cross_corpus_pcm_overlap_rows": cross_pcm["overlap_rows"],
        "counted_clean_hours": 0.0,
        "blocking_gates": ["license_policy", "source_provenance", "human_listening", "packaging"],
        "counting_rule": (
            "The maharjanabeeral cluster remains 0 counted. Exact local text overlap, internal cluster "
            "dedupe, and k2 cross-PCM dedupe are measured; source/license policy, listening, and packaging remain open."
        ),
        "known_holes": [
            "HF cards provide no accepted license evidence for these repos.",
            "README/card metadata do not establish upstream recording source, rights, consent, or attribution chain.",
            "No human listening labels or final TTS-base package exist for the 0.610587h unique-fresh ceiling.",
        ],
        "source_artifacts": {
            "audio_audit": str(args.audio_audit),
            "cluster_uniqueness": str(args.cluster_uniqueness),
            "cross_pcm": str(args.cross_pcm),
        },
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
