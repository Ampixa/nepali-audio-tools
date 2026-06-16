"""Shared helpers for the paralinguistic pipeline."""
from __future__ import annotations

import os
from pathlib import Path

import yaml


def load_config(config_path: str | Path = "config/default.yaml") -> dict:
    """Load the pipeline YAML config."""
    config_path = Path(config_path)
    with config_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_hf_token(token: str | None = None) -> str | None:
    """Return an HF token from arg, env var HF_TOKEN, or ~/.fmw file."""
    if token:
        return token
    env_token = os.environ.get("HF_TOKEN")
    if env_token:
        return env_token
    dotfmw = Path.home() / ".fmw"
    if dotfmw.exists():
        with dotfmw.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("HF_TOKEN="):
                    return line.split("=", 1)[1].strip()
    return None
