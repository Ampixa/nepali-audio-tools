"""Apply the Devanagari->English code-switch lexicon to a Hugging Face file.

Downloads a file from a (private/gated) Hugging Face repo, applies the lexicon
to the transcript column, and writes a side-car JSONL. The output JSONL is
suitable as a parallel transcript manifest or as an extra file inside an HF
dataset repo.

Usage:
    python apply_code_switch_to_hf.py \
        --repo-id voidash/nepali-tts-ready \
        --repo-file silver_clean/silver_clean_metadata.jsonl.gz \
        --lexicon audio_cleaning/data/code_switch_lexicon.json \
        --output-dir audio_cleaning/catalog/nepali_tts_ready_code_switch \
        --output-name silver_clean_code_switched.jsonl

To upload the side-car back to HF as well, add:
    --push-repo-id voidash/nepali-tts-ready-code-switch

Authentication is read, in order, from:
  1. the --hf-token argument
  2. the HF_TOKEN environment variable
  3. the HF_TOKEN line in ~/.fmw (KEY=value format)
  4. the cached Hugging Face token
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import tempfile
from pathlib import Path

from huggingface_hub import hf_hub_download, HfApi

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apply_code_switch import load_lexicon, apply_to_text


def _load_dotfmw_token(path: Path = Path.home() / ".fmw") -> str | None:
    """Read HF_TOKEN from a KEY=value file like ~/.fmw."""
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("HF_TOKEN="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        return None
    return None


def _resolve_token(arg_token: str | None) -> str | None:
    if arg_token:
        return arg_token
    env_token = os.environ.get("HF_TOKEN")
    if env_token:
        return env_token
    return _load_dotfmw_token()


def _open_text(path: Path):
    if str(path).endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, encoding="utf-8")


def apply_to_hf_file(
    repo_id: str,
    repo_file: str,
    lexicon: dict[str, str],
    output_path: Path,
    text_field: str = "text",
    output_field: str = "text_en_code_switched",
    token: str | None = None,
    revision: str | None = None,
    repo_type: str = "dataset",
) -> dict:
    with tempfile.TemporaryDirectory() as tmpdir:
        local_path = hf_hub_download(
            repo_id=repo_id,
            filename=repo_file,
            revision=revision,
            token=token,
            repo_type=repo_type,
            local_dir=tmpdir,
        )
        local_path = Path(local_path)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        total = replaced_any = total_replacements = 0

        with _open_text(local_path) as fin, open(output_path, "w", encoding="utf-8") as fout:
            for line in fin:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                total += 1
                text = rec.get(text_field, "")
                new_text, reps = apply_to_text(text, lexicon)
                rec[output_field] = new_text
                rec["code_switch_replacements"] = reps
                fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
                if reps:
                    replaced_any += 1
                    total_replacements += len(reps)

    return {
        "records": total,
        "records_with_replacements": replaced_any,
        "total_replacements": total_replacements,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-id", required=True, help="HF repo that owns the input file")
    parser.add_argument("--repo-file", required=True, help="Path inside the repo, e.g. silver_clean/silver_clean_metadata.jsonl.gz")
    parser.add_argument("--repo-type", default="dataset", help="HF repo type (dataset, model, space)")
    parser.add_argument("--lexicon", required=True, type=Path, help="Path to code_switch_lexicon.json")
    parser.add_argument("--output-dir", required=True, type=Path, help="Local directory for the side-car JSONL")
    parser.add_argument("--output-name", default="code_switched.jsonl", help="Output filename")
    parser.add_argument("--text-field", default="text", help="Field containing the transcript")
    parser.add_argument("--output-field", default="text_en_code_switched", help="Field to write")
    parser.add_argument("--hf-token", default=os.environ.get("HF_TOKEN"), help="HF access token (or set HF_TOKEN, or put HF_TOKEN=... in ~/.fmw)")
    parser.add_argument("--revision", default=None, help="Git revision to download")
    parser.add_argument("--push-repo-id", default=None, help="If set, upload the side-car to this HF repo")
    parser.add_argument("--push-repo-type", default="dataset", help="Repo type for --push-repo-id")
    parser.add_argument("--push-path-in-repo", default=None, help="Destination path inside --push-repo-id (defaults to --output-name)")
    args = parser.parse_args(argv)

    token = _resolve_token(args.hf_token)

    lexicon = load_lexicon(args.lexicon)
    output_path = args.output_dir / args.output_name

    stats = apply_to_hf_file(
        repo_id=args.repo_id,
        repo_file=args.repo_file,
        lexicon=lexicon,
        output_path=output_path,
        text_field=args.text_field,
        output_field=args.output_field,
        token=token,
        revision=args.revision,
        repo_type=args.repo_type,
    )

    print(json.dumps({"output": str(output_path), **stats}, indent=2))

    if args.push_repo_id:
        dest = args.push_path_in_repo or args.output_name
        api = HfApi(token=token)
        api.upload_file(
            path_or_fileobj=str(output_path),
            path_in_repo=dest,
            repo_id=args.push_repo_id,
            repo_type=args.push_repo_type,
        )
        print(f"Uploaded to {args.push_repo_id}/{dest}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
