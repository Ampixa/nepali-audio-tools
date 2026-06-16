#!/usr/bin/env python3
"""Capture source-provenance evidence for the lilgoose777 HF slice."""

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
DEFAULT_REPO = "lilgoose777/nepali_speech_english_translation_shuffle_dataset"
DEFAULT_FULL_AUDIO = CATALOG / "hf_lilgoose777_full_audio_audit_20260614.json"
DEFAULT_AUDIO_QUALITY = CATALOG / "hf_lilgoose777_full_audio_quality_20260614.json"
DEFAULT_CROSS_PCM = CATALOG / "hf_lilgoose777_cross_corpus_pcm_dedupe_20260614.json"
DEFAULT_LISTENING_PACK = CATALOG / "hf_lilgoose777_listening_pack_20260614" / "review_pack_summary.json"
DEFAULT_OUT_JSON = CATALOG / "hf_lilgoose777_source_provenance_20260614.json"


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
    if card_data is None:
        return None
    try:
        return card_data.get(key)
    except Exception:  # noqa: BLE001
        return None


def markdown_body(readme: str) -> str:
    if readme.startswith("---"):
        end = readme.find("\n---", 3)
        if end >= 0:
            return readme[end + 4 :]
    return readme


def source_signals(readme: str) -> dict[str, Any]:
    body = markdown_body(readme)
    low = body.lower()
    keywords = {
        "source": ["source", "recorded", "recordings"],
        "speaker": ["speaker", "speakers", "voice"],
        "consent": ["consent", "permission", "rights"],
        "attribution": ["attribution", "cite", "citation", "credit"],
        "license": ["license", "cc-by", "creative commons"],
    }
    return {
        key: any(term in low for term in terms)
        for key, terms in keywords.items()
    }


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--full-audio", type=Path, default=DEFAULT_FULL_AUDIO)
    parser.add_argument("--audio-quality", type=Path, default=DEFAULT_AUDIO_QUALITY)
    parser.add_argument("--cross-pcm", type=Path, default=DEFAULT_CROSS_PCM)
    parser.add_argument("--listening-pack", type=Path, default=DEFAULT_LISTENING_PACK)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    info = api.dataset_info(args.repo, token=token, files_metadata=True)
    with fs.open(f"datasets/{args.repo}/README.md", "r") as f:
        readme = f.read()

    full_audio = read_json(args.full_audio)
    audio_quality = read_json(args.audio_quality)
    cross_pcm = read_json(args.cross_pcm)
    listening_pack = read_json(args.listening_pack)

    tags = list(getattr(info, "tags", None) or [])
    card_data = getattr(info, "cardData", None)
    license_tag = next((tag.split(":", 1)[1] for tag in tags if tag.startswith("license:")), "")
    card_license = card_value(card_data, "license") if isinstance(card_value(card_data, "license"), str) else ""
    signals = source_signals(readme)
    body = markdown_body(readme)
    has_named_upstream_source = bool(re.search(r"https?://|openslr|common voice|youtube|podcast|mozilla|ai4bharat", body, re.I))
    has_attribution_detail = bool(re.search(r"attribution|citation|cite|credit", body, re.I))
    has_consent_or_rights_detail = bool(re.search(r"consent|permission|rights|release", body, re.I))
    provenance_status = (
        "license_evidence_present_upstream_source_incomplete"
        if (card_license or license_tag) == "cc-by-4.0" and not has_named_upstream_source
        else "needs_policy_review"
    )

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "repo_id": args.repo,
        "repo_url": f"https://huggingface.co/datasets/{args.repo}",
        "hf_sha": getattr(info, "sha", ""),
        "private": bool(getattr(info, "private", False)),
        "gated": getattr(info, "gated", ""),
        "created_at": str(getattr(info, "created_at", "")),
        "last_modified": str(getattr(info, "last_modified", "")),
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "license_tag": license_tag,
        "card_license": card_license,
        "license_evidence_status": "explicit_cc_by_4_0" if (card_license or license_tag) == "cc-by-4.0" else "missing_or_unclassified",
        "card_languages": card_value(card_data, "language") or [],
        "card_task_categories": card_value(card_data, "task_categories") or [],
        "tags": tags,
        "readme_sha256": hashlib.sha256(readme.encode("utf-8")).hexdigest(),
        "readme_bytes": len(readme.encode("utf-8")),
        "readme_source_signals": signals,
        "readme_has_named_upstream_source": has_named_upstream_source,
        "readme_has_attribution_detail": has_attribution_detail,
        "readme_has_consent_or_rights_detail": has_consent_or_rights_detail,
        "file_summary": file_summary(list(getattr(info, "siblings", None) or [])),
        "audited_audio_rows": audio_quality["audited_rows"],
        "audited_audio_hours": audio_quality["duration_hours"],
        "full_row_coverage": full_audio["full_row_coverage"],
        "cross_pcm_status": cross_pcm["status"],
        "listening_pack_status": listening_pack["status"],
        "listening_pack_rows": listening_pack["sample_rows"],
        "counted_clean_hours": 0.0,
        "provenance_status": provenance_status,
        "blocking_gates": ["upstream_source_review", "human_listening_labels", "final_packaging"],
        "counting_rule": (
            "The HF card/license evidence is not enough by itself to count TTS-base hours. "
            "This slice remains 0 counted until upstream source/attribution policy, listening labels, and packaging pass."
        ),
        "known_holes": [
            "README/card do not name the original recording source, speakers, collection process, or attribution chain.",
            "CC-BY-4.0 is explicit on the HF dataset card, but policy must decide whether that is sufficient for the intended TTS training/release use.",
            "This provenance audit does not replace human listening or final training-package acceptance.",
        ],
        "source_artifacts": {
            "full_audio": str(args.full_audio),
            "audio_quality": str(args.audio_quality),
            "cross_pcm": str(args.cross_pcm),
            "listening_pack": str(args.listening_pack),
        },
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
