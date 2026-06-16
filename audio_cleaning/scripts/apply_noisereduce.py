#!/usr/bin/env python3
"""Apply a noisereduce spectral-gate pass to one audio file."""

from __future__ import annotations

import argparse
from pathlib import Path

import noisereduce as nr
import soundfile as sf


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--prop-decrease", type=float, default=0.9)
    parser.add_argument("--stationary", action="store_true")
    args = parser.parse_args()

    source = Path(args.input)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)

    data, sample_rate = sf.read(source, always_2d=True)
    reduced = nr.reduce_noise(
        y=data.T,
        sr=sample_rate,
        stationary=args.stationary,
        prop_decrease=args.prop_decrease,
    ).T
    sf.write(destination, reduced, sample_rate, subtype="PCM_16")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
