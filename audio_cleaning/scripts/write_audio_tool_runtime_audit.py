#!/usr/bin/env python3
"""Audit runnable audio-clean automation runtimes without counting hours."""

from __future__ import annotations

import argparse
import csv
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_OUT_JSON = CATALOG / "audio_tool_runtime_audit_20260615.json"
DEFAULT_OUT_TSV = CATALOG / "audio_tool_runtime_audit_20260615.tsv"
DEFAULT_OUT_MD = CATALOG / "audio_tool_runtime_audit_20260615.md"
LOCAL_INTERPRETERS = [
    Path(sys.executable),
    Path("/Users/cdjk/.venvs/deepfilter/bin/python"),
    Path("/Users/cdjk/.pyenv/shims/python3"),
]
K2_INTERPRETERS = [
    "/usr/bin/python3",
    "/Volumes/T9/asr_work/conda/youtube_ingest/bin/python",
    "/Volumes/T9/asr_work/venvs/tts_clean/bin/python",
    "/Volumes/T9/asr_work/stop_go_promising_enhancement_package_20260614/venv-noisereduce/bin/python",
]
MODULES = [
    "torch",
    "torchaudio",
    "soundfile",
    "librosa",
    "numpy",
    "scipy",
    "noisereduce",
    "df",
    "demucs",
    "speechbrain",
    "pyannote.audio",
    "webrtcvad",
    "silero_vad",
    "onnxruntime",
]


def module_probe_code() -> str:
    return (
        "import importlib, importlib.util, json, sys\n"
        f"mods={MODULES!r}\n"
        "import_checks={'df':'df.enhance','pyannote.audio':'pyannote.audio','speechbrain':'speechbrain','noisereduce':'noisereduce','silero_vad':'silero_vad'}\n"
        "out={'executable':sys.executable,'modules':{}}\n"
        "for m in mods:\n"
        "    try:\n"
        "        ok=importlib.util.find_spec(m) is not None\n"
        "        if ok and m in import_checks:\n"
        "            importlib.import_module(import_checks[m])\n"
        "    except ModuleNotFoundError:\n"
        "        ok=False\n"
        "    except Exception:\n"
        "        ok=False\n"
        "    out['modules'][m]=ok\n"
        "print(json.dumps(out,sort_keys=True))\n"
    )


def run_local(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"host": "local", "interpreter": str(path), "exists": False, "status": "missing", "modules": {}}
    proc = subprocess.run([str(path), "-c", module_probe_code()], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode:
        return {
            "host": "local",
            "interpreter": str(path),
            "exists": True,
            "status": "probe_failed",
            "modules": {},
            "stderr": proc.stderr.strip()[-500:],
        }
    parsed = json.loads(proc.stdout)
    return {
        "host": "local",
        "interpreter": str(path),
        "exists": True,
        "status": "ok",
        "executable": parsed["executable"],
        "modules": parsed["modules"],
    }


def run_k2(path: str, host: str, password: str | None) -> dict[str, Any]:
    base = {"host": "k2", "interpreter": path}
    if not password:
        return {**base, "exists": "", "status": "skipped_no_password_env", "modules": {}}
    quoted_path = shlex.quote(path)
    remote = f"if [ -x {quoted_path} ]; then {quoted_path} -; else echo '{{\"missing\": true}}'; fi"
    env = os.environ.copy()
    env["SSHPASS"] = password
    proc = subprocess.run(
        [
            "sshpass",
            "-e",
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
        ],
        input=module_probe_code(),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    if proc.returncode:
        return {**base, "exists": "", "status": "probe_failed", "modules": {}, "stderr": proc.stderr.strip()[-500:]}
    parsed = json.loads(proc.stdout)
    if parsed.get("missing"):
        return {**base, "exists": False, "status": "missing", "modules": {}}
    return {**base, "exists": True, "status": "ok", "executable": parsed["executable"], "modules": parsed["modules"]}


def has(row: dict[str, Any], module: str) -> bool:
    return bool(row.get("modules", {}).get(module))


def row_to_tsv(row: dict[str, Any]) -> dict[str, Any]:
    out = {
        "host": row.get("host", ""),
        "interpreter": row.get("interpreter", ""),
        "status": row.get("status", ""),
        "exists": row.get("exists", ""),
    }
    for module in MODULES:
        out[module.replace(".", "_")] = has(row, module)
    return out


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
    parser.add_argument("--k2-host", default="k2@100.97.238.103")
    parser.add_argument("--k2-password-env", default="SSHPASS")
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-tsv", type=Path, default=DEFAULT_OUT_TSV)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    password = os.environ.get(args.k2_password_env) or os.environ.get("K2_SSH_PASSWORD")
    rows = [run_local(path) for path in dict.fromkeys(LOCAL_INTERPRETERS)]
    rows.extend(run_k2(path, args.k2_host, password) for path in K2_INTERPRETERS)
    ok_rows = [row for row in rows if row.get("status") == "ok"]

    recommendations = [
        {
            "task": "DeepFilterNet denoise/residual probe",
            "executor": next((row["interpreter"] for row in ok_rows if has(row, "df")), ""),
            "host": next((row["host"] for row in ok_rows if has(row, "df")), ""),
            "status": "ready" if any(has(row, "df") for row in ok_rows) else "missing_runtime",
        },
        {
            "task": "noisereduce spectral-gate probe",
            "executor": next((row["interpreter"] for row in ok_rows if has(row, "noisereduce")), ""),
            "host": next((row["host"] for row in ok_rows if has(row, "noisereduce")), ""),
            "status": "ready" if any(has(row, "noisereduce") for row in ok_rows) else "missing_runtime",
        },
        {
            "task": "pyannote/speechbrain speaker-overlap probe",
            "executor": next((row["interpreter"] for row in ok_rows if has(row, "pyannote.audio") and has(row, "speechbrain")), ""),
            "host": next((row["host"] for row in ok_rows if has(row, "pyannote.audio") and has(row, "speechbrain")), ""),
            "status": "ready" if any(has(row, "pyannote.audio") and has(row, "speechbrain") for row in ok_rows) else "missing_runtime",
        },
        {
            "task": "Silero/ONNX speech-activity sanity probe",
            "executor": next((row["interpreter"] for row in ok_rows if has(row, "silero_vad") and has(row, "onnxruntime")), ""),
            "host": next((row["host"] for row in ok_rows if has(row, "silero_vad") and has(row, "onnxruntime")), ""),
            "status": "ready" if any(has(row, "silero_vad") and has(row, "onnxruntime") for row in ok_rows) else "missing_runtime",
        },
    ]
    board = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_audio_tool_runtime_audit_not_acceptance",
        "runtime_count": len(rows),
        "ok_runtime_count": len(ok_rows),
        "k2_checked": any(row.get("host") == "k2" and row.get("status") == "ok" for row in rows),
        "local_deepfilter_ready": any(row.get("host") == "local" and has(row, "df") for row in ok_rows),
        "k2_noisereduce_ready": any(row.get("host") == "k2" and has(row, "noisereduce") for row in ok_rows),
        "k2_pyannote_ready": any(row.get("host") == "k2" and has(row, "pyannote.audio") for row in ok_rows),
        "local_silero_onnx_ready": any(row.get("host") == "local" and has(row, "silero_vad") and has(row, "onnxruntime") for row in ok_rows),
        "recommendations": recommendations,
        "rows": rows,
        "counted_clean_hours": 0.0,
        "counting_rule": "Runtime readiness only. These tools can score, denoise, or route review; they do not accept clean TTS-base hours.",
        "out_tsv": str(args.out_tsv),
        "out_md": str(args.out_md),
    }

    args.out_json.write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    fields = ["host", "interpreter", "status", "exists", *[module.replace(".", "_") for module in MODULES]]
    with args.out_tsv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fields, delimiter="\t")
        writer.writeheader()
        writer.writerows(row_to_tsv(row) for row in rows)
    md = [
        "# Audio-tool runtime audit",
        "",
        f"Status: **{board['status']}**. OK runtimes: **{board['ok_runtime_count']} / {board['runtime_count']}**. k2 checked: **{board['k2_checked']}**.",
        "",
        *line_table(
            ["Task", "Status", "Host", "Executor"],
            [[row["task"], row["status"], row["host"], row["executor"]] for row in recommendations],
        ),
        "",
        f"Counting rule: {board['counting_rule']}",
    ]
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"out_json": str(args.out_json), "status": board["status"]}, indent=2))


if __name__ == "__main__":
    main()
