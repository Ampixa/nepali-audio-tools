#!/usr/bin/env python3
"""Audit access state for InfoBay Nepali call-center HF audiofolder leads."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi, hf_hub_download


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TOKEN_FILE = Path.home() / ".fmw"
DEFAULT_OUT_JSON = CATALOG / "hf_infobay_call_center_access_audit_20260614.json"
DEFAULT_OUT_MD = CATALOG / "hf_infobay_call_center_access_audit_20260614.md"
DEFAULT_REPOS = [
    "InfoBayAI/Nepali-Call-Center-Audio-Dataset-Single-Channel",
    "InfoBayAI/Nepali_Call_Center_Audio_Dataset_Dual_Channel",
]


def read_token(path: Path) -> str:
    explicit = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if explicit:
        return explicit.strip()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HF_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"Could not find HF_TOKEN= in {path}")


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def claimed_hours(readme: str) -> float | None:
    match = re.search(r"Duration:\s*([0-9,]+(?:\.[0-9]+)?)\s*hours", readme, flags=re.IGNORECASE)
    if not match:
        return None
    return float(match.group(1).replace(",", ""))


def audit_repo(api: HfApi, repo_id: str, token: str) -> dict[str, Any]:
    info = api.dataset_info(repo_id, token=token, files_metadata=True)
    siblings = list(info.siblings or [])
    files = [
        {
            "path": sibling.rfilename,
            "size": int(getattr(sibling, "size", 0) or 0),
        }
        for sibling in siblings
    ]
    audio_files = [
        row
        for row in files
        if row["path"].lower().endswith((".wav", ".flac", ".mp3", ".ogg", ".m4a"))
    ]
    readme = ""
    try:
        readme_path = hf_hub_download(repo_id=repo_id, repo_type="dataset", filename="README.md", token=token)
        readme = Path(readme_path).read_text(encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        readme = f"README access failed: {type(exc).__name__}: {exc}"

    access_probe = {
        "status": "no_audio_files",
        "filename": "",
        "error_type": "",
        "error": "",
    }
    if audio_files:
        first_audio = sorted(audio_files, key=lambda row: row["path"])[0]["path"]
        access_probe["filename"] = first_audio
        try:
            hf_hub_download(repo_id=repo_id, repo_type="dataset", filename=first_audio, token=token)
            access_probe["status"] = "ok"
        except Exception as exc:  # noqa: BLE001
            access_probe["status"] = "access_error"
            access_probe["error_type"] = type(exc).__name__
            access_probe["error"] = str(exc)[:1200]

    gated = getattr(info, "gated", "")
    access_blocked = access_probe["status"] != "ok"
    return {
        "repo_id": repo_id,
        "private": bool(getattr(info, "private", False)),
        "gated": gated,
        "downloads": getattr(info, "downloads", ""),
        "likes": getattr(info, "likes", ""),
        "hf_sha": getattr(info, "sha", ""),
        "last_modified": str(getattr(info, "last_modified", "")),
        "tags": list(info.tags or []),
        "license_tag": next((tag.split(":", 1)[1] for tag in (info.tags or []) if tag.startswith("license:")), ""),
        "file_count": len(files),
        "total_bytes": sum(row["size"] for row in files),
        "audio_file_count": len(audio_files),
        "audio_bytes": sum(row["size"] for row in audio_files),
        "audio_files": audio_files,
        "readme_claimed_hours": claimed_hours(readme),
        "readme_has_quality_claims": any(term in readme.lower() for term in ["snr", "dnsmos", "quality score", "squim"]),
        "access_probe": access_probe,
        "coverage_status": "gated_payload_access_blocked" if access_blocked else "payload_access_ok_needs_duration_audit",
        "fresh_hours": 0.0,
        "counted_clean_hours": 0.0,
        "blocking_gates": [
            "gated_payload_access" if access_blocked else "duration_decode_audit",
            "license_source_provenance",
            "text_or_transcript_availability",
            "dedupe",
            "human_listening",
            "packaging",
        ],
        "counting_rule": (
            "README claims and file metadata count 0 clean hours. Audio payload access, duration decode, "
            "dedupe, source/license policy, listening, and packaging must pass before any clean/TTS-base accounting."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--repo", action="append", dest="repos", default=None)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    rows = [audit_repo(api, repo_id, token) for repo_id in (args.repos or DEFAULT_REPOS)]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "repos": args.repos or DEFAULT_REPOS,
        "repo_count": len(rows),
        "metadata_visible_rows": len(rows),
        "payload_access_ok_rows": sum(1 for row in rows if row["access_probe"]["status"] == "ok"),
        "payload_access_blocked_rows": sum(1 for row in rows if row["access_probe"]["status"] != "ok"),
        "audio_file_count": sum(int(row["audio_file_count"]) for row in rows),
        "audio_bytes": sum(int(row["audio_bytes"]) for row in rows),
        "claimed_hours_total_metadata_only": round(
            sum(float(row["readme_claimed_hours"] or 0.0) for row in rows),
            6,
        ),
        "fresh_hours": 0.0,
        "counted_clean_hours": 0.0,
        "status": "gated_payload_access_blocked",
        "rows": rows,
        "counting_rule": (
            "These repos remain 0 counted. Dataset cards and file listings are visible, but current token access "
            "cannot download payload audio, so no duration, dedupe, listening, or packaging gates can be closed."
        ),
        "known_holes": [
            "Current HF token is not authorized for the audio payloads.",
            "README claimed hours are vendor metadata only, not verified local decoded duration.",
            "No transcripts are visible in the file listing; text-match and TTS pair suitability are unresolved.",
            "Call-center audio is conversational/telephony; TTS-base use requires explicit domain and privacy policy acceptance.",
        ],
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# InfoBay call-center access audit",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Repos: **{summary['repo_count']}**. Payload access OK: **{summary['payload_access_ok_rows']}**. Payload blocked: **{summary['payload_access_blocked_rows']}**. Counted clean hours: **0.0h**.",
        "",
        *table(
            ["Repo", "Gated", "Audio files", "Audio bytes", "Claimed h", "Access", "Blockers"],
            [
                [
                    row["repo_id"],
                    row["gated"],
                    row["audio_file_count"],
                    row["audio_bytes"],
                    row["readme_claimed_hours"],
                    row["access_probe"]["status"],
                    ",".join(row["blocking_gates"]),
                ]
                for row in rows
            ],
        ),
        "",
        "Counting rule: " + summary["counting_rule"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
