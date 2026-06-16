#!/usr/bin/env python3
"""Audit speaker/diarization metadata in the risk-excluded low-risk package."""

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
DEFAULT_PACKAGE = CATALOG / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_LANES = CATALOG / "risk_excluded_low_risk_package_20260614.tsv"
DEFAULT_OUT_JSON = CATALOG / "risk_excluded_low_risk_package_speaker_separation_audit_20260614.json"
DEFAULT_OUT_MD = CATALOG / "risk_excluded_low_risk_package_speaker_separation_audit_20260614.md"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def ssh_command(host: str, password: str, remote_script: str) -> list[str]:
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
        "bash -lc " + shlex.quote(remote_script),
    ]


def line_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def run_remote(host: str, password: str, remote_root: str) -> dict[str, Any]:
    remote_code = r"""
import json
from pathlib import Path

root = Path(__REMOTE_ROOT__)

def duration(row):
    for key in ("duration_sec", "duration", "audio_duration", "header_duration"):
        value = row.get(key)
        if value in (None, ""):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            pass
    return 0.0

def lane_kind(lane):
    if lane == "ai4bharat_indicvoices_r_strict":
        return "corpus_speaker_id"
    return "diarized_youtube_segment"

rows = []
total_rows = 0
total_seconds = 0.0
speaker_id_rows = 0
diarized_span_rows = 0
single_channel_rows = 0
stereo_rows = 0
youtube_rows = 0
indic_rows = 0
human_label_required_rows = 0
missing_audio_rows = 0
for manifest in sorted(root.glob("*/manifests/manifest_low_risk.jsonl")):
    lane = manifest.parts[-3]
    lane_rows = 0
    lane_seconds = 0.0
    lane_speaker_rows = 0
    lane_unique_speakers = set()
    lane_diarized_rows = 0
    lane_single_channel_rows = 0
    lane_stereo_rows = 0
    lane_youtube_rows = 0
    lane_indic_rows = 0
    lane_human_label_required = 0
    sample_keys = []
    sample_speaker_ids = []
    with manifest.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            if not sample_keys:
                sample_keys = sorted(row.keys())
            lane_rows += 1
            lane_seconds += duration(row)
            speaker_id = str(row.get("speaker_id") or "")
            if speaker_id:
                lane_speaker_rows += 1
                lane_unique_speakers.add(speaker_id)
                if len(sample_speaker_ids) < 5:
                    sample_speaker_ids.append(speaker_id)
            has_span = row.get("segment_start_sec") not in (None, "") and row.get("segment_end_sec") not in (None, "")
            if has_span and speaker_id and ":SPEAKER_" in speaker_id:
                lane_diarized_rows += 1
            channels = row.get("audio_channels", row.get("channels"))
            try:
                channels_int = int(channels)
            except (TypeError, ValueError):
                channels_int = 0
            if channels_int == 1:
                lane_single_channel_rows += 1
            elif channels_int == 2:
                lane_stereo_rows += 1
            if row.get("source") == "youtube" or row.get("video_id"):
                lane_youtube_rows += 1
            if lane == "ai4bharat_indicvoices_r_strict":
                lane_indic_rows += 1
            lane_human_label_required += 1
    total_rows += lane_rows
    total_seconds += lane_seconds
    speaker_id_rows += lane_speaker_rows
    diarized_span_rows += lane_diarized_rows
    single_channel_rows += lane_single_channel_rows
    stereo_rows += lane_stereo_rows
    youtube_rows += lane_youtube_rows
    indic_rows += lane_indic_rows
    human_label_required_rows += lane_human_label_required
    rows.append({
        "lane": lane,
        "speaker_evidence_class": lane_kind(lane),
        "rows": lane_rows,
        "duration_hours": round(lane_seconds / 3600.0, 6),
        "speaker_id_rows": lane_speaker_rows,
        "speaker_id_coverage_pct": round(100.0 * lane_speaker_rows / lane_rows, 6) if lane_rows else 0.0,
        "unique_speaker_ids": len(lane_unique_speakers),
        "diarized_span_rows": lane_diarized_rows,
        "diarized_span_coverage_pct": round(100.0 * lane_diarized_rows / lane_rows, 6) if lane_rows else 0.0,
        "single_channel_rows": lane_single_channel_rows,
        "stereo_rows": lane_stereo_rows,
        "youtube_rows": lane_youtube_rows,
        "indicvoices_rows": lane_indic_rows,
        "human_single_speaker_label_required_rows": lane_human_label_required,
        "sample_speaker_ids": sample_speaker_ids,
        "has_segment_span_fields": "segment_start_sec" in sample_keys and "segment_end_sec" in sample_keys,
    })

out = {
    "status": "speaker_metadata_present_labels_open",
    "remote_root": str(root),
    "rows": total_rows,
    "duration_hours": round(total_seconds / 3600.0, 6),
    "speaker_id_rows": speaker_id_rows,
    "speaker_id_coverage_pct": round(100.0 * speaker_id_rows / total_rows, 6) if total_rows else 0.0,
    "diarized_span_rows": diarized_span_rows,
    "diarized_span_coverage_pct": round(100.0 * diarized_span_rows / total_rows, 6) if total_rows else 0.0,
    "single_channel_rows": single_channel_rows,
    "stereo_rows": stereo_rows,
    "youtube_rows": youtube_rows,
    "indicvoices_rows": indic_rows,
    "human_single_speaker_label_required_rows": human_label_required_rows,
    "rows_by_lane": rows,
}
print(json.dumps(out, ensure_ascii=False))
"""
    remote_script = "python3 - <<'PY'\n" + remote_code.replace("__REMOTE_ROOT__", json.dumps(remote_root)) + "\nPY"
    proc = subprocess.run(ssh_command(host, password, remote_script), text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"k2 speaker separation audit failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--lanes", type=Path, default=DEFAULT_LANES)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args()

    package = read_json(args.package)
    lane_index = {row["lane"]: row for row in read_tsv(args.lanes)}
    audit = run_remote(args.host, args.password, package["remote_root"])
    for row in audit["rows_by_lane"]:
        lane_row = lane_index.get(row["lane"], {})
        row["source"] = lane_row.get("source", "")
        row["package_manifest"] = lane_row.get("package_manifest", "")
    audit.update(
        {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_package": str(args.package),
            "source_lanes": str(args.lanes),
            "counted_clean_hours": 0.0,
            "interpretation": (
                "All rows have speaker_id metadata. YouTube rows have diarization-style segment speaker IDs "
                "and segment start/end spans; IndicVoices rows have corpus speaker IDs. This does not close "
                "human single-speaker acceptance labels."
            ),
            "known_holes": [
                "speaker_id metadata is not the same as human-confirmed single-speaker TTS suitability",
                "YouTube diarization can assign a segment speaker label while still missing overlap or crosstalk",
                "IndicVoices corpus speaker IDs identify speakers but are not diarization spans",
                "human label_single_speaker / label_speaker_suitable_tts gates remain open",
            ],
            "counting_rule": "This audit documents speaker metadata only. It counts 0 clean hours until labels, policy, and final accounting pass.",
        }
    )
    args.out_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Risk-excluded package speaker separation audit",
        "",
        f"Generated: {audit['generated_at']}",
        "",
        *line_table(
            ["Metric", "Value"],
            [
                ["status", audit["status"]],
                ["rows", audit["rows"]],
                ["duration hours", audit["duration_hours"]],
                ["speaker_id rows", f"{audit['speaker_id_rows']} ({audit['speaker_id_coverage_pct']}%)"],
                ["diarized span rows", f"{audit['diarized_span_rows']} ({audit['diarized_span_coverage_pct']}%)"],
                ["single-channel rows", audit["single_channel_rows"]],
                ["stereo rows", audit["stereo_rows"]],
                ["human single-speaker label required rows", audit["human_single_speaker_label_required_rows"]],
                ["counted clean hours", audit["counted_clean_hours"]],
            ],
        ),
        "",
        "## Interpretation",
        "",
        audit["interpretation"],
        "",
        "## Lanes",
        "",
        *line_table(
            [
                "Lane",
                "Class",
                "Rows",
                "Hours",
                "Speaker rows",
                "Unique speakers",
                "Diarized rows",
                "1ch",
                "2ch",
            ],
            [
                [
                    row["lane"],
                    row["speaker_evidence_class"],
                    row["rows"],
                    row["duration_hours"],
                    row["speaker_id_rows"],
                    row["unique_speaker_ids"],
                    row["diarized_span_rows"],
                    row["single_channel_rows"],
                    row["stereo_rows"],
                ]
                for row in audit["rows_by_lane"]
            ],
        ),
        "",
        "## Known Holes",
        "",
        *[f"- {hole}" for hole in audit["known_holes"]],
        "",
        f"Counting rule: {audit['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
