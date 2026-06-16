#!/usr/bin/env python3
"""
Fine-tune a WavLM / wav2vec2-BERT encoder for multi-label paralinguistic event detection.

Usage example:
  python training/train_nvv_classifier.py --config training/configs/wavlm_base.yaml \
                                          --annotations data/annotations/train.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch
import yaml
from sklearn.metrics import f1_score
from sklearn.model_selection import train_test_split
from transformers import Trainer, TrainingArguments

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dataset import ParalinguisticEventDataset, collate_fn, load_annotations
from model import SSLClassifier, SSLClassifierConfig


def compute_metrics(eval_pred):
    logits, labels = eval_pred
    probs = torch.sigmoid(torch.tensor(logits)).numpy()
    preds = (probs >= 0.5).astype(int)
    labels = labels.astype(int)

    # Avoid all-zero label rows breaking sklearn
    try:
        macro_f1 = f1_score(labels, preds, average="macro", zero_division=0)
        micro_f1 = f1_score(labels, preds, average="micro", zero_division=0)
    except Exception:
        macro_f1 = micro_f1 = 0.0

    per_label_f1 = f1_score(labels, preds, average=None, zero_division=0)
    metrics = {"macro_f1": round(macro_f1, 4), "micro_f1": round(micro_f1, 4)}
    # caller can access per-label scores via additional logging if desired
    return metrics


def main():
    parser = argparse.ArgumentParser(
        description="Fine-tune SSL classifier for paralinguistic events."
    )
    parser.add_argument(
        "--config", type=Path, default="training/configs/wavlm_base.yaml"
    )
    parser.add_argument(
        "--annotations",
        type=Path,
        required=True,
        help="JSONL annotations (audio_path, start, end, events/labels)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to save fine-tuned model (overrides config)",
    )
    parser.add_argument("--device", default="cuda", help="cuda or cpu")
    args = parser.parse_args()

    with args.config.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    label_list = cfg["data"]["label_list"]
    encoder_name = cfg["model"]["encoder_name"]
    sample_rate = cfg["data"].get("sample_rate", 16000)
    output_dir = args.output_dir or Path(cfg["training"]["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)

    # Save config for reproducibility
    (output_dir / "train_config.yaml").write_text(
        yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8"
    )

    print(f"[train] Loading annotations from {args.annotations}")
    records = load_annotations(args.annotations, label_list=label_list)
    print(f"[train] {len(records)} annotation records")

    if cfg["data"].get("train_test_split"):
        train_recs, eval_recs = train_test_split(
            records,
            test_size=cfg["data"]["train_test_split"]["test_size"],
            random_state=cfg["data"]["train_test_split"].get("random_state", 42),
        )
    else:
        train_recs, eval_recs = records, []

    train_ds = ParalinguisticEventDataset(
        train_recs,
        feature_extractor_name=encoder_name,
        label_list=label_list,
        sample_rate=sample_rate,
        max_length_s=cfg["data"].get("max_segment_length_s", 10.0),
    )
    eval_ds = None
    if eval_recs:
        eval_ds = ParalinguisticEventDataset(
            eval_recs,
            feature_extractor_name=encoder_name,
            label_list=label_list,
            sample_rate=sample_rate,
            max_length_s=cfg["data"].get("max_segment_length_s", 10.0),
        )

    model_cfg = SSLClassifierConfig(
        encoder_name=encoder_name,
        num_labels=len(label_list),
        label_list=label_list,
        multi_label=cfg["model"].get("multi_label", True),
        hidden_dropout=cfg["model"].get("hidden_dropout", 0.1),
        classifier_hidden_dim=cfg["model"].get("classifier_hidden_dim"),
        freeze_encoder=cfg["model"].get("freeze_encoder", False),
    )
    model = SSLClassifier(model_cfg)
    model.to(args.device)

    train_cfg = cfg["training"]
    training_args = TrainingArguments(
        output_dir=str(output_dir),
        num_train_epochs=train_cfg.get("num_train_epochs", 10),
        per_device_train_batch_size=train_cfg.get("per_device_train_batch_size", 8),
        per_device_eval_batch_size=train_cfg.get("per_device_eval_batch_size", 8),
        learning_rate=train_cfg.get("learning_rate", 1e-4),
        warmup_ratio=train_cfg.get("warmup_ratio", 0.1),
        weight_decay=train_cfg.get("weight_decay", 0.01),
        logging_steps=train_cfg.get("logging_steps", 10),
        eval_strategy="epoch" if eval_ds else "no",
        save_strategy="epoch",
        load_best_model_at_end=bool(eval_ds),
        metric_for_best_model="macro_f1" if eval_ds else None,
        greater_is_better=True,
        report_to=train_cfg.get("report_to", []),
        remove_unused_columns=False,
        seed=train_cfg.get("seed", 42),
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
        data_collator=collate_fn,
        compute_metrics=compute_metrics,
    )

    print("[train] Starting training ...")
    trainer.train()

    print(f"[train] Saving model to {output_dir}")
    model.save_pretrained(output_dir)
    print("[train] Done.")


if __name__ == "__main__":
    main()
