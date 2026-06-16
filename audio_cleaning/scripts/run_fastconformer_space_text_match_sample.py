#!/usr/bin/env python3
"""Run FastConformer HF Space text-match on a small exception-review sample."""

from __future__ import annotations

import argparse
import csv
import inspect
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
DEFAULT_EXCEPTION_SHEET = (
    CATALOG / "machine_prefill_low_risk_review_20260614" / "human_exception_review_sheet.tsv"
)
DEFAULT_OUT_JSONL = CATALOG / "fastconformer_space_text_match_sample_20260614.jsonl"
DEFAULT_OUT_JSON = CATALOG / "fastconformer_space_text_match_sample_20260614.json"
DEFAULT_OUT_MD = CATALOG / "fastconformer_space_text_match_sample_20260614.md"
DEFAULT_SPACE_URL = "voidash/nepali-fastconformer-demo"
DEFAULT_MODEL_ID = "voidash/nepali-asr-staging"
DEFAULT_NEMO_FILE = (
    "training-artifacts/fastconformer/hi_ctc_medium_slr54init_mixed491h_e10/"
    "checkpoints/ne-fastconformer-hybrid-bpe-v256-stt-hi-ctc-medium-"
    "slr54init-mixed491h-e10-lr5e5.nemo"
)


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader.fieldnames or []), list(reader)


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


def bucket_for(score: float, pass_cer: float, uncertain_cer: float) -> str:
    if score <= pass_cer:
        return "machine_pass_text_match"
    if score <= uncertain_cer:
        return "uncertain_human_text_check"
    return "machine_fail_text_mismatch"


def select_rows(rows: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    selected = [
        row
        for row in rows
        if "label_text_match" in str(row.get("human_required_fields") or "").split(",")
        and Path(row.get("audio_file") or "").exists()
    ]
    return selected[:limit]


def result_key(row: dict[str, Any]) -> tuple[str, str, str]:
    return (str(row.get("pack") or ""), str(row.get("row_index") or ""), str(row.get("id") or ""))


def read_existing_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )


def make_client(space_url: str, timeout: float):
    from gradio_client import Client

    kwargs: dict[str, Any] = {"httpx_kwargs": {"timeout": timeout}, "verbose": False}
    token = os.environ.get("HF_TOKEN") or None
    if token:
        token_arg = "hf_token" if "hf_token" in inspect.signature(Client).parameters else "token"
        kwargs[token_arg] = token
    return Client(space_url, **kwargs)


def transcribe(client: Any, audio_file: Path, api_name: str) -> str:
    from gradio_client import handle_file

    result = client.predict(handle_file(str(audio_file)), api_name=api_name)
    if isinstance(result, str):
        if result.startswith("Error:"):
            raise RuntimeError(result)
        return result
    if isinstance(result, (list, tuple)) and result and isinstance(result[0], str):
        return result[0]
    return str(result or "")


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
    parser.add_argument("--exception-sheet", type=Path, default=DEFAULT_EXCEPTION_SHEET)
    parser.add_argument("--space-url", default=DEFAULT_SPACE_URL)
    parser.add_argument("--api-name", default="/transcribe")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=240.0)
    parser.add_argument("--sleep", type=float, default=0.5)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--pass-cer", type=float, default=0.08)
    parser.add_argument("--uncertain-cer", type=float, default=0.20)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    _fields, all_rows = read_tsv(args.exception_sheet)
    rows = select_rows(all_rows, args.limit)
    started = time.time()
    out_rows: list[dict[str, Any]] = read_existing_jsonl(args.out_jsonl) if args.resume else []
    initial_completed_rows = len(out_rows)
    existing_keys = {result_key(row) for row in out_rows}
    errors: list[dict[str, str]] = []
    client = make_client(args.space_url, args.timeout)
    for row in rows:
        key = result_key(row)
        if key in existing_keys:
            continue
        audio = Path(row["audio_file"])
        try:
            asr_text = transcribe(client, audio, args.api_name).strip()
            score = cer(row.get("text", ""), asr_text)
            out_row = {
                "pack": row.get("pack", ""),
                "row_index": row.get("row_index", ""),
                "id": row.get("id", ""),
                "audio_file": str(audio),
                "reference_text": row.get("text", ""),
                "asr_text": asr_text,
                "cer": round(score, 6),
                "bucket": bucket_for(score, args.pass_cer, args.uncertain_cer),
            }
            out_rows.append(out_row)
            existing_keys.add(key)
            write_jsonl(args.out_jsonl, out_rows)
        except Exception as exc:
            errors.append({"id": row.get("id", ""), "error": f"{type(exc).__name__}: {exc}"})
        if args.sleep:
            time.sleep(args.sleep)

    write_jsonl(args.out_jsonl, out_rows)
    bucket_counts = {bucket: sum(row["bucket"] == bucket for row in out_rows) for bucket in [
        "machine_pass_text_match",
        "uncertain_human_text_check",
        "machine_fail_text_mismatch",
    ]}
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ok" if out_rows and not errors else ("partial_errors" if out_rows else "failed"),
        "provider": "fastconformer-space",
        "space_url": args.space_url,
        "model_id": DEFAULT_MODEL_ID,
        "nemo_file": DEFAULT_NEMO_FILE,
        "exception_sheet": str(args.exception_sheet),
        "eligible_text_match_rows": sum(
            "label_text_match" in str(row.get("human_required_fields") or "").split(",") for row in all_rows
        ),
        "requested_limit": args.limit,
        "selected_rows": len(rows),
        "completed_rows": len(out_rows),
        "new_rows_this_run": len(out_rows) - initial_completed_rows,
        "resume": args.resume,
        "error_rows": len(errors),
        "errors": errors,
        "elapsed_seconds": round(time.time() - started, 3),
        "pass_cer": args.pass_cer,
        "uncertain_cer": args.uncertain_cer,
        **bucket_counts,
        "out_jsonl": str(args.out_jsonl),
        "counting_rule": "This sample proves the HF Space ASR text-match path. It does not change labels or count hours.",
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [
        "# FastConformer Space text-match sample",
        "",
        f"Generated: {summary['generated_at']}",
        "",
        f"Status: **{summary['status']}**. Provider: **{summary['provider']}**. Completed rows: **{summary['completed_rows']} / {summary['selected_rows']}**. Elapsed: **{summary['elapsed_seconds']}s**.",
        f"Buckets: pass **{summary['machine_pass_text_match']}**, uncertain **{summary['uncertain_human_text_check']}**, fail **{summary['machine_fail_text_mismatch']}**.",
        "",
        *line_table(
            ["ID", "CER", "Bucket", "Reference", "ASR"],
            [
                [
                    row["id"],
                    row["cer"],
                    row["bucket"],
                    row["reference_text"][:80],
                    row["asr_text"][:80],
                ]
                for row in out_rows
            ],
        ),
        "",
        f"Counting rule: {summary['counting_rule']}",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)
    if summary["status"] == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
