#!/usr/bin/env python3
"""Watch Limbu Piper training checkpoints, render samples, and upload to HF."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import HfApi


ROOT = Path("/home/ubuntu/limbu_piper")
RUN_DIR = ROOT / "training/lifwbt_single/run_warmstart_001"
DATASET_CONFIG = ROOT / "training/lifwbt_single/dataset/config.json"
SOURCE_MANIFEST = ROOT / "source_ljspeech_single/manifest.tsv"
ARTIFACT_DIR = ROOT / "hf_artifacts"
EVAL_MANIFEST = ARTIFACT_DIR / "eval_manifest.tsv"
STATUS_PATH = ARTIFACT_DIR / "watch_status.json"
RENDER_SCRIPT = ROOT / "scripts/render_limbu_piper_eval.py"
EVAL_SAMPLE_POLICY = "neutral_no_christ_reference_v1"
BLOCKED_EVAL_TERMS = [
    "christ",
    "jesus",
    "lord",
    "god",
    "messiah",
    "savior",
    "saviour",
    "holy",
    "spirit",
    "gospel",
    "cross",
    "crucif",
    "resurrect",
    "bapt",
    "kh r i s t",
    "y ɛ s u",
    "y e s u",
    "d a ŋ b a",
    "n i ŋ w a ʔ ph u m a ŋ",
    "b ɔ p t i s",
    "b a p t i s",
    "s e s e m a ŋ",
    "m a ŋ s e w a",
    "s e w a",
    "n ɔ s a ː n",
    "p a w ɔ l",
    "p ɔ t r u s",
    "k ɔ r n a l",
    "a b r a h a m",
    "m o s",
    "d a u d",
    "y ɔ h u d",
    "i s r a e l",
    "ph ɔ r i s i",
    "s ɔ d u k",
    "ख्रिस्त",
    "ख्रिस्ट",
    "ख्रीष्ट",
    "ये़सु",
    "ये़सुः",
    "येशु",
    "येसु",
    "दाङ्बा",
    "निङ्वाॽफुमाङ",
    "परमेश्वर",
    "प्रभु",
    "सुसमाचार",
    "पवित्र",
    "आत्मा",
    "क्रूस",
    "बप्तिस्मा",
    "बप्तिस",
    "सेसेमाङ",
    "माङ्सेवा",
    "सेवा",
    "नसाःन्",
    "पावल",
    "पत्रुस",
    "कर्नालियस",
    "अब्राहाम",
    "मोसा",
    "दाऊद",
    "यहूदा",
    "यहुदी",
    "इस्राएल",
    "फरिसी",
    "सदुकी",
    "आराधना",
    "मन्दिर",
    "याजक",
    "शैतान",
]


@dataclass(frozen=True)
class CheckpointInfo:
    path: Path
    tag: str
    epoch: int | None
    step: int | None
    mtime: float
    size: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-id", default="ampixa/limbu-piper-lifwbt")
    parser.add_argument("--repo-type", default="model")
    parser.add_argument("--run-dir", type=Path, default=RUN_DIR)
    parser.add_argument("--dataset-config", type=Path, default=DATASET_CONFIG)
    parser.add_argument("--source-manifest", type=Path, default=SOURCE_MANIFEST)
    parser.add_argument("--artifact-dir", type=Path, default=ARTIFACT_DIR)
    parser.add_argument("--eval-manifest", type=Path, default=EVAL_MANIFEST)
    parser.add_argument("--render-script", type=Path, default=RENDER_SCRIPT)
    parser.add_argument("--interval-sec", type=int, default=300)
    parser.add_argument("--stable-sec", type=int, default=120)
    parser.add_argument("--num-eval-samples", type=int, default=6)
    parser.add_argument("--training-pid", type=int, default=0)
    parser.add_argument("--min-final-epoch", type=int, default=0)
    parser.add_argument("--stopped-wrapper-pid", type=int, default=0)
    parser.add_argument("--tmux-session", default="limbu_piper_train")
    parser.add_argument("--shutdown-when-done", action="store_true")
    parser.add_argument("--private", action="store_true")
    return parser.parse_args()


def run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=check, text=True)


def python_bin() -> str:
    return sys.executable


def checkpoint_tag(path: Path) -> tuple[str, int | None, int | None]:
    name = path.name
    epoch_match = re.search(r"epoch=(\d+)", name)
    step_match = re.search(r"step=(\d+)", name)
    epoch = int(epoch_match.group(1)) if epoch_match else None
    step = int(step_match.group(1)) if step_match else None
    if name == "last.ckpt":
        return "last", epoch, step
    if epoch is not None:
        step_part = f"-step-{step}" if step is not None else ""
        return f"epoch-{epoch:04d}{step_part}", epoch, step
    return path.stem, epoch, step


def list_checkpoints(run_dir: Path, stable_sec: int) -> list[CheckpointInfo]:
    ckpt_dir = run_dir / "checkpoints"
    now = time.time()
    items: list[CheckpointInfo] = []
    if not ckpt_dir.exists():
        return items
    for path in sorted(ckpt_dir.glob("*.ckpt")):
        stat = path.stat()
        if now - stat.st_mtime < stable_sec:
            continue
        tag, epoch, step = checkpoint_tag(path)
        items.append(CheckpointInfo(path, tag, epoch, step, stat.st_mtime, stat.st_size))
    return items


def training_alive(pid: int) -> bool:
    if pid <= 0:
        result = subprocess.run(["pgrep", "-f", "python -m piper_train"], text=True, stdout=subprocess.PIPE)
        return bool(result.stdout.strip())
    proc_stat = Path(f"/proc/{pid}/stat")
    if not proc_stat.exists():
        return False
    try:
        state = proc_stat.read_text(encoding="utf-8").split()[2]
    except Exception:
        return True
    return state not in {"Z", "X"}


def eval_row_allowed(row: dict[str, str]) -> bool:
    text = row.get("text", "")
    phones = row.get("phones", "")
    haystack = " ".join([text, phones]).casefold()
    return not any(term.casefold() in haystack for term in BLOCKED_EVAL_TERMS)


def existing_eval_manifest_allowed(out: Path) -> bool:
    policy_path = out.with_suffix(out.suffix + ".policy")
    if not out.exists() or not policy_path.exists():
        return False
    if policy_path.read_text(encoding="utf-8").strip() != EVAL_SAMPLE_POLICY:
        return False
    with out.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        return all(eval_row_allowed(row) for row in reader)


def make_eval_manifest(source: Path, out: Path, count: int) -> None:
    if existing_eval_manifest_allowed(out):
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []
    with source.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            text = row.get("text", "")
            phones = row.get("phones", "")
            if not text or not phones:
                continue
            try:
                duration = float(row.get("duration_sec") or 0)
            except ValueError:
                duration = 0
            if 3.0 <= duration <= 9.0 and 35 <= len(text) <= 150 and eval_row_allowed(row):
                rows.append(row)
    if not rows:
        raise RuntimeError(f"no suitable eval rows found in {source}")
    if len(rows) <= count:
        chosen = rows
    else:
        indexes = [round(i * (len(rows) - 1) / max(count - 1, 1)) for i in range(count)]
        chosen = [rows[index] for index in indexes]
    with out.open("w", encoding="utf-8", newline="") as handle:
        fieldnames = ["text_id", "text", "phones", "book_id", "chapter", "verse", "audio_path"]
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for index, row in enumerate(chosen, start=1):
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
    out.with_suffix(out.suffix + ".policy").write_text(EVAL_SAMPLE_POLICY + "\n", encoding="utf-8")
    print(f"wrote eval manifest {out}", flush=True)


def render_samples(args: argparse.Namespace, ckpt: CheckpointInfo, *, force: bool = False) -> Path:
    out_dir = args.artifact_dir / "samples" / ckpt.tag
    marker = out_dir / ".rendered"
    if marker.exists() and not force:
        return out_dir
    if force and out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    run(
        [
            python_bin(),
            str(args.render_script),
            "--checkpoint",
            str(ckpt.path),
            "--dataset-config",
            str(args.dataset_config),
            "--eval-manifest",
            str(args.eval_manifest),
            "--out-dir",
            str(out_dir),
            "--device",
            "cpu",
            "--length-scale",
            "1.0",
        ]
    )
    marker.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n", encoding="utf-8")
    return out_dir


def write_model_card(args: argparse.Namespace, best: CheckpointInfo | None, checkpoints: list[CheckpointInfo]) -> Path:
    readme = args.artifact_dir / "README.md"
    lines = [
        "---",
        "license: other",
        "language:",
        "- lif",
        "tags:",
        "- piper",
        "- tts",
        "- limbu",
        "- work-in-progress",
        "---",
        "",
        "# Limbu Piper TTS (LIFWBT)",
        "",
        "Work-in-progress Limbu TTS trained from timestamped cleaned Bible audio chunks.",
        "",
        "## Training shape",
        "",
        "- Base: Piper+ multilingual base warmstart",
        "- Data kept: 5,989 chunks / about 18.37 hours",
        "- Speaker layout: one real speaker slot (`limbu_bible_voice`) plus one unused compatibility slot",
        "- Audio: 22.05 kHz",
        "- Duration predictor: trainable",
        "- WavLM discriminator: disabled for this run",
        "",
        "## Files",
        "",
        "- `best/best.ckpt`: selected best checkpoint after training finalization",
        "- `best/config.json`: matching Piper dataset config",
        "- `samples/warmstart-base/`: fixed evaluation renders before Limbu fine-tuning",
        "- `samples/<epoch>/`: fixed evaluation renders from different epoch checkpoints",
        "- `metadata/`: eval manifest, preprocessing stats, speaker estimate, and progress summaries",
        "",
        "Best checkpoint selection uses the lowest TensorBoard `val_loss` by epoch when available; otherwise it falls back to the latest epoch checkpoint.",
        "",
    ]
    if best is not None:
        lines.extend(
            [
                "## Current best",
                "",
                f"- Tag: `{best.tag}`",
                f"- Source checkpoint: `{best.path.name}`",
                f"- Epoch: `{best.epoch}`",
                f"- Step: `{best.step}`",
                "",
            ]
        )
    if checkpoints:
        lines.extend(["## Uploaded epoch sample checkpoints", ""])
        for item in checkpoints[-20:]:
            lines.append(f"- `{item.tag}`")
        lines.append("")
    readme.write_text("\n".join(lines), encoding="utf-8")
    return readme


def upload_path(api: HfApi, args: argparse.Namespace, local: Path, remote: str) -> None:
    if local.is_dir():
        api.upload_folder(
            repo_id=args.repo_id,
            repo_type=args.repo_type,
            folder_path=str(local),
            path_in_repo=remote,
            commit_message=f"Upload {remote}",
        )
    else:
        api.upload_file(
            repo_id=args.repo_id,
            repo_type=args.repo_type,
            path_or_fileobj=str(local),
            path_in_repo=remote,
            commit_message=f"Upload {remote}",
        )


def load_seen_tags(args: argparse.Namespace) -> set[str]:
    status_path = args.artifact_dir / "watch_status.json"
    if not status_path.exists():
        return set()
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except Exception:
        return set()
    return {str(item) for item in status.get("seen", [])}


def uploaded_from_seen(args: argparse.Namespace, seen_tags: set[str]) -> list[CheckpointInfo]:
    checkpoints = list_checkpoints(args.run_dir, stable_sec=0)
    return [item for item in checkpoints if item.path.name != "last.ckpt" and item.tag in seen_tags]


def copy_metadata(args: argparse.Namespace) -> Path:
    meta = args.artifact_dir / "metadata"
    meta.mkdir(parents=True, exist_ok=True)
    candidates = [
        args.eval_manifest,
        ROOT / "training/lifwbt_single/dataset/config.json",
        ROOT / "training/lifwbt_single/dataset/preprocess_stats.json",
        ROOT / "training/lifwbt_single/dataset/limbu_phone_id_map_report.json",
        ROOT / "source_ljspeech_single/stats.json",
        ROOT / "speaker_estimate_full/speaker_estimate.json",
        ROOT / "training/lifwbt_single/logs/train_wrapper.log",
        ROOT / "scripts/render_limbu_piper_eval.py",
        ROOT / "scripts/watch_limbu_hf_upload.py",
        ROOT / "scripts/run_limbu_piper_train_remote.sh",
    ]
    for path in candidates:
        if path.exists():
            shutil.copy2(path, meta / path.name)
    return meta


def val_losses_by_epoch(run_dir: Path) -> dict[int, float]:
    try:
        from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    except Exception:
        return {}

    values: dict[int, float] = {}
    log_root = run_dir / "lightning_logs"
    for path in sorted(log_root.glob("version_*/events.out.tfevents.*")):
        try:
            accumulator = EventAccumulator(str(path), size_guidance={"scalars": 0})
            accumulator.Reload()
            scalar_tags = accumulator.Tags().get("scalars", [])
            if "val_loss" not in scalar_tags or "epoch" not in scalar_tags:
                continue
            epoch_by_step = {
                int(scalar.step): int(round(float(scalar.value)))
                for scalar in accumulator.Scalars("epoch")
            }
            for scalar in accumulator.Scalars("val_loss"):
                epoch = epoch_by_step.get(int(scalar.step))
                if epoch is None:
                    prior_steps = [step for step in epoch_by_step if step <= int(scalar.step)]
                    if prior_steps:
                        epoch = epoch_by_step[max(prior_steps)]
                if epoch is not None:
                    current = values.get(epoch)
                    if current is None or float(scalar.value) < current:
                        values[epoch] = float(scalar.value)
        except Exception:
            continue
    return values


def choose_best(checkpoints: list[CheckpointInfo], run_dir: Path | None = None) -> CheckpointInfo | None:
    usable = [item for item in checkpoints if item.path.name != "last.ckpt"]
    if not usable:
        usable = checkpoints
    if not usable:
        return None
    if run_dir is not None:
        val_losses = val_losses_by_epoch(run_dir)
        scored: list[tuple[float, int, CheckpointInfo]] = []
        for item in usable:
            if item.epoch is not None and item.epoch in val_losses:
                scored.append((val_losses[item.epoch], -(item.epoch or -1), item))
        if scored:
            return sorted(scored, key=lambda entry: (entry[0], entry[1]))[0][2]
    return sorted(usable, key=lambda item: ((item.epoch if item.epoch is not None else -1), item.mtime))[-1]


def latest_checkpoint_epoch(checkpoints: list[CheckpointInfo]) -> int | None:
    epochs = [item.epoch for item in checkpoints if item.path.name != "last.ckpt" and item.epoch is not None]
    if not epochs:
        return None
    return max(epochs)


def write_status(args: argparse.Namespace, status: dict) -> None:
    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    (args.artifact_dir / "watch_status.json").write_text(
        json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def finalize(api: HfApi, args: argparse.Namespace, uploaded: list[CheckpointInfo]) -> None:
    checkpoints = list_checkpoints(args.run_dir, stable_sec=0)
    best = choose_best(checkpoints, args.run_dir)
    if best is not None:
        render_samples(args, best, force=True)
    meta = copy_metadata(args)
    readme = write_model_card(args, best, uploaded)
    upload_path(api, args, readme, "README.md")
    upload_path(api, args, meta, "metadata")
    if best is not None:
        upload_path(api, args, best.path, "best/best.ckpt")
        upload_path(api, args, args.dataset_config, "best/config.json")
        best_samples = args.artifact_dir / "samples" / best.tag
        if best_samples.exists():
            upload_path(api, args, best_samples, f"samples/{best.tag}")
    summary = {
        "finalized_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "best": None
        if best is None
        else {
            "tag": best.tag,
            "path": str(best.path),
            "epoch": best.epoch,
            "step": best.step,
            "size": best.size,
        },
        "uploaded_sample_tags": [item.tag for item in uploaded],
    }
    summary_path = args.artifact_dir / "final_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    upload_path(api, args, summary_path, "metadata/final_summary.json")


def stop_training_shell(args: argparse.Namespace) -> None:
    if args.stopped_wrapper_pid:
        subprocess.run(["kill", "-KILL", str(args.stopped_wrapper_pid)], check=False)
    if args.tmux_session:
        subprocess.run(["tmux", "kill-session", "-t", args.tmux_session], check=False)


def main() -> int:
    args = parse_args()
    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    make_eval_manifest(args.source_manifest, args.eval_manifest, args.num_eval_samples)

    api = HfApi()
    api.create_repo(args.repo_id, repo_type=args.repo_type, private=args.private, exist_ok=True)
    uploaded_tags: set[str] = load_seen_tags(args)
    uploaded: list[CheckpointInfo] = uploaded_from_seen(args, uploaded_tags)

    while True:
        checkpoints = list_checkpoints(args.run_dir, args.stable_sec)
        for ckpt in checkpoints:
            if ckpt.path.name == "last.ckpt":
                continue
            if ckpt.tag in uploaded_tags:
                continue
            try:
                samples = render_samples(args, ckpt)
                upload_path(api, args, samples, f"samples/{ckpt.tag}")
                upload_path(api, args, ckpt.path, f"checkpoints/{ckpt.tag}.ckpt")
                current_best = choose_best(checkpoints, args.run_dir)
                if current_best is not None and current_best.tag == ckpt.tag:
                    upload_path(api, args, ckpt.path, "best/best.ckpt")
                    upload_path(api, args, args.dataset_config, "best/config.json")
                uploaded_tags.add(ckpt.tag)
                uploaded.append(ckpt)
                meta = copy_metadata(args)
                readme = write_model_card(args, current_best, uploaded)
                upload_path(api, args, readme, "README.md")
                upload_path(api, args, meta, "metadata")
            except Exception as exc:
                print(f"failed processing {ckpt.path}: {exc}", flush=True)
        alive = training_alive(args.training_pid)
        latest_epoch = latest_checkpoint_epoch(checkpoints)
        premature_stop = (
            not alive
            and args.min_final_epoch > 0
            and (latest_epoch is None or latest_epoch < args.min_final_epoch)
        )
        write_status(
            args,
            {
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "training_alive": alive,
                "latest_checkpoint_epoch": latest_epoch,
                "min_final_epoch": args.min_final_epoch,
                "premature_stop": premature_stop,
                "seen": sorted(uploaded_tags),
                "checkpoint_count": len(checkpoints),
            },
        )
        if premature_stop:
            print(
                f"training stopped before min final epoch {args.min_final_epoch}; "
                f"latest checkpoint epoch is {latest_epoch}; not finalizing or shutting down",
                flush=True,
            )
            time.sleep(args.interval_sec)
            continue
        if not alive:
            print("training is no longer alive; finalizing upload", flush=True)
            finalize(api, args, uploaded)
            stop_training_shell(args)
            if args.shutdown_when_done:
                subprocess.run(["sudo", "shutdown", "-h", "now"], check=False)
            return 0
        time.sleep(args.interval_sec)


if __name__ == "__main__":
    raise SystemExit(main())
