"""Optional Weights & Biases tracking. Enabled when WANDB_API_KEY is set (or `wandb login` was
run) and WANDB_DISABLED is not "1"/"true". Everything degrades to log lines when disabled, so the
pipeline never depends on W&B being reachable. The API key is read from the environment only.
"""

from __future__ import annotations

import logging
import os
import socket
from pathlib import Path
from typing import Any

LOG = logging.getLogger("qpipe.tracking")
DEFAULT_PROJECT = "nepali-queryable-corpus"


def _flatten(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "/"))
        elif isinstance(v, (int, float, str, bool)) or v is None:
            out[key] = v
        else:
            out[key] = str(v)
    return out


class Tracker:
    """One W&B run per stage/worker; all stages of one work dir share a group."""

    def __init__(self, stage: str, work: Path, config: dict[str, Any], suffix: str = "") -> None:
        self.stage = stage
        self.run = None
        self.enabled = False
        disabled = os.environ.get("WANDB_DISABLED", "").lower() in ("1", "true", "yes")
        if disabled:
            LOG.info("W&B disabled by WANDB_DISABLED")
            return
        try:
            import wandb
        except ImportError:
            LOG.info("wandb not installed; tracking off")
            return
        has_key = bool(os.environ.get("WANDB_API_KEY")) or bool(wandb.api.api_key)
        if not has_key:
            LOG.info("no WANDB_API_KEY; tracking off")
            return
        group = os.environ.get("QPIPE_RUN_GROUP") or work.name
        name = f"{stage}{('-' + suffix) if suffix else ''}-{socket.gethostname()}"
        try:
            self.run = wandb.init(project=os.environ.get("WANDB_PROJECT", DEFAULT_PROJECT),
                                  entity=os.environ.get("WANDB_ENTITY") or None, group=group, name=name,
                                  job_type=stage, config=_flatten(config), reinit=True)
            self.enabled = True
            LOG.info("W&B run: %s", self.run.url)
        except Exception as exc:  # tracking must never take the pipeline down
            LOG.warning("W&B init failed (%s: %s); tracking off", type(exc).__name__, exc)

    def log(self, metrics: dict[str, Any], step: int | None = None) -> None:
        if not self.enabled:
            return
        try:
            self.run.log(_flatten(metrics), step=step)
        except Exception as exc:
            LOG.warning("W&B log failed: %s: %s", type(exc).__name__, exc)

    def summary(self, values: dict[str, Any]) -> None:
        flat = _flatten(values)
        LOG.info("%s summary: %s", self.stage, flat)
        if not self.enabled:
            return
        try:
            for k, v in flat.items():
                self.run.summary[k] = v
        except Exception as exc:
            LOG.warning("W&B summary failed: %s: %s", type(exc).__name__, exc)

    def table(self, name: str, columns: list[str], rows: list[list[Any]]) -> None:
        if not self.enabled or not rows:
            return
        try:
            import wandb

            self.run.log({name: wandb.Table(columns=columns, data=rows)})
        except Exception as exc:
            LOG.warning("W&B table %s failed: %s: %s", name, type(exc).__name__, exc)

    def audio(self, wav, sample_rate: int, caption: str):
        """A wandb.Audio for use inside table rows (None when tracking is off)."""
        if not self.enabled:
            return None
        import wandb

        return wandb.Audio(wav, sample_rate=sample_rate, caption=caption[:200])

    def artifact_file(self, path: Path, name: str, kind: str = "summary") -> None:
        if not self.enabled or not path.exists():
            return
        try:
            import wandb

            art = wandb.Artifact(name, type=kind)
            art.add_file(str(path))
            self.run.log_artifact(art)
        except Exception as exc:
            LOG.warning("W&B artifact %s failed: %s: %s", name, type(exc).__name__, exc)

    def finish(self, ok: bool) -> None:
        if not self.enabled:
            return
        try:
            self.run.finish(exit_code=0 if ok else 1)
        except Exception as exc:
            LOG.warning("W&B finish failed: %s: %s", type(exc).__name__, exc)
