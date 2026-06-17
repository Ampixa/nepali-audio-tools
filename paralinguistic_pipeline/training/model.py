"""
Generic SSL audio classifier for paralinguistic event detection.

Supports any Hugging Face wav2vec2/wavlm/wav2vec2-bert encoder.
The head is a simple mean-pooled frame classifier with optional dropout.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from transformers import AutoFeatureExtractor, AutoModel, PretrainedConfig


class SSLClassifierConfig(PretrainedConfig):
    """Lightweight config wrapper for SSLClassifier."""

    model_type = "ssl_classifier"

    def __init__(
        self,
        encoder_name: str = "microsoft/wavlm-base",
        num_labels: int | None = None,
        label_list: list[str] | None = None,
        multi_label: bool = True,
        hidden_dropout: float = 0.1,
        classifier_hidden_dim: int | None = None,
        freeze_encoder: bool = False,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.encoder_name = encoder_name
        self.label_list = label_list or (
            [f"label_{i}" for i in range(num_labels)] if num_labels else []
        )
        self.num_labels = num_labels if num_labels is not None else len(self.label_list)
        self.multi_label = multi_label
        self.hidden_dropout = hidden_dropout
        self.classifier_hidden_dim = classifier_hidden_dim
        self.freeze_encoder = freeze_encoder

    @classmethod
    def from_json(cls, path: str | Path) -> "SSLClassifierConfig":
        path = Path(path)
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return cls(**data)


class SSLClassifier(nn.Module):
    """
    Multi-label classifier built on a frozen/fine-tuned SSL encoder.

    Expects raw 16 kHz mono waveform inputs (numpy arrays or torch tensors).
    """

    def __init__(self, config: SSLClassifierConfig):
        super().__init__()
        self.config = config
        self.encoder = AutoModel.from_pretrained(config.encoder_name)
        if config.freeze_encoder:
            for param in self.encoder.parameters():
                param.requires_grad = False

        hidden_size = self.encoder.config.hidden_size
        self.dropout = nn.Dropout(config.hidden_dropout)

        if config.classifier_hidden_dim:
            self.classifier = nn.Sequential(
                nn.Linear(hidden_size, config.classifier_hidden_dim),
                nn.ReLU(),
                nn.Dropout(config.hidden_dropout),
                nn.Linear(config.classifier_hidden_dim, config.num_labels),
            )
        else:
            self.classifier = nn.Linear(hidden_size, config.num_labels)

        self._feature_extractor = None

    @property
    def feature_extractor(self):
        if self._feature_extractor is None:
            self._feature_extractor = AutoFeatureExtractor.from_pretrained(
                self.config.encoder_name
            )
        return self._feature_extractor

    def forward(
        self,
        input_values: torch.Tensor,
        attention_mask: torch.Tensor | None = None,
        labels: torch.Tensor | None = None,
    ) -> dict[str, torch.Tensor]:
        outputs = self.encoder(
            input_values=input_values,
            attention_mask=attention_mask,
            return_dict=True,
        )
        # Mean-pool over the encoder time dimension.
        # The SSL encoder downsamples the raw waveform, so its time dimension is
        # much shorter than the feature-extractor attention_mask. We therefore
        # pool directly over hidden_states instead of applying the input mask.
        pooled = outputs.last_hidden_state.mean(dim=1)

        pooled = self.dropout(pooled)
        logits = self.classifier(pooled)

        loss = None
        if labels is not None:
            if self.config.multi_label:
                loss_fct = nn.BCEWithLogitsLoss()
            else:
                loss_fct = nn.CrossEntropyLoss()
            loss = loss_fct(logits, labels)

        return {"loss": loss, "logits": logits}

    def predict(
        self,
        audio: np.ndarray | torch.Tensor,
        sr: int = 16000,
        device: torch.device | str | None = None,
    ) -> torch.Tensor:
        """Return logits for a single audio example."""
        if device is None:
            device = next(self.parameters()).device
        self.eval()

        if isinstance(audio, np.ndarray):
            audio = torch.from_numpy(audio).float()
        if audio.ndim == 1:
            audio = audio.unsqueeze(0)
        audio = audio.to(device)

        with torch.no_grad():
            inputs = self.feature_extractor(
                audio.squeeze(0).cpu().numpy(),
                sampling_rate=sr,
                return_tensors="pt",
                padding=True,
            )
            input_values = inputs["input_values"].to(device)
            attention_mask = inputs.get("attention_mask")
            if attention_mask is not None:
                attention_mask = attention_mask.to(device)
            outputs = self.forward(input_values, attention_mask=attention_mask)
        return outputs["logits"]

    def save_pretrained(self, save_directory: str | Path):
        """Save model weights and config for later inference/training."""
        save_directory = Path(save_directory)
        save_directory.mkdir(parents=True, exist_ok=True)
        torch.save(self.state_dict(), save_directory / "pytorch_model.bin")
        self.config.save_pretrained(save_directory)
        # Also save a human-readable label list
        (save_directory / "label_list.json").write_text(
            json.dumps(self.config.label_list, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    @classmethod
    def from_pretrained(cls, model_directory: str | Path):
        """Load a SSLClassifier from a directory containing config + weights."""
        model_directory = Path(model_directory)
        config_path = model_directory / "config.json"
        config = SSLClassifierConfig.from_json(config_path)
        model = cls(config)
        state_dict = torch.load(
            model_directory / "pytorch_model.bin",
            map_location="cpu",
            weights_only=True,
        )
        model.load_state_dict(state_dict)
        return model
