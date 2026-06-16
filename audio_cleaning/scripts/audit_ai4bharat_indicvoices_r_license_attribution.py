#!/usr/bin/env python3
"""Prepare IndicVoices-R license attribution evidence without accepting policy."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_RUNBOOK = CATALOG / "ai4bharat_indicvoices_r_gap_closure_runbook_20260613.json"
DEFAULT_INTERNAL_TEXT_UNIQUE = CATALOG / "k2_ai4bharat_indicvoices_r_internal_text_unique_manifest_20260614.json"
DEFAULT_PREFINAL_PACKAGE_AUDIT = CATALOG / "k2_ai4bharat_indicvoices_r_prefinal_package_audit_20260614.json"
DEFAULT_LISTENING_LABELS = (
    CATALOG / "k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614" / "listening_label_summary.json"
)
DEFAULT_OUT_JSON = CATALOG / "ai4bharat_indicvoices_r_license_attribution_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "ai4bharat_indicvoices_r_license_attribution_20260614.tsv"
DEFAULT_OUT_NOTICE = CATALOG / "ai4bharat_indicvoices_r_license_attribution_NOTICE_20260614.md"

LICENSE_NAME = "Creative Commons Attribution 4.0 International"
LICENSE_SPDX = "CC-BY-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def r6(value: Any) -> float:
    return round(float(value), 6)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--internal-text-unique", type=Path, default=DEFAULT_INTERNAL_TEXT_UNIQUE)
    parser.add_argument("--prefinal-package-audit", type=Path, default=DEFAULT_PREFINAL_PACKAGE_AUDIT)
    parser.add_argument("--listening-labels", type=Path, default=DEFAULT_LISTENING_LABELS)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-notice", type=Path, default=DEFAULT_OUT_NOTICE)
    args = parser.parse_args()

    runbook = read_json(args.runbook)
    internal_unique = read_json(args.internal_text_unique)
    package_audit = read_json(args.prefinal_package_audit)
    labels = read_json(args.listening_labels)

    candidate_rows = int(internal_unique["output_rows"])
    candidate_hours = r6(internal_unique["output_hours"])
    license_tag = runbook.get("license_tags", "")

    package_ready = (
        package_audit.get("status") == "ok"
        and int(package_audit.get("manifest_rows", 0)) == candidate_rows
        and r6(package_audit.get("duration_hours", 0)) == candidate_hours
        and int(package_audit.get("missing_audio_files", -1)) == 0
        and int(package_audit.get("absolute_audio_path_rows", -1)) == 0
    )
    attribution_ready = (
        runbook.get("repo_id") == "ai4bharat/indicvoices_r"
        and runbook.get("source_url") == "https://huggingface.co/datasets/ai4bharat/indicvoices_r"
        and license_tag == "license:cc-by-4.0"
        and package_ready
    )

    attribution_notice = (
        "This package includes derived candidate training metadata/audio references from "
        f"AI4Bharat IndicVoices-R Nepali ({runbook.get('source_url')}), licensed as "
        f"{LICENSE_NAME} ({LICENSE_URL}). The local candidate was filtered to Nepali rows, "
        "materialized to WAV for review/packaging, removed 9 exact accepted-text-overlap rows, "
        f"removed {internal_unique.get('dropped_rows', 0)} exact repeated-transcript surplus rows, "
        "and repackaged audio with relative paths. No endorsement by AI4Bharat or the original "
        "contributors is implied."
    )

    gates = [
        {
            "gate": "source_identity",
            "state": "closed" if runbook.get("repo_id") and runbook.get("source_url") else "blocking",
            "evidence": f"repo_id={runbook.get('repo_id')}; source_url={runbook.get('source_url')}",
        },
        {
            "gate": "license_tag",
            "state": "closed" if license_tag == "license:cc-by-4.0" else "blocking",
            "evidence": f"hf_license_tag={license_tag}; normalized_spdx={LICENSE_SPDX}",
        },
        {
            "gate": "attribution_notice",
            "state": "closed" if attribution_notice else "blocking",
            "evidence": f"notice_path={args.out_notice}",
        },
        {
            "gate": "prefinal_package_traceability",
            "state": "closed" if package_ready else "blocking",
            "evidence": (
                f"package_status={package_audit.get('status')}; rows={package_audit.get('manifest_rows')}; "
                f"hours={package_audit.get('duration_hours')}; missing_audio={package_audit.get('missing_audio_files')}; "
                f"absolute_paths={package_audit.get('absolute_audio_path_rows')}"
            ),
        },
        {
            "gate": "policy_decision",
            "state": "blocking",
            "evidence": "CC-BY-4.0 attribution evidence is prepared, but target training/release policy has not accepted it.",
        },
        {
            "gate": "human_listening_labels",
            "state": "blocking",
            "evidence": f"labeled={labels.get('labeled_rows')}; unlabeled={labels.get('unlabeled_rows')}; review_rows={labels.get('review_rows')}",
        },
    ]
    blocking_gates = [gate["gate"] for gate in gates if gate["state"] == "blocking"]

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "status": "attribution_ready_policy_decision_open" if attribution_ready else "attribution_incomplete",
        "counted_clean_hours": 0.0,
        "candidate_rows": candidate_rows,
        "candidate_hours": candidate_hours,
        "repo_id": runbook.get("repo_id"),
        "source_url": runbook.get("source_url"),
        "hf_license_tag": license_tag,
        "license_name": LICENSE_NAME,
        "license_spdx": LICENSE_SPDX,
        "license_url": LICENSE_URL,
        "gated": runbook.get("gated"),
        "attribution_ready": attribution_ready,
        "policy_decision_closed": False,
        "package_ready": package_ready,
        "prefinal_package_remote_root": package_audit.get("remote_root"),
        "prefinal_package_rows": package_audit.get("manifest_rows"),
        "prefinal_package_hours": package_audit.get("duration_hours"),
        "prefinal_package_missing_audio_files": package_audit.get("missing_audio_files"),
        "prefinal_package_absolute_audio_path_rows": package_audit.get("absolute_audio_path_rows"),
        "removed_accepted_text_overlap_rows": runbook.get("k2_text_overlap_drop_rows"),
        "removed_accepted_text_overlap_hours": runbook.get("k2_text_overlap_drop_hours"),
        "removed_internal_repeated_text_rows": internal_unique.get("dropped_rows"),
        "removed_internal_repeated_text_hours": internal_unique.get("dropped_hours"),
        "attribution_notice": attribution_notice,
        "notice_path": str(args.out_notice),
        "blocking_gates": blocking_gates,
        "known_holes": [
            "This is attribution/provenance readiness, not legal approval.",
            "Final release/training policy must explicitly accept CC-BY-4.0 obligations before counting hours.",
            "The attribution placement for any final dataset/model card/release artifact is not approved yet.",
            "Human listening labels are still open, so cleanliness is not accepted.",
        ],
        "counting_rule": (
            "This audit can close documentation scatter around license/provenance, but it does not count "
            "IndicVoices-R hours. Count remains 0 until policy_decision and human_listening_labels close."
        ),
        "source_artifacts": {
            "runbook": str(args.runbook),
            "internal_text_unique": str(args.internal_text_unique),
            "prefinal_package_audit": str(args.prefinal_package_audit),
            "listening_labels": str(args.listening_labels),
        },
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["gate", "state", "evidence"], delimiter="\t")
        writer.writeheader()
        writer.writerows(gates)
    args.out_notice.write_text(
        "# AI4Bharat IndicVoices-R Nepali Attribution Notice\n\n"
        f"{attribution_notice}\n\n"
        f"Candidate package: `{package_audit.get('remote_root')}`\n\n"
        "Counting status: 0h counted until license policy and human listening labels pass.\n",
        encoding="utf-8",
    )

    print(
        f"wrote {args.out_json} status={out['status']} "
        f"candidate_hours={candidate_hours} blocking_gates={','.join(blocking_gates)}"
    )


if __name__ == "__main__":
    main()
