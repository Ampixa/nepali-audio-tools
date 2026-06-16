#!/usr/bin/env python3
"""Prepare a guarded FastConformer text-match preflight for low-risk TTS rows."""

from __future__ import annotations

import argparse
import csv
import json
import stat
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PACKAGE = CATALOG / "risk_excluded_low_risk_package_20260614.json"
DEFAULT_PACKAGE_TSV = CATALOG / "risk_excluded_low_risk_package_20260614.tsv"
DEFAULT_OUT_DIR = CATALOG / "k2_fastconformer_low_risk_text_match_20260614"
DEFAULT_OUT_JSON = CATALOG / "fastconformer_low_risk_text_match_preflight_20260614.json"
DEFAULT_OUT_MD = CATALOG / "fastconformer_low_risk_text_match_preflight_20260614.md"
DEFAULT_K2_DEPLOY_DIR = Path("/Volumes/T9/asr_work/k2_fastconformer_low_risk_text_match_20260614")


RUNNER = r'''#!/usr/bin/env python3
"""Batch FastConformer ASR text-match runner.

Input rows need: id, lane, audio_filepath, reference_text.
Writes JSONL rows with ASR text and CER, plus a JSON summary.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any


DEFAULT_MODEL_ID = "voidash/nepali-asr-staging"
DEFAULT_NEMO_FILE = (
    "training-artifacts/fastconformer/hi_ctc_medium_slr54init_mixed491h_e10/"
    "checkpoints/ne-fastconformer-hybrid-bpe-v256-stt-hi-ctc-medium-"
    "slr54init-mixed491h-e10-lr5e5.nemo"
)


def normalize_text(value: str) -> str:
    value = re.sub(r"[^\w\u0900-\u097F]+", " ", value, flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip().lower()


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(ref: str, hyp: str) -> float:
    ref_n = normalize_text(ref).replace(" ", "")
    hyp_n = normalize_text(hyp).replace(" ", "")
    if not ref_n:
        return 1.0 if hyp_n else 0.0
    return edit_distance(ref_n, hyp_n) / len(ref_n)


def patch_legacy_nemo_config(cfg: Any) -> Any:
    from omegaconf import OmegaConf

    OmegaConf.set_struct(cfg, False)
    decoding = cfg.get("decoding")
    if decoding is None:
        return cfg
    for section_name in ("greedy", "beam", "wfst"):
        section = decoding.get(section_name)
        if section is None:
            continue
        boosting_tree = section.get("boosting_tree")
        if boosting_tree is not None and "key_phrase_items_list" not in boosting_tree:
            boosting_tree.key_phrase_items_list = None
    return cfg


def load_model(model_id: str, nemo_file: str):
    import torch
    from huggingface_hub import hf_hub_download
    from nemo.collections.asr.models import EncDecCTCModelBPE

    local_nemo = hf_hub_download(
        repo_id=model_id,
        repo_type="dataset",
        filename=nemo_file,
        token=os.environ.get("HF_TOKEN"),
    )
    device = "cuda" if torch.cuda.is_available() else "cpu"
    cfg = EncDecCTCModelBPE.restore_from(local_nemo, return_config=True)
    cfg = patch_legacy_nemo_config(cfg)
    model = EncDecCTCModelBPE.restore_from(local_nemo, override_config_path=cfg, map_location=device)
    model.eval()
    model.freeze()
    return model.to(device), device


def ensure_wav(audio_path: Path) -> Path:
    import librosa
    import soundfile as sf

    data, sr = librosa.load(str(audio_path), sr=16000, mono=True)
    out = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    out.close()
    sf.write(out.name, data, sr, subtype="PCM_16")
    return Path(out.name)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=Path, required=True)
    parser.add_argument("--out-jsonl", type=Path, required=True)
    parser.add_argument("--summary-json", type=Path, required=True)
    parser.add_argument("--model-id", default=DEFAULT_MODEL_ID)
    parser.add_argument("--nemo-file", default=DEFAULT_NEMO_FILE)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--pass-cer", type=float, default=0.08)
    parser.add_argument("--uncertain-cer", type=float, default=0.20)
    args = parser.parse_args()

    rows = [json.loads(line) for line in args.rows.read_text(encoding="utf-8").splitlines() if line.strip()]
    missing = [row for row in rows if not Path(row["audio_filepath"]).exists()]
    if missing:
        raise SystemExit(f"missing audio files: {len(missing)} e.g. {missing[0]['audio_filepath']}")

    model, device = load_model(args.model_id, args.nemo_file)
    converted: list[Path] = []
    try:
        wavs = []
        for row in rows:
            wav = ensure_wav(Path(row["audio_filepath"]))
            converted.append(wav)
            wavs.append(str(wav))
        hyps = model.transcribe(wavs, batch_size=args.batch_size)
    finally:
        for path in converted:
            path.unlink(missing_ok=True)
    if isinstance(hyps, tuple):
        hyps = hyps[0]

    out_rows = []
    for row, hyp in zip(rows, hyps):
        text = getattr(hyp, "text", "") if not isinstance(hyp, str) else hyp
        score = cer(row.get("reference_text", ""), text)
        if score <= args.pass_cer:
            bucket = "machine_pass_text_match"
        elif score <= args.uncertain_cer:
            bucket = "uncertain_human_text_check"
        else:
            bucket = "machine_fail_text_mismatch"
        out_rows.append({**row, "asr_text": text, "cer": round(score, 6), "bucket": bucket})

    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    args.out_jsonl.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in out_rows) + "\n", encoding="utf-8")
    summary = {
        "rows": len(out_rows),
        "device": device,
        "model_id": args.model_id,
        "nemo_file": args.nemo_file,
        "pass_cer": args.pass_cer,
        "uncertain_cer": args.uncertain_cer,
        "machine_pass": sum(row["bucket"] == "machine_pass_text_match" for row in out_rows),
        "uncertain": sum(row["bucket"] == "uncertain_human_text_check" for row in out_rows),
        "machine_fail": sum(row["bucket"] == "machine_fail_text_mismatch" for row in out_rows),
        "out_jsonl": str(args.out_jsonl),
    }
    args.summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


SAMPLER = r'''#!/usr/bin/env python3
"""Build FastConformer text-match sample rows where package manifests exist."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def reference_text(row: dict[str, Any]) -> str:
    for key in ("reference_text", "text", "normalized", "verbatim"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    asr = row.get("asr")
    if isinstance(asr, dict):
        for key in ("youtube_caption", "youtube_caption_raw"):
            value = asr.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package-tsv", type=Path, required=True)
    parser.add_argument("--remote-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sample-per-lane", type=int, default=10)
    args = parser.parse_args()

    rows = []
    with args.package_tsv.open("r", encoding="utf-8", newline="") as f:
        for lane in csv.DictReader(f, delimiter="\t"):
            picked = 0
            for row in iter_jsonl(Path(lane["package_manifest"])):
                text = reference_text(row)
                audio_rel = row.get("audio_filepath") or row.get("audio_path")
                if not audio_rel or not text:
                    continue
                rows.append(
                    {
                        "id": row.get("id") or f"{lane['lane']}_{picked:07d}",
                        "lane": lane["lane"],
                        "audio_filepath": str(args.remote_root / str(audio_rel)),
                        "reference_text": text,
                        "duration_sec": row.get("duration_sec") or row.get("duration"),
                        "source": row.get("source") or row.get("dataset") or "",
                    }
                )
                picked += 1
                if picked >= args.sample_per_lane:
                    break
    args.out.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    print(json.dumps({"rows": len(rows), "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def reference_text(row: dict[str, Any]) -> str:
    for key in ("reference_text", "text", "normalized", "verbatim"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    asr = row.get("asr")
    if isinstance(asr, dict):
        for key in ("youtube_caption", "youtube_caption_raw"):
            value = asr.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def sample_manifest(manifest: Path, remote_root: Path, lane: str, limit: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not manifest.exists():
        return rows
    for row in iter_jsonl(manifest):
        text = reference_text(row)
        audio_rel = row.get("audio_filepath") or row.get("audio_path")
        if not audio_rel or not text:
            continue
        rows.append(
            {
                "id": row.get("id") or f"{lane}_{len(rows):07d}",
                "lane": lane,
                "audio_filepath": str(remote_root / str(audio_rel)),
                "reference_text": text,
                "duration_sec": row.get("duration_sec") or row.get("duration"),
                "source": row.get("source") or row.get("dataset") or "",
            }
        )
        if len(rows) >= limit:
            break
    return rows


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
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--package-tsv", type=Path, default=DEFAULT_PACKAGE_TSV)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--k2-deploy-dir", type=Path, default=DEFAULT_K2_DEPLOY_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--sample-per-lane", type=int, default=10)
    args = parser.parse_args()

    package = read_json(args.package)
    package_rows = read_tsv(args.package_tsv)
    remote_root = Path(package["remote_root"])
    args.out_dir.mkdir(parents=True, exist_ok=True)
    rows_path = args.out_dir / "sample_rows.jsonl"
    runner_path = args.out_dir / "fastconformer_text_match_runner.py"
    sampler_path = args.out_dir / "build_fastconformer_sample_rows.py"
    package_tsv_copy = args.out_dir / "package_lanes.tsv"
    run_script = args.out_dir / "run_fastconformer_text_match_preflight_k2.sh"
    out_jsonl = args.out_dir / "fastconformer_text_match_results.jsonl"
    summary_json = args.out_dir / "fastconformer_text_match_summary.json"

    sample_rows: list[dict[str, Any]] = []
    lane_summaries = []
    for lane in package_rows:
        manifest = Path(lane["package_manifest"])
        lane_sample = sample_manifest(manifest, remote_root, lane["lane"], args.sample_per_lane)
        sample_rows.extend(lane_sample)
        lane_summaries.append(
            {
                "lane": lane["lane"],
                "manifest": str(manifest),
                "rows": int(lane["rows"]),
                "duration_hours": float(lane["duration_hours"]),
                "sample_rows": len(lane_sample),
            }
        )

    rows_path.write_text(
        ("\n".join(json.dumps(row, ensure_ascii=False) for row in sample_rows) + "\n") if sample_rows else "",
        encoding="utf-8",
    )
    package_tsv_copy.write_text(args.package_tsv.read_text(encoding="utf-8"), encoding="utf-8")
    runner_path.write_text(RUNNER, encoding="utf-8")
    runner_path.chmod(runner_path.stat().st_mode | stat.S_IXUSR)
    sampler_path.write_text(SAMPLER, encoding="utf-8")
    sampler_path.chmod(sampler_path.stat().st_mode | stat.S_IXUSR)
    run_script.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
PY="${{PY:-/Volumes/T9/asr_work/venvs/tts_clean/bin/python}}"
ROWS="${{ROWS:-$ROOT/sample_rows.jsonl}}"
OUT_JSONL="${{OUT_JSONL:-$ROOT/fastconformer_text_match_results.jsonl}}"
SUMMARY_JSON="${{SUMMARY_JSON:-$ROOT/fastconformer_text_match_summary.json}}"
REMOTE_ROOT="${{REMOTE_ROOT:-{remote_root}}}"
PACKAGE_TSV="${{PACKAGE_TSV:-$ROOT/package_lanes.tsv}}"
SAMPLE_PER_LANE="${{SAMPLE_PER_LANE:-{args.sample_per_lane}}}"

echo "python=$PY"
if [[ ! -s "$ROWS" ]] || ! grep -q '[^[:space:]]' "$ROWS"; then
  echo "building sample rows on k2 from $PACKAGE_TSV"
  /usr/bin/python3 "$ROOT/build_fastconformer_sample_rows.py" \\
    --package-tsv "$PACKAGE_TSV" \\
    --remote-root "$REMOTE_ROOT" \\
    --out "$ROWS" \\
    --sample-per-lane "$SAMPLE_PER_LANE"
fi
"$PY" - <<'PY'
import importlib.util, json
mods = ["torch", "nemo", "huggingface_hub", "soundfile", "librosa"]
print(json.dumps({{m: bool(importlib.util.find_spec(m)) for m in mods}}, sort_keys=True))
missing = [m for m in mods if not importlib.util.find_spec(m)]
if missing:
    raise SystemExit("missing_runtime_dependencies=" + ",".join(missing))
PY

"$PY" "$ROOT/fastconformer_text_match_runner.py" \\
  --rows "$ROWS" \\
  --out-jsonl "$OUT_JSONL" \\
  --summary-json "$SUMMARY_JSON" \\
  --batch-size "${{BATCH_SIZE:-8}}"
""",
        encoding="utf-8",
    )
    run_script.chmod(run_script.stat().st_mode | stat.S_IXUSR)

    out = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "runtime_preflight_blocked_missing_nemo",
        "package_rows": package.get("rows"),
        "package_hours": package.get("duration_hours"),
        "sample_rows": len(sample_rows),
        "expected_k2_sample_rows": len(package_rows) * args.sample_per_lane,
        "sample_per_lane": args.sample_per_lane,
        "remote_root": str(remote_root),
        "out_dir": str(args.out_dir),
        "sample_rows_jsonl": str(rows_path),
        "sampler": str(sampler_path),
        "package_tsv_copy": str(package_tsv_copy),
        "runner": str(runner_path),
        "k2_run_script": str(run_script),
        "expected_results_jsonl": str(out_jsonl),
        "expected_summary_json": str(summary_json),
        "lane_summaries": lane_summaries,
        "observed_k2_runtime": {
            "host": "k2@100.97.238.103",
            "nvidia_smi": "missing",
            "candidate_python": "/Volumes/T9/asr_work/venvs/tts_clean/bin/python",
            "observed_missing_python_modules": ["nemo", "jiwer"],
            "observed_present_python_modules": ["torch", "huggingface_hub", "soundfile", "librosa"],
            "last_k2_preflight_result": "sample_rows_built_70_then_blocked_missing_nemo",
        },
        "copy_to_k2_command": (
            f"ssh k2@100.97.238.103 'mkdir -p {args.k2_deploy_dir}' && "
            f"rsync -av {args.out_dir}/ k2@100.97.238.103:{args.k2_deploy_dir}/"
        ),
        "run_on_k2_command": f"bash {args.k2_deploy_dir / run_script.name}",
        "counting_rule": "This preflight only measures ASR/text agreement. It reduces human review only after results are produced and an acceptance policy is approved.",
        "source_artifacts": {"package": str(args.package), "package_tsv": str(args.package_tsv)},
    }
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# FastConformer low-risk text-match preflight",
        "",
        f"Generated: {out['generated_at']}",
        "",
        f"Status: **{out['status']}**. Package: **{out['package_hours']}h / {out['package_rows']} rows**. Local sample rows: **{out['sample_rows']}**; expected k2 sample rows: **{out['expected_k2_sample_rows']}**.",
        "",
        "## Runtime Finding",
        "",
        "k2 is reachable. The preflight built 70 sample rows from the staged manifests, then failed closed because the observed `tts_clean` Python has `torch`, `huggingface_hub`, `soundfile`, and `librosa`, but not `nemo`. `nvidia-smi` is also absent on this Mac Studio host.",
        "",
        "## Commands",
        "",
        "Copy package to k2:",
        "",
        "```bash",
        out["copy_to_k2_command"],
        "```",
        "",
        "Run on k2:",
        "",
        "```bash",
        out["run_on_k2_command"],
        "```",
        "",
        "## Lanes",
        "",
        *line_table(
            ["Lane", "Rows", "Hours", "Sample rows", "Manifest"],
            [
                [row["lane"], row["rows"], row["duration_hours"], row["sample_rows"], row["manifest"]]
                for row in lane_summaries
            ],
        ),
        "",
        f"Counting rule: {out['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
