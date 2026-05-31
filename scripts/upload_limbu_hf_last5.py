#!/usr/bin/env python3
"""Upload current best and latest Limbu Piper checkpoints with samples to HF."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import HfApi


BLOCKED_TERMS = [
    "christ",
    "jesus",
    "lord",
    "god",
    "kh r i s t",
    "y ɛ s u",
    "d a ŋ b a",
    "n i ŋ w a ʔ ph u m a ŋ",
    "ख्रिस्त",
    "ख्रीष्ट",
    "ये़सु",
    "ये़सुः",
    "येसु",
    "येशु",
    "दाङ्बा",
    "निङ्वाॽफुमाङ",
    "परमेश्वर",
    "प्रभु",
    "पवित्र",
    "बप्तिस",
    "सेसेमाङ",
    "नसाःन्",
    "पावल",
    "पत्रुस",
]


@dataclass(frozen=True)
class Checkpoint:
    path: Path
    tag: str
    epoch: int | None
    step: int | None
    mtime: float
    size: int


def checkpoint_tag(path: Path) -> tuple[str, int | None, int | None]:
    epoch_match = re.search(r"epoch=(\d+)", path.name)
    step_match = re.search(r"step=(\d+)", path.name)
    epoch = int(epoch_match.group(1)) if epoch_match else None
    step = int(step_match.group(1)) if step_match else None
    if epoch is not None:
        suffix = f"-step-{step}" if step is not None else ""
        return f"epoch-{epoch:04d}{suffix}", epoch, step
    return path.stem, epoch, step


def list_checkpoints(run_dir: Path, stable_sec: int) -> list[Checkpoint]:
    ckpt_dir = run_dir / "checkpoints"
    now = time.time()
    out: list[Checkpoint] = []
    for path in sorted(ckpt_dir.glob("epoch=*.ckpt")):
        stat = path.stat()
        if now - stat.st_mtime < stable_sec:
            continue
        tag, epoch, step = checkpoint_tag(path)
        out.append(Checkpoint(path, tag, epoch, step, stat.st_mtime, stat.st_size))
    return sorted(out, key=lambda item: ((item.epoch if item.epoch is not None else -1), item.mtime))


def val_losses_by_epoch(run_dir: Path) -> dict[int, float]:
    try:
        from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    except Exception:
        return {}

    values: dict[int, float] = {}
    for path in sorted((run_dir / "lightning_logs").glob("version_*/events.out.tfevents.*")):
        try:
            accumulator = EventAccumulator(str(path), size_guidance={"scalars": 0})
            accumulator.Reload()
            tags = accumulator.Tags().get("scalars", [])
            if "val_loss" not in tags:
                continue
            epoch_by_step = {}
            if "epoch" in tags:
                epoch_by_step = {int(s.step): int(round(float(s.value))) for s in accumulator.Scalars("epoch")}
            for scalar in accumulator.Scalars("val_loss"):
                epoch = epoch_by_step.get(int(scalar.step))
                if epoch is None:
                    prior = [step for step in epoch_by_step if step <= int(scalar.step)]
                    if prior:
                        epoch = epoch_by_step[max(prior)]
                if epoch is None:
                    continue
                current = values.get(epoch)
                if current is None or float(scalar.value) < current:
                    values[epoch] = float(scalar.value)
        except Exception:
            continue
    return values


def choose_best(checkpoints: list[Checkpoint], run_dir: Path) -> tuple[Checkpoint | None, dict[int, float]]:
    if not checkpoints:
        return None, {}
    losses = val_losses_by_epoch(run_dir)
    scored = [item for item in checkpoints if item.epoch is not None and item.epoch in losses]
    if scored:
        return min(scored, key=lambda item: (losses[item.epoch or -1], -(item.epoch or -1))), losses
    return checkpoints[-1], losses


def allowed(row: dict[str, str]) -> bool:
    text = row.get("text", "")
    phones = row.get("phones", "")
    haystack = f"{text} {phones}".casefold()
    return not any(term.casefold() in haystack for term in BLOCKED_TERMS)


def make_eval_manifest(source: Path, out: Path, count: int) -> None:
    if out.exists():
        return
    rows: list[dict[str, str]] = []
    with source.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            if not row.get("text") or not row.get("phones") or not allowed(row):
                continue
            try:
                duration = float(row.get("duration_sec") or 0)
            except ValueError:
                duration = 0
            if 3.0 <= duration <= 8.5 and 35 <= len(row.get("text", "")) <= 150:
                rows.append(row)
    if not rows:
        raise RuntimeError(f"no eval rows after filtering: {source}")
    indexes = [round(i * (len(rows) - 1) / max(count - 1, 1)) for i in range(min(count, len(rows)))]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as handle:
        fieldnames = ["text_id", "text", "phones", "book_id", "chapter", "verse", "audio_path"]
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for index, row_index in enumerate(indexes, start=1):
            row = rows[row_index]
            writer.writerow(
                {
                    "text_id": f"sample_{index:02d}_neutral",
                    "text": row.get("text", ""),
                    "phones": row.get("phones", ""),
                    "book_id": row.get("book_id", ""),
                    "chapter": row.get("chapter", ""),
                    "verse": row.get("verse", ""),
                    "audio_path": row.get("audio_path", ""),
                }
            )


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def render_samples(args: argparse.Namespace, ckpt: Checkpoint, speakers: list[str]) -> Path:
    root = args.artifact_dir / "samples" / ckpt.tag
    for speaker in speakers:
        out_dir = root / speaker
        marker = out_dir / ".rendered"
        if marker.exists():
            continue
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        run(
            [
                sys.executable,
                str(args.render_script),
                "--checkpoint",
                str(ckpt.path),
                "--dataset-config",
                str(args.dataset_config),
                "--eval-manifest",
                str(args.eval_manifest),
                "--out-dir",
                str(out_dir),
                "--speaker",
                speaker,
                "--device",
                args.render_device,
                "--length-scale",
                "1.0",
            ]
        )
        marker.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n", encoding="utf-8")
    return root


def copy_metadata(args: argparse.Namespace, selected: list[Checkpoint], best: Checkpoint | None, losses: dict[int, float]) -> Path:
    meta = args.artifact_dir / "metadata"
    meta.mkdir(parents=True, exist_ok=True)
    for path in [
        args.dataset_config,
        args.source_manifest,
        args.eval_manifest,
        args.run_dir.parent / "source" / "stats.json",
        args.run_dir.parent / "dataset" / "preprocess_stats.json",
        args.run_dir.parent / "dataset" / "limbu_phone_id_map_report.json",
        args.run_dir.parent / "logs" / "train_wrapper.log",
        args.render_script,
        Path(__file__),
    ]:
        if path.exists():
            shutil.copy2(path, meta / path.name)
    summary = {
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "run_dir": str(args.run_dir),
        "best": None
        if best is None
        else {
            "tag": best.tag,
            "epoch": best.epoch,
            "step": best.step,
            "path": str(best.path),
            "val_loss": losses.get(best.epoch) if best.epoch is not None else None,
        },
        "selected_last": [
            {
                "tag": item.tag,
                "epoch": item.epoch,
                "step": item.step,
                "path": str(item.path),
                "val_loss": losses.get(item.epoch) if item.epoch is not None else None,
            }
            for item in selected
        ],
    }
    (meta / "upload_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta


def write_readme(args: argparse.Namespace, selected: list[Checkpoint], best: Checkpoint | None, speakers: list[str], losses: dict[int, float]) -> Path:
    path = args.artifact_dir / "README.md"
    lines = [
        "---",
        "license: other",
        "language:",
        "- lif",
        "tags:",
        "- piper",
        "- tts",
        "- limbu",
        "- multi-speaker",
        "- work-in-progress",
        "---",
        "",
        "# Limbu Piper TTS - subcluster multi-speaker run",
        "",
        "This is a work-in-progress Piper+ warmstart run using four Limbu speaker subclusters.",
        "",
        "## Speaker IDs",
        "",
        *[f"- `{speaker}`" for speaker in speakers],
        "",
        "## Uploaded checkpoints",
        "",
    ]
    if best:
        lines.extend(
            [
                f"- Best: `{best.tag}` (`best/best.ckpt`)",
                f"- Best val_loss: `{losses.get(best.epoch)}`" if best.epoch in losses else "- Best selected by latest checkpoint fallback",
            ]
        )
    lines.extend(["", "Latest uploaded checkpoints:", ""])
    for item in selected:
        loss = losses.get(item.epoch) if item.epoch is not None else None
        loss_text = f", val_loss={loss:.6f}" if isinstance(loss, float) else ""
        lines.append(f"- `{item.tag}` epoch={item.epoch} step={item.step}{loss_text}")
    lines.extend(["", "Samples are rendered for every speaker ID under `samples/<checkpoint>/<speaker>/`."])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def upload_file(api: HfApi, args: argparse.Namespace, path: Path, remote: str) -> None:
    print(f"upload file {path} -> {remote}", flush=True)
    api.upload_file(
        repo_id=args.repo_id,
        repo_type=args.repo_type,
        path_or_fileobj=str(path),
        path_in_repo=remote,
        commit_message=f"Upload {remote}",
    )


def upload_folder(api: HfApi, args: argparse.Namespace, path: Path, remote: str) -> None:
    print(f"upload folder {path} -> {remote}", flush=True)
    api.upload_folder(
        repo_id=args.repo_id,
        repo_type=args.repo_type,
        folder_path=str(path),
        path_in_repo=remote,
        commit_message=f"Upload {remote}",
    )


def upload_once(args: argparse.Namespace) -> dict[str, object]:
    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    state_path = args.artifact_dir / "last5_uploaded_state.json"
    if state_path.exists():
        try:
            uploaded_state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            uploaded_state = {}
    else:
        uploaded_state = {}
    uploaded_checkpoints = set(uploaded_state.get("checkpoints", []))
    uploaded_samples = set(uploaded_state.get("samples", []))
    uploaded_best = str(uploaded_state.get("best", ""))

    make_eval_manifest(args.source_manifest, args.eval_manifest, args.num_eval_samples)

    config = json.loads(args.dataset_config.read_text(encoding="utf-8"))
    speakers = sorted(config.get("speaker_id_map", {}), key=lambda speaker: config["speaker_id_map"][speaker])
    checkpoints = list_checkpoints(args.run_dir, args.stable_sec)
    selected = checkpoints[-args.last_n :]
    best, losses = choose_best(checkpoints, args.run_dir)
    to_render = list({item.tag: item for item in ([best] if best else []) + selected}.values())

    for ckpt in to_render:
        render_samples(args, ckpt, speakers)

    api = HfApi()
    api.create_repo(args.repo_id, repo_type=args.repo_type, private=args.private, exist_ok=True)

    meta = copy_metadata(args, selected, best, losses)
    readme = write_readme(args, selected, best, speakers, losses)
    upload_file(api, args, readme, "README.md")
    upload_folder(api, args, meta, "metadata")

    for ckpt in selected:
        if ckpt.tag not in uploaded_checkpoints:
            upload_file(api, args, ckpt.path, f"checkpoints/last5/{ckpt.tag}.ckpt")
            uploaded_checkpoints.add(ckpt.tag)
        if ckpt.tag not in uploaded_samples:
            upload_folder(api, args, args.artifact_dir / "samples" / ckpt.tag, f"samples/{ckpt.tag}")
            uploaded_samples.add(ckpt.tag)

    if best is not None:
        if best.tag != uploaded_best:
            upload_file(api, args, best.path, "best/best.ckpt")
            upload_file(api, args, args.dataset_config, "best/config.json")
            upload_folder(api, args, args.artifact_dir / "samples" / best.tag, "best/samples")
            uploaded_best = best.tag

    status = {
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "selected": [item.tag for item in selected],
        "best": best.tag if best else None,
        "repo_id": args.repo_id,
    }
    (args.artifact_dir / "last5_upload_status.json").write_text(json.dumps(status, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    state_path.write_text(
        json.dumps(
            {
                "checkpoints": sorted(uploaded_checkpoints),
                "samples": sorted(uploaded_samples),
                "best": uploaded_best,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    upload_file(api, args, args.artifact_dir / "last5_upload_status.json", "metadata/last5_upload_status.json")
    upload_file(api, args, state_path, "metadata/last5_uploaded_state.json")
    return status


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-id", default="ampixa/limbu-piper-lifwbt")
    parser.add_argument("--repo-type", default="model")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--dataset-config", type=Path, required=True)
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--eval-manifest", type=Path, required=True)
    parser.add_argument("--render-script", type=Path, required=True)
    parser.add_argument("--last-n", type=int, default=5)
    parser.add_argument("--stable-sec", type=int, default=120)
    parser.add_argument("--num-eval-samples", type=int, default=4)
    parser.add_argument("--render-device", default="cpu")
    parser.add_argument("--private", action="store_true")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--interval-sec", type=int, default=900)
    args = parser.parse_args()
    return args


def main() -> int:
    args = parse_args()
    if not args.watch:
        print(json.dumps(upload_once(args), indent=2, sort_keys=True))
        return 0
    while True:
        try:
            print(json.dumps(upload_once(args), indent=2, sort_keys=True), flush=True)
        except Exception as exc:
            print(f"upload cycle failed: {type(exc).__name__}: {exc}", flush=True)
        time.sleep(args.interval_sec)


if __name__ == "__main__":
    raise SystemExit(main())
