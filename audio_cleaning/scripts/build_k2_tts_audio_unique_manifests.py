#!/usr/bin/env python3
"""Build k2 audio-unique TTS silver manifests by applying exact duplicate drops."""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_REFERENCES = CATALOG / "k2_tts_handoff_audio_reference_audit_20260613.json"
DEFAULT_DROP_PLAN = CATALOG / "k2_tts_exact_duplicate_drop_plan_20260613.json"
DEFAULT_OUT_JSON = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.json"
DEFAULT_OUT_TSV = CATALOG / "k2_tts_audio_unique_manifest_build_20260613.tsv"

DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/tts_handoffs_audio_unique_20260613"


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


def run_remote(host: str, password: str, remote_script: str) -> str:
    proc = subprocess.run(
        ssh_command(host, password, remote_script),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"k2 audio-unique manifest build failed with code {proc.returncode}: {proc.stderr.strip()}")
    return proc.stdout


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_tsv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "lane",
        "source_manifest",
        "output_manifest",
        "source_rows",
        "dropped_rows",
        "output_rows",
        "source_hours",
        "dropped_hours",
        "output_hours",
        "status",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in fields} for row in rows])


def remote_python(manifests: list[dict[str, Any]], drop_rows: list[dict[str, Any]], remote_root: str) -> str:
    manifest_json = json.dumps(manifests, ensure_ascii=True)
    drop_json = json.dumps(drop_rows, ensure_ascii=True)
    code = f"""
import json
from pathlib import Path

manifests = json.loads({manifest_json!r})
drop_rows = json.loads({drop_json!r})
remote_root = Path({remote_root!r})

drops_by_lane = {{}}
for row in drop_rows:
    lane = str(row.get("lane") or "")
    line = int(row.get("manifest_line") or 0)
    audio_path = str(row.get("audio_path") or "")
    drops_by_lane.setdefault(lane, {{}})[line] = audio_path

def duration(row):
    for key in ("duration_sec", "duration", "audio_duration"):
        try:
            return float(row.get(key) or 0.0)
        except (TypeError, ValueError):
            continue
    return 0.0

rows = []
for item in manifests:
    lane = item["lane"]
    src = Path(item["manifest_path"])
    out_dir = remote_root / lane
    out_dir.mkdir(parents=True, exist_ok=True)
    out_manifest = out_dir / "manifest_keep_dedup_text_clean_audio_unique.jsonl"
    summary_path = out_dir / "audio_unique_manifest_summary.json"
    lane_drops = drops_by_lane.get(lane, {{}})
    source_rows = 0
    output_rows = 0
    dropped_rows = 0
    source_seconds = 0.0
    output_seconds = 0.0
    dropped_seconds = 0.0
    drop_mismatches = []
    with src.open("r", encoding="utf-8") as fin, out_manifest.open("w", encoding="utf-8") as fout:
        for line_no, line in enumerate(fin, 1):
            if not line.strip():
                continue
            source_rows += 1
            row = json.loads(line)
            seconds = duration(row)
            source_seconds += seconds
            audio_path = str(row.get("audio_path") or row.get("audio_filepath") or row.get("path") or "")
            if line_no in lane_drops:
                dropped_rows += 1
                dropped_seconds += seconds
                if lane_drops[line_no] and lane_drops[line_no] != audio_path:
                    drop_mismatches.append({{"line": line_no, "expected": lane_drops[line_no], "found": audio_path}})
                continue
            output_rows += 1
            output_seconds += seconds
            fout.write(json.dumps(row, ensure_ascii=False) + "\\n")
    summary = {{
        "lane": lane,
        "source_manifest": str(src),
        "output_manifest": str(out_manifest),
        "source_rows": source_rows,
        "dropped_rows": dropped_rows,
        "output_rows": output_rows,
        "source_hours": round(source_seconds / 3600.0, 6),
        "dropped_hours": round(dropped_seconds / 3600.0, 6),
        "output_hours": round(output_seconds / 3600.0, 6),
        "drop_mismatches": drop_mismatches[:20],
        "drop_mismatch_rows": len(drop_mismatches),
    }}
    summary["status"] = "ok" if summary["drop_mismatch_rows"] == 0 else "drop_mismatch"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    rows.append(summary)

total = {{
    "remote_root": str(remote_root),
    "lane_count": len(rows),
    "source_rows": sum(row["source_rows"] for row in rows),
    "dropped_rows": sum(row["dropped_rows"] for row in rows),
    "output_rows": sum(row["output_rows"] for row in rows),
    "source_hours": round(sum(row["source_hours"] for row in rows), 6),
    "dropped_hours": round(sum(row["dropped_hours"] for row in rows), 6),
    "output_hours": round(sum(row["output_hours"] for row in rows), 6),
    "rows": rows,
}}
total["status"] = "ok" if all(row["status"] == "ok" for row in rows) else "drop_mismatch"
print(json.dumps(total, ensure_ascii=False, indent=2))
"""
    return "python3 -c " + shlex.quote(code)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--references", type=Path, default=DEFAULT_REFERENCES)
    parser.add_argument("--drop-plan", type=Path, default=DEFAULT_DROP_PLAN)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    args = parser.parse_args()

    references = read_json(args.references)
    drop_plan = read_json(args.drop_plan)
    manifests = [
        {
            "lane": row["lane"],
            "manifest_path": row["manifest_path"],
            "source_rows": row["manifest_rows"],
            "source_hours": row["duration_hours"],
        }
        for row in references.get("rows", [])
    ]
    drop_rows = [row for row in drop_plan.get("rows", []) if row.get("action") == "drop_exact_pcm_duplicate"]
    remote_out = run_remote(args.host, args.password, remote_python(manifests, drop_rows, args.remote_root))
    remote_summary = json.loads(remote_out)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_references": str(args.references),
        "source_drop_plan": str(args.drop_plan),
        "host": args.host,
        "remote_root": remote_summary["remote_root"],
        "status": remote_summary["status"],
        "lane_count": remote_summary["lane_count"],
        "source_rows": remote_summary["source_rows"],
        "dropped_rows": remote_summary["dropped_rows"],
        "output_rows": remote_summary["output_rows"],
        "source_hours": remote_summary["source_hours"],
        "dropped_hours": remote_summary["dropped_hours"],
        "output_hours": remote_summary["output_hours"],
        "rows": remote_summary["rows"],
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "counting_rule": "These audio-unique manifests apply exact PCM duplicate drops only. They are staging inputs for final TTS packaging, not final TTS-base acceptance without listening labels.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_tsv(args.out_tsv, summary["rows"])
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
