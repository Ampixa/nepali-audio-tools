#!/usr/bin/env python3
"""Write provenance/license matrix for HF machine-clean routing candidates."""

from __future__ import annotations

import argparse
import csv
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
DEFAULT_MACHINE_CLEAN = CATALOG / "hf_machine_clean_candidate_summary_20260614.json"
DEFAULT_CROSS_SOURCE = CATALOG / "hf_machine_clean_cross_source_audio_unique_20260614.json"
DEFAULT_LEAD_COVERAGE = CATALOG / "hf_lead_coverage_matrix_20260614.json"
DEFAULT_LICENSE = CATALOG / "hf_public_fallback_license_provenance_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "hf_machine_clean_provenance_matrix_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "hf_machine_clean_provenance_matrix_20260614.tsv"
DEFAULT_OUT_MD = CATALOG / "hf_machine_clean_provenance_matrix_20260614.md"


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


def readme_signals(readme: str) -> dict[str, Any]:
    body = markdown_body(readme)
    low = body.lower()
    return {
        "readme_bytes": len(readme.encode("utf-8")),
        "readme_mentions_youtube_or_podcast": bool(re.search(r"youtube|podcast", low)),
        "readme_mentions_source": bool(re.search(r"source|recorded|recording|collected|dataset", low)),
        "readme_mentions_license": bool(re.search(r"license|cc-by|creative commons|mit", low)),
        "readme_mentions_rights_or_consent": bool(re.search(r"rights|consent|permission|release", low)),
        "readme_mentions_attribution": bool(re.search(r"attribution|citation|cite|credit", low)),
        "readme_has_url": bool(re.search(r"https?://", body)),
    }


def get_readme(fs: HfFileSystem, repo_id: str) -> tuple[str, str]:
    for name in ["README.md", "readme.md", "README.MD"]:
        try:
            with fs.open(f"datasets/{repo_id}/{name}", "r") as f:
                return f.read(), name
        except Exception:  # noqa: BLE001
            continue
    return "", ""


def license_from_info(info: Any) -> tuple[str, str]:
    tags = list(getattr(info, "tags", None) or [])
    tag_license = next((tag.split(":", 1)[1] for tag in tags if tag.startswith("license:")), "")
    card = getattr(info, "cardData", None)
    value = card_value(card, "license")
    card_license = value if isinstance(value, str) else ""
    if card_license:
        return card_license, "card"
    if tag_license:
        return tag_license, "tag"
    return "", "missing"


def provenance_status(license_value: str, signals: dict[str, Any], selected_hours: float) -> tuple[str, str]:
    if selected_hours <= 0:
        return "not_selected_after_cross_source_audio_dedupe", "0 selected machine-clean hours after cross-source audio dedupe"
    if not license_value:
        return "blocked_missing_license", "no HF license tag/card license"
    if not signals.get("readme_mentions_source") or not signals.get("readme_has_url"):
        return "blocked_upstream_source_incomplete", "license exists but README/card does not give enough upstream source detail"
    if not signals.get("readme_mentions_rights_or_consent") and not signals.get("readme_mentions_attribution"):
        return "policy_review_source_rights_ambiguous", "source exists but rights/attribution chain is not explicit"
    return "source_license_evidence_present_policy_still_required", "source/license evidence present; final policy/listening/packaging still required"


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "repo_id",
        "selected_hours",
        "selected_rows",
        "license",
        "license_source",
        "provenance_status",
        "primary_blocker",
        "counted_clean_hours",
        "readme_mentions_source",
        "readme_has_url",
        "readme_mentions_rights_or_consent",
        "readme_mentions_attribution",
        "hole",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN_FILE)
    parser.add_argument("--machine-clean", type=Path, default=DEFAULT_MACHINE_CLEAN)
    parser.add_argument("--cross-source", type=Path, default=DEFAULT_CROSS_SOURCE)
    parser.add_argument("--lead-coverage", type=Path, default=DEFAULT_LEAD_COVERAGE)
    parser.add_argument("--license", type=Path, default=DEFAULT_LICENSE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    token = read_token(args.token_file)
    api = HfApi(token=token)
    fs = HfFileSystem(token=token)
    machine_clean = read_json(args.machine_clean)
    cross_source = read_json(args.cross_source)
    lead_coverage = read_json(args.lead_coverage)
    license_provenance = read_json(args.license)
    lead_by_repo = {row["repo_id"]: row for row in lead_coverage.get("rows", [])}
    license_by_repo = {row["repo_id"]: row for row in license_provenance.get("rows", [])}

    rows: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    blocker_hours: Counter[str] = Counter()
    for cross_row in cross_source.get("rows", []):
        repo_id = cross_row["repo_id"]
        info = api.dataset_info(repo_id, token=token, files_metadata=False)
        readme, readme_name = get_readme(fs, repo_id)
        signals = readme_signals(readme) if readme else {
            "readme_bytes": 0,
            "readme_mentions_youtube_or_podcast": False,
            "readme_mentions_source": False,
            "readme_mentions_license": False,
            "readme_mentions_rights_or_consent": False,
            "readme_mentions_attribution": False,
            "readme_has_url": False,
        }
        license_value, license_source = license_from_info(info)
        if not license_value and repo_id in license_by_repo:
            license_value = license_by_repo[repo_id].get("license", "")
            license_source = license_by_repo[repo_id].get("license_source", "missing")
        selected_hours = round(float(cross_row["selected_hours"]), 6)
        status, hole = provenance_status(license_value, signals, selected_hours)
        primary_blocker = status
        if selected_hours > 0 and status.startswith("source_license"):
            primary_blocker = "listening_packaging_policy"
        status_counts[status] += 1
        blocker_hours[primary_blocker] += selected_hours
        lead = lead_by_repo.get(repo_id, {})
        rows.append(
            {
                "repo_id": repo_id,
                "selected_rows": int(cross_row["selected_rows"]),
                "selected_hours": selected_hours,
                "input_hours": round(float(cross_row["input_hours"]), 6),
                "dropped_duplicate_hours": round(float(cross_row["dropped_duplicate_hours"]), 6),
                "license": license_value,
                "license_source": license_source,
                "private": bool(getattr(info, "private", False)),
                "gated": getattr(info, "gated", ""),
                "downloads": getattr(info, "downloads", ""),
                "likes": getattr(info, "likes", ""),
                "readme_name": readme_name,
                **signals,
                "coverage_status": lead.get("coverage_status", ""),
                "lead_primary_blockers": lead.get("primary_blockers", ""),
                "provenance_status": status,
                "primary_blocker": primary_blocker,
                "hole": hole,
                "counted_clean_hours": 0.0,
            }
        )

    selected_hours_total = round(sum(row["selected_hours"] for row in rows), 6)
    missing_license_hours = round(
        sum(row["selected_hours"] for row in rows if row["provenance_status"] == "blocked_missing_license"),
        6,
    )
    upstream_incomplete_hours = round(
        sum(row["selected_hours"] for row in rows if row["provenance_status"] == "blocked_upstream_source_incomplete"),
        6,
    )
    rights_ambiguous_hours = round(
        sum(row["selected_hours"] for row in rows if row["provenance_status"] == "policy_review_source_rights_ambiguous"),
        6,
    )
    policy_ready_hours = round(
        sum(
            row["selected_hours"]
            for row in rows
            if row["provenance_status"] == "source_license_evidence_present_policy_still_required"
        ),
        6,
    )
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_hf_machine_clean_provenance_matrix_not_acceptance",
        "token_source": str(args.token_file),
        "token_present": bool(token),
        "repo_count": len(rows),
        "selected_rows": int(cross_source["selected_rows"]),
        "selected_hours": selected_hours_total,
        "missing_license_selected_hours": missing_license_hours,
        "upstream_source_incomplete_selected_hours": upstream_incomplete_hours,
        "source_rights_ambiguous_selected_hours": rights_ambiguous_hours,
        "source_license_evidence_present_selected_hours": policy_ready_hours,
        "counted_clean_hours": 0.0,
        "status_counts": dict(status_counts),
        "primary_blocker_hours": {key: round(value, 6) for key, value in sorted(blocker_hours.items())},
        "rows": rows,
        "counting_rule": (
            "This matrix only classifies HF machine-clean routing candidates by source/license evidence. "
            "Selected hours remain 0 counted until source policy, listening/QC, packaging, and final acceptance close."
        ),
        "known_holes": [
            "HF README/license evidence may not prove upstream audio rights.",
            "Machine-clean status only means local audio metrics did not flag risk; it is not human TTS acceptance.",
            "Rows with 0 selected hours are retained for dedupe traceability but cannot close the gap.",
            "This does not replace final package-level accounting.",
        ],
        "source_artifacts": {
            "machine_clean": str(args.machine_clean),
            "cross_source": str(args.cross_source),
            "lead_coverage": str(args.lead_coverage),
            "license": str(args.license),
        },
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }

    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, rows)
    md = [
        "# HF Machine-Clean Provenance Matrix",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Selected machine-clean audio-unique hours: **{summary['selected_hours']}h** over **{summary['repo_count']}** repos. Counted clean hours: **0.0h**.",
        f"Missing-license selected hours: **{summary['missing_license_selected_hours']}h**. Upstream-source-incomplete selected hours: **{summary['upstream_source_incomplete_selected_hours']}h**. Source-rights-ambiguous selected hours: **{summary['source_rights_ambiguous_selected_hours']}h**. Source/license-evidence-present selected hours: **{summary['source_license_evidence_present_selected_hours']}h**.",
        "",
        "## Repos",
        "",
        *line_table(
            ["Repo", "Selected h", "License", "Status", "Primary blocker", "Hole"],
            [
                [
                    row["repo_id"],
                    row["selected_hours"],
                    row["license"] or "missing",
                    row["provenance_status"],
                    row["primary_blocker"],
                    row["hole"],
                ]
                for row in rows
            ],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in summary["known_holes"]],
        "",
        f"TSV: `{summary['out_tsv']}`",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_tsv)
    print(args.out_md)


if __name__ == "__main__":
    main()
