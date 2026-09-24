#!/usr/bin/env python3
"""Write a resumable pinned-AST music, speech, and noise score ledger."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf


SCORER_VERSION = "audio_manifest_ast_v1"
DEFAULT_MODEL_ID = "MIT/ast-finetuned-audioset-10-10-0.4593"
DEFAULT_MODEL_REVISION = "f826b80d28226b62986cc218e5cec390b1096902"
TARGET_SAMPLE_RATE = 16_000
MUSIC_LABELS = ("Music",)
SPEECH_LABELS = ("Speech",)
NOISE_LABELS = ("Noise", "White noise", "Pink noise", "Environmental noise")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def resolve_audio(row: dict[str, Any], audio_root: Path) -> tuple[str, Path | None]:
    value = row.get("audio_path") or row.get("audio_filepath") or row.get("path")
    if not value:
        return "", None
    path = Path(str(value))
    return str(value), path if path.is_absolute() else audio_root / path


def label_indices(id2label: dict[int | str, str], labels: tuple[str, ...]) -> list[int]:
    wanted = {label.casefold() for label in labels}
    return sorted(int(index) for index, label in id2label.items() if label.casefold() in wanted)


def sliding_windows(
    audio: np.ndarray, sample_rate: int, window_sec: float, hop_sec: float
) -> list[np.ndarray]:
    window_samples = max(1, round(window_sec * sample_rate))
    hop_samples = max(1, round(hop_sec * sample_rate))
    if audio.size <= window_samples:
        return [audio]
    windows = []
    start = 0
    while start < audio.size:
        end = min(audio.size, start + window_samples)
        window = audio[start:end]
        if window.size:
            windows.append(window)
        if end == audio.size:
            break
        start += hop_samples
    return windows


def aggregate_scores(
    probabilities: np.ndarray,
    music_indices: list[int],
    speech_indices: list[int],
    noise_indices: list[int],
) -> dict[str, float]:
    if probabilities.ndim != 2 or probabilities.shape[0] == 0:
        raise ValueError("probabilities must contain at least one window")

    def values(indices: list[int]) -> np.ndarray:
        if not indices:
            raise ValueError("required AudioSet label indices are empty")
        return probabilities[:, indices].max(axis=1)

    output: dict[str, float] = {}
    for name, indices in (
        ("music", music_indices),
        ("speech", speech_indices),
        ("noise", noise_indices),
    ):
        scores = values(indices)
        output[f"{name}_score"] = float(scores.max())
        output[f"{name}_score_mean"] = float(scores.mean())
    return output


class ASTScorer:
    def __init__(
        self,
        model_id: str,
        model_revision: str,
        device: str,
        batch_size: int,
        window_sec: float,
        hop_sec: float,
    ) -> None:
        import torch
        from transformers import ASTForAudioClassification, AutoFeatureExtractor

        self.torch = torch
        self.device = torch.device(device)
        self.batch_size = batch_size
        self.window_sec = window_sec
        self.hop_sec = hop_sec
        self.extractor = AutoFeatureExtractor.from_pretrained(
            model_id, revision=model_revision
        )
        self.model = ASTForAudioClassification.from_pretrained(
            model_id, revision=model_revision, use_safetensors=True
        ).to(self.device).eval()
        id2label = self.model.config.id2label
        self.music_indices = label_indices(id2label, MUSIC_LABELS)
        self.speech_indices = label_indices(id2label, SPEECH_LABELS)
        self.noise_indices = label_indices(id2label, NOISE_LABELS)
        if not self.music_indices or not self.speech_indices or not self.noise_indices:
            raise ValueError("pinned AST model is missing required AudioSet labels")

    def score(self, path: Path) -> dict[str, Any]:
        from scipy.signal import resample_poly

        audio, sample_rate = sf.read(path, dtype="float32", always_2d=True)
        mono = np.asarray(audio.mean(axis=1), dtype=np.float32)
        if not mono.size:
            raise ValueError("decoded audio is empty")
        if sample_rate != TARGET_SAMPLE_RATE:
            divisor = math.gcd(int(sample_rate), TARGET_SAMPLE_RATE)
            mono = np.asarray(
                resample_poly(
                    mono,
                    TARGET_SAMPLE_RATE // divisor,
                    int(sample_rate) // divisor,
                ),
                dtype=np.float32,
            )
        windows = sliding_windows(
            mono, TARGET_SAMPLE_RATE, self.window_sec, self.hop_sec
        )
        probability_batches = []
        for start in range(0, len(windows), self.batch_size):
            batch = windows[start : start + self.batch_size]
            inputs = self.extractor(
                batch,
                sampling_rate=TARGET_SAMPLE_RATE,
                return_tensors="pt",
                padding=True,
            )
            inputs = {key: value.to(self.device) for key, value in inputs.items()}
            with self.torch.inference_mode():
                logits = self.model(**inputs).logits
            probability_batches.append(self.torch.sigmoid(logits).cpu().numpy())
        probabilities = np.concatenate(probability_batches, axis=0)
        result = aggregate_scores(
            probabilities,
            self.music_indices,
            self.speech_indices,
            self.noise_indices,
        )
        result.update(
            source_sample_rate=int(sample_rate),
            source_channels=int(audio.shape[1]),
            header_duration_sec=float(audio.shape[0] / sample_rate),
            ast_windows=len(windows),
        )
        return result


def audit_row(
    row: dict[str, Any],
    line_number: int,
    audio_root: Path,
    scorer: ASTScorer,
    model_id: str,
    model_revision: str,
    music_threshold: float,
    noise_threshold: float,
    window_sec: float,
    hop_sec: float,
) -> dict[str, Any]:
    row_id = str(row.get("id") or "").strip()
    if not row_id:
        raise ValueError(f"manifest line {line_number}: missing id")
    audio_value, resolved = resolve_audio(row, audio_root)
    result: dict[str, Any] = {
        "id": row_id,
        "manifest_line": line_number,
        "audio_path": audio_value,
        "resolved_audio_path": str(resolved) if resolved else None,
        "status": "ok",
        "scorer_version": SCORER_VERSION,
        "model_id": model_id,
        "model_revision": model_revision,
        "score_activation": "sigmoid_multilabel",
        "window_sec": window_sec,
        "hop_sec": hop_sec,
        "music_threshold": music_threshold,
        "noise_threshold": noise_threshold,
    }
    if resolved is None or not resolved.is_file():
        result.update(status="missing_audio", error="audio path is missing or unresolved")
        return result
    try:
        result.update(scorer.score(resolved))
        result["music_heavy"] = result["music_score"] >= music_threshold
        result["noise_heavy"] = result["noise_score"] >= noise_threshold
    except Exception as exc:  # noqa: BLE001 - every failed row must persist
        result.update(status="inference_error", error=f"{type(exc).__name__}: {exc}"[:500])
    return result


def read_manifest_rows(
    path: Path, manifest_limit: int = 0
) -> list[tuple[int, str, dict[str, Any]]]:
    values: list[tuple[int, str, dict[str, Any]]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"manifest line {line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"manifest line {line_number}: expected a JSON object")
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                raise ValueError(f"manifest line {line_number}: missing id")
            if row_id in seen:
                raise ValueError(f"manifest line {line_number}: duplicate id: {row_id}")
            seen.add(row_id)
            values.append((line_number, row_id, row))
            if manifest_limit and len(values) >= manifest_limit:
                break
    return values


def manifest_ids(path: Path, manifest_limit: int = 0) -> list[str]:
    return [row_id for _, row_id, _ in read_manifest_rows(path, manifest_limit)]


def existing_finite_number(row: dict[str, Any], field: str, row_id: str) -> float:
    value = row.get(field)
    if isinstance(value, bool):
        raise ValueError(f"existing AST row {row_id} has invalid {field}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"existing AST row {row_id} has invalid {field}") from exc
    if not math.isfinite(number):
        raise ValueError(f"existing AST row {row_id} has invalid {field}")
    return number


def validate_existing_ledger(
    ledger: Path,
    manifest_rows: list[tuple[int, str, dict[str, Any]]],
    model_id: str,
    model_revision: str,
    music_threshold: float,
    noise_threshold: float,
    window_sec: float,
    hop_sec: float,
    manifest_limit: int,
) -> set[str]:
    if not ledger.exists():
        return set()
    expected = {row_id: (line_number, row) for line_number, row_id, row in manifest_rows}
    done: set[str] = set()
    with ledger.open(encoding="utf-8") as source:
        for ledger_line, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"existing AST ledger line {ledger_line}: invalid JSON: {exc.msg}"
                ) from exc
            if not isinstance(row, dict):
                raise ValueError(
                    f"existing AST ledger line {ledger_line}: expected a JSON object"
                )
            row_id = str(row.get("id") or "").strip()
            if not row_id:
                raise ValueError(f"existing AST ledger line {ledger_line}: missing id")
            if row_id in done:
                raise ValueError(f"existing AST ledger line {ledger_line}: duplicate id: {row_id}")
            if row_id not in expected:
                raise ValueError(f"existing AST ledger has ID outside selected manifest: {row_id}")
            if row.get("status") != "ok":
                raise ValueError(
                    f"existing AST row {row_id} has non-ok status: {row.get('status')}"
                )
            expected_text = {
                "scorer_version": SCORER_VERSION,
                "model_id": model_id,
                "model_revision": model_revision,
                "score_activation": "sigmoid_multilabel",
            }
            for field, expected_value in expected_text.items():
                if row.get(field) != expected_value:
                    raise ValueError(f"existing AST row {row_id} has incompatible {field}")
            expected_numbers = {
                "window_sec": window_sec,
                "hop_sec": hop_sec,
                "music_threshold": music_threshold,
                "noise_threshold": noise_threshold,
            }
            for field, expected_value in expected_numbers.items():
                if existing_finite_number(row, field, row_id) != expected_value:
                    raise ValueError(f"existing AST row {row_id} has incompatible {field}")
            if int(existing_finite_number(row, "manifest_limit", row_id)) != manifest_limit:
                raise ValueError(f"existing AST row {row_id} has incompatible manifest_limit")

            manifest_line, manifest_row = expected[row_id]
            if int(existing_finite_number(row, "manifest_line", row_id)) != manifest_line:
                raise ValueError(f"existing AST row {row_id} has incompatible manifest_line")
            manifest_audio, _ = resolve_audio(manifest_row, Path("."))
            if str(row.get("audio_path") or "") != manifest_audio:
                raise ValueError(f"existing AST row {row_id} has incompatible audio_path")

            for field in (
                "header_duration_sec",
                "source_sample_rate",
                "source_channels",
                "ast_windows",
            ):
                if existing_finite_number(row, field, row_id) <= 0:
                    raise ValueError(f"existing AST row {row_id} has non-positive {field}")
            scores = {
                field: existing_finite_number(row, field, row_id)
                for field in (
                    "music_score",
                    "music_score_mean",
                    "speech_score",
                    "speech_score_mean",
                    "noise_score",
                    "noise_score_mean",
                )
            }
            if any(not 0.0 <= score <= 1.0 for score in scores.values()):
                raise ValueError(f"existing AST row {row_id} has score outside [0, 1]")
            for field, score_field, threshold in (
                ("music_heavy", "music_score", music_threshold),
                ("noise_heavy", "noise_score", noise_threshold),
            ):
                if not isinstance(row.get(field), bool):
                    raise ValueError(f"existing AST row {row_id} has non-boolean {field}")
                if row[field] is not (scores[score_field] >= threshold):
                    raise ValueError(f"existing AST row {row_id} has inconsistent {field}")
            done.add(row_id)
    return done


def summarize(
    ledger: Path,
    manifest: Path,
    model_id: str,
    model_revision: str,
    music_threshold: float,
    noise_threshold: float,
    window_sec: float = 10.0,
    hop_sec: float = 5.0,
    manifest_limit: int = 0,
) -> dict[str, Any]:
    expected_ids = manifest_ids(manifest, manifest_limit)
    ledger_ids = []
    status_counts: Counter[str] = Counter()
    rows = 0
    hours = 0.0
    music_heavy_rows = 0
    noise_heavy_rows = 0
    with ledger.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            ledger_ids.append(str(row.get("id") or ""))
            rows += 1
            status_counts[str(row.get("status") or "unknown")] += 1
            hours += float(row.get("header_duration_sec") or 0.0) / 3600.0
            music_heavy_rows += int(row.get("music_heavy") is True)
            noise_heavy_rows += int(row.get("noise_heavy") is True)

    expected_set = set(expected_ids)
    ledger_set = set(ledger_ids)
    duplicate_manifest_ids = len(expected_ids) - len(expected_set)
    duplicate_ledger_ids = len(ledger_ids) - len(ledger_set)
    missing_ids = expected_set - ledger_set
    unexpected_ids = ledger_set - expected_set
    invalid = bool(unexpected_ids or duplicate_manifest_ids or duplicate_ledger_ids)
    coverage_complete = not invalid and not missing_ids
    errors = status_counts.get("missing_audio", 0) + status_counts.get("inference_error", 0)
    if invalid:
        status = "invalid"
    elif not coverage_complete:
        status = "partial"
    elif errors:
        status = "completed_with_errors"
    else:
        status = "complete"
    return {
        "status": status,
        "scorer_version": SCORER_VERSION,
        "generated_at": now(),
        "manifest": str(manifest.resolve()),
        "manifest_sha256": sha256_file(manifest),
        "ledger": str(ledger.resolve()),
        "ledger_bytes": ledger.stat().st_size,
        "ledger_sha256": sha256_file(ledger),
        "model_id": model_id,
        "model_revision": model_revision,
        "score_activation": "sigmoid_multilabel",
        "music_labels": list(MUSIC_LABELS),
        "speech_labels": list(SPEECH_LABELS),
        "noise_labels": list(NOISE_LABELS),
        "music_threshold": music_threshold,
        "noise_threshold": noise_threshold,
        "window_sec": window_sec,
        "hop_sec": hop_sec,
        "manifest_limit": manifest_limit,
        "manifest_rows": len(expected_ids),
        "rows": rows,
        "unique_manifest_ids": len(expected_set),
        "unique_ledger_ids": len(ledger_set),
        "missing_manifest_ids": len(missing_ids),
        "unexpected_ledger_ids": len(unexpected_ids),
        "duplicate_manifest_ids": duplicate_manifest_ids,
        "duplicate_ledger_ids": duplicate_ledger_ids,
        "coverage_complete": coverage_complete,
        "status_counts": dict(sorted(status_counts.items())),
        "scored_hours": round(hours, 6),
        "music_heavy_rows": music_heavy_rows,
        "noise_heavy_rows": noise_heavy_rows,
        "counted_hours": 0.0,
        "counting_rule": "AST scores route quality review and do not imply final TTS acceptance.",
    }


def write_progress_summary(
    args: argparse.Namespace, added: int, run_state: str
) -> dict[str, Any]:
    summary = summarize(
        args.ledger,
        args.manifest,
        args.model_id,
        args.model_revision,
        args.music_threshold,
        args.noise_threshold,
        args.window_sec,
        args.hop_sec,
        args.manifest_limit,
    )
    summary["rows_added_this_run"] = added
    summary["run_state"] = run_state
    write_json_atomic(args.summary, summary)
    return summary


def run(
    args: argparse.Namespace, scorer_factory: type[ASTScorer] = ASTScorer
) -> dict[str, Any]:
    if (
        args.batch_size <= 0
        or args.window_sec <= 0
        or args.hop_sec <= 0
        or args.limit < 0
        or args.manifest_limit < 0
        or args.checkpoint_every <= 0
    ):
        raise ValueError(
            "batch size, window durations, and checkpoint_every must be positive; "
            "limits must be non-negative"
        )
    manifest_rows = read_manifest_rows(args.manifest, args.manifest_limit)
    if not manifest_rows:
        raise ValueError("manifest has no selected rows")
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    done = validate_existing_ledger(
        args.ledger,
        manifest_rows,
        args.model_id,
        args.model_revision,
        args.music_threshold,
        args.noise_threshold,
        args.window_sec,
        args.hop_sec,
        args.manifest_limit,
    )

    scorer: ASTScorer | None = None
    added = 0
    with args.ledger.open("a", encoding="utf-8") as output:
        for line_number, row_id, row in manifest_rows:
            if row_id in done:
                continue
            if scorer is None:
                scorer = scorer_factory(
                    args.model_id,
                    args.model_revision,
                    args.device,
                    args.batch_size,
                    args.window_sec,
                    args.hop_sec,
                )
            result = audit_row(
                row,
                line_number,
                args.audio_root,
                scorer,
                args.model_id,
                args.model_revision,
                args.music_threshold,
                args.noise_threshold,
                args.window_sec,
                args.hop_sec,
            )
            result["manifest_limit"] = args.manifest_limit
            output.write(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
            output.flush()
            done.add(result["id"])
            added += 1
            if added % args.checkpoint_every == 0:
                write_progress_summary(args, added, "running_checkpoint")
            if args.fail_on_row_error and result.get("status") != "ok":
                write_progress_summary(args, added, "failed_row")
                raise RuntimeError(
                    f"AST row {result['id']} failed with status {result.get('status')}"
                )
            if args.limit and added >= args.limit:
                break

    return write_progress_summary(args, added, "finished")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--audio-root", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--model-id", default=DEFAULT_MODEL_ID)
    parser.add_argument("--model-revision", default=DEFAULT_MODEL_REVISION)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--window-sec", type=float, default=10.0)
    parser.add_argument("--hop-sec", type=float, default=5.0)
    parser.add_argument("--music-threshold", type=float, default=0.5)
    parser.add_argument("--noise-threshold", type=float, default=0.5)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--manifest-limit", type=int, default=0)
    parser.add_argument("--checkpoint-every", type=int, default=100)
    parser.add_argument("--fail-on-row-error", action="store_true")
    args = parser.parse_args()

    summary = run(args)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["status"] in {"complete", "partial"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
