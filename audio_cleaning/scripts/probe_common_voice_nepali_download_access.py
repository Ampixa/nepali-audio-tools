#!/usr/bin/env python3
"""Probe Mozilla Data Collective download access for Common Voice Nepali."""

from __future__ import annotations

import argparse
import json
import os
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_DATASET_ID = "cmn29l48i015so107ibwqdewu"
DEFAULT_OUT = CATALOG / "common_voice_nepali_download_access_20260614.json"
DEFAULT_API_BASE = "https://mozilladatacollective.com/api"


def candidate_api_key() -> tuple[str | None, str]:
    for name in ("MDC_API_KEY", "DATACOLLECTIVE_API_KEY", "MOZILLA_DATA_COLLECTIVE_API_KEY"):
        if os.environ.get(name):
            return os.environ[name], f"env:{name}"
    fmw = Path("~/.fmw").expanduser()
    if fmw.exists():
        for line in fmw.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() in {"MDC_API_KEY", "DATACOLLECTIVE_API_KEY", "MOZILLA_DATA_COLLECTIVE_API_KEY"}:
                value = value.strip().strip('"').strip("'")
                if value:
                    return value, f"{fmw}:{key.strip()}"
    return None, "not_found"


def request_json(url: str, method: str, api_key: str | None = None) -> dict[str, Any]:
    headers = {"User-Agent": "clean-audio-common-voice-access-probe/1.0", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            body = response.read(4000).decode("utf-8", "replace")
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                payload = {"raw": body[:1000]}
            return {
                "ok": True,
                "status_code": response.status,
                "content_type": response.headers.get("content-type", ""),
                "payload": payload,
            }
    except Exception as exc:
        status_code = getattr(exc, "code", None)
        try:
            body = exc.read(4000).decode("utf-8", "replace")
        except Exception:
            body = str(exc)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = {"raw": body[:1000]}
        return {
            "ok": False,
            "status_code": status_code,
            "error_type": type(exc).__name__,
            "payload": payload,
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-id", default=DEFAULT_DATASET_ID)
    parser.add_argument("--api-base", default=DEFAULT_API_BASE)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    api_key, api_key_source = candidate_api_key()
    dataset_url = f"{args.api_base.rstrip('/')}/datasets/{args.dataset_id}"
    download_url = f"{args.api_base.rstrip('/')}/datasets/{args.dataset_id}/download"
    dataset_probe = request_json(dataset_url, "GET", api_key)
    download_probe = request_json(download_url, "POST", api_key)
    status = "download_url_ready" if download_probe["ok"] and (download_probe.get("payload") or {}).get("downloadUrl") else "api_key_required"
    if api_key and download_probe.get("status_code") == 403:
        status = "terms_acceptance_required"
    elif api_key and not download_probe["ok"]:
        status = "download_probe_failed"
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "Mozilla_Common_Voice_Nepali",
        "dataset_id": args.dataset_id,
        "api_base": args.api_base.rstrip("/"),
        "api_key_present": bool(api_key),
        "api_key_source": api_key_source if api_key else "not_found",
        "dataset_endpoint": dataset_url,
        "download_endpoint": download_url,
        "dataset_probe": dataset_probe,
        "download_probe": download_probe,
        "status": status,
        "counted_clean_hours": 0.0,
        "counting_rule": "Common Voice Nepali remains 0 counted clean hours until an MDC API key and terms acceptance allow official download, then manifest/audio/dedupe/listening/package gates pass.",
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if status == "download_probe_failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
