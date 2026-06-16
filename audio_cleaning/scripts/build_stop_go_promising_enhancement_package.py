#!/usr/bin/env python3
"""Package stop/go rows that are promising for stronger enhancement follow-up."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PROBE_TSV = CATALOG / "stop_go_stronger_noise_probe_20260614.tsv"
DEFAULT_PROBE_JSON = CATALOG / "stop_go_stronger_noise_probe_20260614.json"
DEFAULT_STOP_GO_REVIEW = CATALOG / "single_human_stop_go_review_20260614" / "single_human_stop_go_review_sheet.tsv"
DEFAULT_OUT_DIR = CATALOG / "stop_go_promising_enhancement_package_20260614"
DEFAULT_OUT_JSON = CATALOG / "stop_go_promising_enhancement_package_20260614.json"
DEFAULT_OUT_MD = CATALOG / "stop_go_promising_enhancement_package_20260614.md"
DEFAULT_REMOTE_ROOT = "/Volumes/T9/asr_work/stop_go_promising_enhancement_package_20260614"
PROMISING_CLASS = "enhancement_probe_promising_needs_asr_artifact_check"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_tsv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return cleaned[:140] or "audio"


def h(seconds_or_hours: float) -> float:
    return round(seconds_or_hours, 6)


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def runner_script() -> str:
    return r'''#!/usr/bin/env python3
"""Run noisereduce on packaged promising rows and write a manifest.

This runner requires noisereduce, soundfile, and numpy in the active Python.
It intentionally writes derived audio under enhanced_noisereduce/ and never
overwrites raw package audio.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import noisereduce as nr
import numpy as np
import soundfile as sf


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def dbfs(value: float) -> float:
    if value <= 1e-12:
        return -120.0
    return 20.0 * np.log10(value)


def metrics(path: Path) -> dict:
    data, sr = sf.read(path, dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    abs_data = np.abs(data)
    rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
    peak = float(np.max(abs_data)) if len(data) else 0.0
    return {
        "sample_rate": int(sr),
        "duration_sec": round(len(data) / sr, 6) if sr else 0.0,
        "rms_dbfs": round(float(dbfs(rms)), 3),
        "peak_dbfs": round(float(dbfs(peak)), 3),
        "silence_ratio": round(float(np.mean(abs_data < 1e-4)) if len(data) else 1.0, 6),
        "clipping_ratio": round(float(np.mean(abs_data >= 0.999)) if len(data) else 0.0, 8),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path("manifest.jsonl"))
    parser.add_argument("--out-dir", type=Path, default=Path("enhanced_noisereduce"))
    parser.add_argument("--out-json", type=Path, default=Path("noisereduce_probe_summary.json"))
    parser.add_argument("--out-tsv", type=Path, default=Path("noisereduce_probe_rows.tsv"))
    parser.add_argument("--prop-decrease", type=float, default=0.85)
    parser.add_argument("--stationary", action="store_true")
    args = parser.parse_args()

    rows = read_jsonl(args.manifest)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_rows = []
    for row in rows:
        src = Path(row["package_audio_file"])
        if not src.is_absolute():
            src = args.manifest.parent / src
        dst = args.out_dir / src.name
        data, sample_rate = sf.read(src, always_2d=True)
        reduced = nr.reduce_noise(
            y=data.T,
            sr=sample_rate,
            stationary=args.stationary,
            prop_decrease=args.prop_decrease,
        ).T
        sf.write(dst, reduced, sample_rate, subtype="PCM_16")
        raw_metrics = metrics(src)
        enhanced_metrics = metrics(dst)
        out = dict(row)
        out.update({
            "enhanced_audio_file": str(dst),
            "raw_rms_dbfs": raw_metrics["rms_dbfs"],
            "enhanced_rms_dbfs": enhanced_metrics["rms_dbfs"],
            "rms_delta_db": round(enhanced_metrics["rms_dbfs"] - raw_metrics["rms_dbfs"], 3),
            "raw_peak_dbfs": raw_metrics["peak_dbfs"],
            "enhanced_peak_dbfs": enhanced_metrics["peak_dbfs"],
            "raw_silence_ratio": raw_metrics["silence_ratio"],
            "enhanced_silence_ratio": enhanced_metrics["silence_ratio"],
            "silence_delta": round(enhanced_metrics["silence_ratio"] - raw_metrics["silence_ratio"], 6),
            "raw_clipping_ratio": raw_metrics["clipping_ratio"],
            "enhanced_clipping_ratio": enhanced_metrics["clipping_ratio"],
        })
        out_rows.append(out)

    fields = list(out_rows[0].keys()) if out_rows else []
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(out_rows)
    summary = {
        "status": "completed_noisereduce_probe_not_acceptance",
        "rows": len(out_rows),
        "out_dir": str(args.out_dir),
        "out_tsv": str(args.out_tsv),
        "counted_clean_hours": 0.0,
        "policy": "Derived audio is diagnostic only until raw-vs-enhanced ASR, artifact, speaker, and human/policy gates pass.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def setup_script() -> str:
    return """#!/usr/bin/env bash
set -euo pipefail
ROOT="${1:-/Volumes/T9/asr_work/stop_go_promising_enhancement_package_20260614}"
VENV="$ROOT/venv-noisereduce"
python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --upgrade pip
"$VENV/bin/python" -m pip install noisereduce soundfile numpy scipy tqdm
echo "$VENV/bin/python"
"""


def run_script() -> str:
    return """#!/usr/bin/env bash
set -euo pipefail
ROOT="${1:-/Volumes/T9/asr_work/stop_go_promising_enhancement_package_20260614}"
PY="${PY:-$ROOT/venv-noisereduce/bin/python}"
cd "$ROOT"
"$PY" run_noisereduce_probe.py \\
  --manifest manifest.jsonl \\
  --out-dir enhanced_noisereduce \\
  --out-json noisereduce_probe_summary.json \\
  --out-tsv noisereduce_probe_rows.tsv
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe-tsv", type=Path, default=DEFAULT_PROBE_TSV)
    parser.add_argument("--probe-json", type=Path, default=DEFAULT_PROBE_JSON)
    parser.add_argument("--stop-go-review", type=Path, default=DEFAULT_STOP_GO_REVIEW)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    args = parser.parse_args()

    probe_summary = read_json(args.probe_json)
    probe_rows = read_tsv(args.probe_tsv)
    review_rows = {
        (row["pack"], row["row_index"], row["id"]): row
        for row in read_tsv(args.stop_go_review)
    }
    selected = [
        row
        for row in probe_rows
        if row.get("classification") == PROMISING_CLASS
    ]

    if args.out_dir.exists():
        shutil.rmtree(args.out_dir)
    audio_dir = args.out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    manifest_rows: list[dict[str, Any]] = []
    missing_audio: list[str] = []
    for row in selected:
        key = (row["pack"], row["row_index"], row["id"])
        review = review_rows.get(key, {})
        src = Path(row["audio_file"])
        suffix = src.suffix or ".wav"
        package_name = f"{int(row['queue_rank']):04d}_{safe_name(row['id'])}{suffix}"
        dst = audio_dir / package_name
        if src.exists() and src.stat().st_size > 0:
            shutil.copy2(src, dst)
        else:
            missing_audio.append(str(src))
        rel_audio = str(Path("audio") / package_name)
        manifest_rows.append(
            {
                "queue_rank": row["queue_rank"],
                "risk_bucket": row["risk_bucket"],
                "pack": row["pack"],
                "row_index": row["row_index"],
                "id": row["id"],
                "represented_duration_hours": row["represented_duration_hours"],
                "duration_sec": review.get("duration_sec", ""),
                "secondary_noise_flags": row["secondary_noise_flags"],
                "probe_classification": row["classification"],
                "probe_reasons": row["probe_reasons"],
                "noise_floor_delta_db": row.get("noise_floor_delta_db", ""),
                "rms_delta_db": row.get("rms_delta_db", ""),
                "dynamic_range_delta_db": row.get("dynamic_range_delta_db", ""),
                "low_band_delta": row.get("low_band_delta", ""),
                "high_band_delta": row.get("high_band_delta", ""),
                "asr_bucket": row.get("asr_bucket", ""),
                "asr_cer": review.get("asr_cer", ""),
                "text": review.get("text", ""),
                "asr_text": review.get("asr_text", ""),
                "source_audio_file": row["audio_file"],
                "package_audio_file": rel_audio,
                "k2_audio_file": f"{args.remote_root}/{rel_audio}",
            }
        )

    manifest_jsonl = args.out_dir / "manifest.jsonl"
    manifest_tsv = args.out_dir / "manifest.tsv"
    write_jsonl(manifest_jsonl, manifest_rows)
    fields = list(manifest_rows[0].keys()) if manifest_rows else []
    write_tsv(manifest_tsv, manifest_rows, fields)
    (args.out_dir / "run_noisereduce_probe.py").write_text(runner_script(), encoding="utf-8")
    (args.out_dir / "setup_noisereduce_venv.sh").write_text(setup_script(), encoding="utf-8")
    (args.out_dir / "run_noisereduce_probe.sh").write_text(run_script(), encoding="utf-8")
    for script in ["setup_noisereduce_venv.sh", "run_noisereduce_probe.sh", "run_noisereduce_probe.py"]:
        path = args.out_dir / script
        path.chmod(path.stat().st_mode | 0o111)

    by_risk = Counter(row["risk_bucket"] for row in manifest_rows)
    by_flag = Counter()
    for row in manifest_rows:
        for flag in [part for part in str(row["secondary_noise_flags"]).split(",") if part]:
            by_flag[flag] += 1
    represented_hours = sum(float(row["represented_duration_hours"] or 0.0) for row in manifest_rows)
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_for_k2_noisereduce_probe_not_acceptance",
        "source_probe": str(args.probe_json),
        "source_probe_tsv": str(args.probe_tsv),
        "source_stop_go_review": str(args.stop_go_review),
        "rows": len(manifest_rows),
        "represented_hours": h(represented_hours),
        "missing_audio_files": len(missing_audio),
        "missing_audio_sample": missing_audio[:20],
        "out_dir": str(args.out_dir),
        "audio_dir": str(audio_dir),
        "manifest_jsonl": str(manifest_jsonl),
        "manifest_tsv": str(manifest_tsv),
        "remote_root": args.remote_root,
        "k2_setup_script": str(args.out_dir / "setup_noisereduce_venv.sh"),
        "k2_run_script": str(args.out_dir / "run_noisereduce_probe.sh"),
        "k2_runner_py": str(args.out_dir / "run_noisereduce_probe.py"),
        "risk_bucket_counts": dict(by_risk),
        "secondary_flag_counts": dict(by_flag),
        "expected_remote_summary": f"{args.remote_root}/noisereduce_probe_summary.json",
        "expected_remote_rows": f"{args.remote_root}/noisereduce_probe_rows.tsv",
        "counted_clean_hours": 0.0,
        "policy": (
            "This package is a k2 enhancement follow-up bundle for rows already flagged promising by the "
            "local spectral probe. It counts 0 clean hours until derived audio is scored against raw audio, "
            "ASR/text agreement, artifact checks, speaker gates, and final policy."
        ),
        "holes": [
            "k2 default Python does not currently have noisereduce installed; run setup_noisereduce_venv.sh first.",
            "noisereduce is only a diagnostic enhancement pass, not final TTS data.",
            "DeepFilterNet/Demucs remain separate stronger models and are not included in this lightweight package.",
        ],
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Stop/go promising enhancement package",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Rows: **{summary['rows']}** / **{summary['represented_hours']}h**. Missing audio: **{summary['missing_audio_files']}**. Counted clean hours: **0.0h**.",
        "",
        *table(
            ["Risk bucket", "Rows"],
            [[bucket, count] for bucket, count in sorted(by_risk.items())],
        ),
        "",
        "## k2 commands",
        "",
        "```bash",
        f"cd {args.remote_root}",
        "./setup_noisereduce_venv.sh",
        "./run_noisereduce_probe.sh",
        "```",
        "",
        f"Manifest: `{manifest_jsonl}`",
        f"Remote root: `{args.remote_root}`",
        "",
        "Policy: " + summary["policy"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(manifest_jsonl)
    print(manifest_tsv)


if __name__ == "__main__":
    main()
