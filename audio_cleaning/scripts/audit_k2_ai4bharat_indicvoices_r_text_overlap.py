#!/usr/bin/env python3
"""Audit exact text/source metadata overlap for materialized IndicVoices-R Nepali."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shlex
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_TRAIN_PROGRESS = CATALOG / "k2_ai4bharat_indicvoices_r_materialization_progress_20260613.json"
DEFAULT_TEST_MATERIALIZATION = CATALOG / "k2_ai4bharat_indicvoices_r_test_materialization_20260613.json"
DEFAULT_ACCEPTED_JSONL_ROOT = CATALOG / "hf_jsonl" / "clean" / "v1"
DEFAULT_OUT_JSON = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_20260614.json"
DEFAULT_OUT_TSV = CATALOG / "k2_ai4bharat_indicvoices_r_text_overlap_20260614.tsv"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"

SPACE_RE = re.compile(r"\s+")


def norm_text(value: Any) -> str:
    return SPACE_RE.sub(" ", str(value or "").strip())


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def duration(row: dict[str, Any]) -> float:
    for key in ("duration", "header_duration", "duration_sec", "audio_duration"):
        if row.get(key) in (None, ""):
            continue
        try:
            return float(row[key])
        except (TypeError, ValueError):
            continue
    return 0.0


def accepted_indexes(root: Path) -> tuple[dict[str, list[dict[str, str]]], dict[str, int]]:
    by_text: dict[str, list[dict[str, str]]] = defaultdict(list)
    counts: Counter[str] = Counter()
    for path in sorted(root.glob("*/*.jsonl")):
        dataset = path.parent.name
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                counts[dataset] += 1
                for key in ("text", "reference_text", "source_reference_text_raw"):
                    text = norm_text(row.get(key))
                    if text:
                        by_text[text].append(
                            {
                                "dataset": dataset,
                                "id": str(row.get("id") or ""),
                                "field": key,
                            }
                        )
    return by_text, dict(counts)


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
    remote = "bash -lc " + shlex.quote(remote_script)
    return [
        "sshpass",
        "-p",
        password,
        "ssh",
        "-o",
        "PubkeyAuthentication=no",
        "-o",
        "PreferredAuthentications=password",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        host,
        remote,
    ]


def stream_remote_manifests(host: str, password: str, manifests: list[str]) -> list[dict[str, Any]]:
    manifests_json = json.dumps(manifests, ensure_ascii=True)
    code = f"""
import json
from pathlib import Path
manifests = json.loads({manifests_json!r})
for manifest in manifests:
    path = Path(manifest)
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                row = json.loads(line)
                row["_manifest_path"] = str(path)
                print(json.dumps(row, ensure_ascii=False))
"""
    proc = subprocess.run(
        ssh_command(host, password, "python3 -c " + shlex.quote(code)),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 IndicVoices text-overlap audit failed: {proc.stderr.strip()}")
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def write_tsv(path: Path, hits: list[dict[str, Any]]) -> None:
    fields = [
        "indic_id",
        "indic_field",
        "accepted_dataset",
        "accepted_id",
        "accepted_field",
        "duration",
        "split",
        "scenario",
        "speaker_id",
        "text",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in hits])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-progress", type=Path, default=DEFAULT_TRAIN_PROGRESS)
    parser.add_argument("--test-materialization", type=Path, default=DEFAULT_TEST_MATERIALIZATION)
    parser.add_argument("--accepted-jsonl-root", type=Path, default=DEFAULT_ACCEPTED_JSONL_ROOT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    train = read_json(args.train_progress)
    test = read_json(args.test_materialization)
    manifests = [chunk["manifest_path"] for chunk in train["chunks"] if chunk.get("status") == "ok"]
    manifests.append(test["manifest_path"])
    accepted_by_text, accepted_counts = accepted_indexes(args.accepted_jsonl_root)
    rows = stream_remote_manifests(args.host, args.password, manifests)

    hits: list[dict[str, Any]] = []
    internal_text_counts: Counter[str] = Counter()
    internal_text_duration: Counter[str] = Counter()
    split_counts: Counter[str] = Counter()
    scenario_counts: Counter[str] = Counter()
    gender_counts: Counter[str] = Counter()
    speaker_counts: Counter[str] = Counter()
    total_seconds = 0.0

    for row in rows:
        row_duration = duration(row)
        total_seconds += row_duration
        split_counts[str(row.get("split") or "")] += 1
        scenario_counts[str(row.get("scenario") or "")] += 1
        gender_counts[str(row.get("gender") or "")] += 1
        speaker = str(row.get("speaker_id") or "")
        if speaker:
            speaker_counts[speaker] += 1
        indic_id = str(row.get("id") or "")
        for field in ("text", "normalized", "verbatim"):
            text = norm_text(row.get(field))
            if not text:
                continue
            if field == "text":
                internal_text_counts[text] += 1
                internal_text_duration[text] += row_duration
            for accepted in accepted_by_text.get(text, []):
                hits.append(
                    {
                        "indic_id": indic_id,
                        "indic_field": field,
                        "accepted_dataset": accepted["dataset"],
                        "accepted_id": accepted["id"],
                        "accepted_field": accepted["field"],
                        "duration": row_duration,
                        "split": row.get("split") or "",
                        "scenario": row.get("scenario") or "",
                        "speaker_id": speaker,
                        "text": text[:500],
                    }
                )

    duplicate_texts = [
        {
            "text": text[:500],
            "rows": count,
            "surplus_rows": count - 1,
            "duration_hours": round(internal_text_duration[text] / 3600.0, 6),
        }
        for text, count in internal_text_counts.items()
        if count > 1
    ]
    duplicate_texts.sort(key=lambda row: (-int(row["rows"]), row["text"]))
    duplicate_surplus_rows = sum(int(row["surplus_rows"]) for row in duplicate_texts)
    hit_indic_ids = {hit["indic_id"] for hit in hits}
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "AI4Bharat_IndicVoices_R_Nepali",
        "host": args.host,
        "status": "ok_no_exact_text_overlap" if not hits else "exact_text_overlap_found",
        "method": "Scanned materialized k2 manifests and compared exact normalized text fields against local accepted clean JSONLs.",
        "manifest_count": len(manifests),
        "rows": len(rows),
        "duration_hours": round(total_seconds / 3600.0, 6),
        "accepted_jsonl_datasets": accepted_counts,
        "accepted_unique_texts": len(accepted_by_text),
        "exact_text_overlap_hits": len(hits),
        "exact_text_overlap_indic_rows": len(hit_indic_ids),
        "exact_text_overlap_duration_hours": round(
            sum(duration(row) for row in rows if str(row.get("id") or "") in hit_indic_ids) / 3600.0,
            6,
        ),
        "internal_duplicate_text_groups": len(duplicate_texts),
        "internal_duplicate_text_surplus_rows": duplicate_surplus_rows,
        "internal_duplicate_text_examples": duplicate_texts[:20],
        "split_counts": dict(split_counts),
        "scenario_counts": dict(scenario_counts),
        "gender_counts": dict(gender_counts),
        "unique_speakers": len(speaker_counts),
        "top_speakers": [{"speaker_id": key, "rows": value} for key, value in speaker_counts.most_common(20)],
        "hits_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "Exact text/source overlap audit counts 0 clean hours. It closes exact transcript overlap against local accepted clean JSONLs only; listening labels and final packaging remain required.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, hits[:10000])
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
