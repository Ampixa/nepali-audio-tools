#!/usr/bin/env python3
"""Audit k2 deployment for the stop/go promising enhancement package."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_PACKAGE = CATALOG / "stop_go_promising_enhancement_package_20260614.json"
DEFAULT_OUT_JSON = CATALOG / "stop_go_promising_enhancement_k2_deploy_20260614.json"
DEFAULT_OUT_MD = CATALOG / "stop_go_promising_enhancement_k2_deploy_20260614.md"
DEFAULT_HOST = "k2@100.97.238.103"
DEFAULT_PASSWORD = "codingjokers"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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


def remote_audit(host: str, password: str, remote_root: str) -> dict[str, Any]:
    code = r'''
import importlib.util
import json
from pathlib import Path

root = Path(REMOTE_ROOT)
mods = ["noisereduce", "df", "demucs", "torch", "librosa", "soundfile", "numpy"]
manifest = root / "manifest.jsonl"
audio_dir = root / "audio"
out = {
    "remote_root": str(root),
    "remote_root_exists": root.exists(),
    "manifest_exists": manifest.exists(),
    "audio_dir_exists": audio_dir.exists(),
    "manifest_rows": sum(1 for line in manifest.open(encoding="utf-8") if line.strip()) if manifest.exists() else 0,
    "audio_files": len([p for p in audio_dir.iterdir() if p.is_file()]) if audio_dir.exists() else 0,
    "setup_script_exists": (root / "setup_noisereduce_venv.sh").exists(),
    "run_script_exists": (root / "run_noisereduce_probe.sh").exists(),
    "runner_py_exists": (root / "run_noisereduce_probe.py").exists(),
    "expected_summary_exists": (root / "noisereduce_probe_summary.json").exists(),
    "expected_rows_exists": (root / "noisereduce_probe_rows.tsv").exists(),
    "default_python_modules": {mod: ("present" if importlib.util.find_spec(mod) else "missing") for mod in mods},
}
print(json.dumps(out, ensure_ascii=False))
'''.replace("REMOTE_ROOT", repr(remote_root))
    proc = subprocess.run(
        ssh_command(host, password, "python3 - <<'PY'\n" + code + "\nPY"),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip())
    lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
    if not lines:
        raise RuntimeError(f"no JSON returned from k2 audit: {proc.stdout}\n{proc.stderr}")
    return json.loads(lines[-1])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args()

    package = read_json(args.package)
    remote = remote_audit(args.host, args.password, package["remote_root"])
    status = "ready_deployed_to_k2_runtime_setup_needed"
    if (
        remote["manifest_rows"] != package["rows"]
        or remote["audio_files"] != package["rows"]
        or not remote["setup_script_exists"]
        or not remote["run_script_exists"]
    ):
        status = "needs_attention_deploy_mismatch"
    if remote["expected_summary_exists"] and remote["expected_rows_exists"]:
        status = "k2_probe_outputs_present_not_acceptance"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status,
        "package": str(args.package),
        "local_rows": package["rows"],
        "local_represented_hours": package["represented_hours"],
        "remote_root": package["remote_root"],
        "remote": remote,
        "setup_command": f"ssh {args.host} 'cd {package['remote_root']} && ./setup_noisereduce_venv.sh'",
        "run_command": f"ssh {args.host} 'cd {package['remote_root']} && ./run_noisereduce_probe.sh'",
        "counted_clean_hours": 0.0,
        "policy": "Deployment and enhancement probe outputs are routing evidence only; no TTS-base hours count without raw-vs-enhanced acceptance gates.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Stop/go promising enhancement k2 deployment",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Local rows: **{summary['local_rows']}** / **{summary['local_represented_hours']}h**. Remote manifest rows: **{remote['manifest_rows']}**. Remote audio files: **{remote['audio_files']}**. Counted clean hours: **0.0h**.",
        "",
        "```bash",
        f"cd {package['remote_root']}",
        "./setup_noisereduce_venv.sh",
        "./run_noisereduce_probe.sh",
        "```",
        "",
        "Policy: " + summary["policy"],
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
