#!/usr/bin/env python3
"""
Streamlit dashboard for inspecting paralinguistic pipeline outputs.

Run with:
    cd paralinguistic_pipeline
    source .venv/bin/activate
    streamlit run scripts/dashboard.py

What it shows:
  - Per-audio waveform with segment / word / event overlays
  - Playable audio clips for each segment or event
  - Filterable tables of segments, words, and events
"""
from __future__ import annotations

import json
from pathlib import Path

import librosa
import matplotlib
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st

# Pick a font that can render Devanagari labels in the waveform plot.
for _devanagari_font in (
    "Noto Sans Devanagari",
    "Kohinoor Devanagari",
    "Arial Unicode MS",
    "Hiragino Sans",
):
    try:
        matplotlib.rcParams["font.family"] = _devanagari_font
        break
    except Exception:
        continue


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def discover_outputs(base_dir: Path) -> dict[str, Path]:
    """Return standard output files, preferring final annotations."""
    return {
        "final_annotations": base_dir / "data" / "annotations" / "final_annotations.jsonl",
        "aligned_segments": base_dir / "data" / "interim" / "aligned_segments.jsonl",
        "events": base_dir / "data" / "interim" / "events.jsonl",
    }


def load_annotations(base_dir: Path) -> list[dict]:
    paths = discover_outputs(base_dir)
    if paths["final_annotations"].exists():
        return load_jsonl(paths["final_annotations"])
    return load_jsonl(paths["aligned_segments"])


def load_events(base_dir: Path) -> list[dict]:
    return load_jsonl(discover_outputs(base_dir)["events"])


def decimate_waveform(y: np.ndarray, sr: int, max_points: int = 20_000) -> tuple[np.ndarray, float]:
    """Down-sample a waveform for plotting without loading too many points."""
    if len(y) <= max_points:
        return y, 1.0
    hop = int(np.ceil(len(y) / max_points))
    # Use simple block max to keep transients visible.
    n = len(y) // hop
    y = y[: n * hop].reshape(n, hop)
    y = np.max(np.abs(y), axis=1)
    return y, hop / sr


def plot_overview(
    y: np.ndarray,
    sr: int,
    segments: list[dict],
    events: list[dict],
    show_words: bool = True,
    max_points: int = 20_000,
) -> plt.Figure:
    """Plot waveform with segment and event overlays."""
    y_dec, t_step = decimate_waveform(y, sr, max_points)
    times = np.arange(len(y_dec)) * t_step

    fig, ax = plt.subplots(figsize=(14, 4))
    ax.fill_between(times, -y_dec, y_dec, color="steelblue", alpha=0.5)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Amplitude")
    ax.set_xlim(0, len(y) / sr)
    ax.set_ylim(-1.05, 1.05)

    # Color palette for speakers and events
    speakers = sorted({s["speaker"] for s in segments})
    speaker_colors = plt.cm.tab10(np.linspace(0, 1, max(len(speakers), 1)))
    speaker_color = {sp: speaker_colors[i % 10] for i, sp in enumerate(speakers)}

    event_types = sorted({e["type"] for e in events})
    event_colors = plt.cm.Set2(np.linspace(0, 1, max(len(event_types), 1)))
    event_color = {et: event_colors[i % 8] for i, et in enumerate(event_types)}

    # Speaker segments as background spans
    for seg in segments:
        ax.axvspan(
            seg["start"],
            seg["end"],
            color=speaker_color[seg["speaker"]],
            alpha=0.15,
            label=seg["speaker"],
        )

    # Word boundaries
    if show_words:
        for seg in segments:
            for w in seg.get("words", []):
                ax.axvline(w["start"], color="gray", alpha=0.3, linewidth=0.5)
                ax.text(
                    (w["start"] + w["end"]) / 2,
                    0.92,
                    w["word"],
                    ha="center",
                    va="top",
                    fontsize=7,
                    rotation=30,
                )

    # Events as colored spans on the bottom
    for ev in events:
        ax.axvspan(
            ev["start"],
            ev["end"],
            color=event_color[ev["type"]],
            alpha=0.5,
            ymin=0.0,
            ymax=0.15,
        )

    # Deduplicate legend handles
    handles = [mpatches.Patch(color=speaker_color[sp], label=sp, alpha=0.4) for sp in speakers]
    handles += [mpatches.Patch(color=event_color[et], label=et, alpha=0.6) for et in event_types]
    if handles:
        ax.legend(handles=handles, loc="upper right", ncol=2, fontsize=8)

    fig.tight_layout()
    return fig


def segments_to_df(segments: list[dict]) -> pd.DataFrame:
    rows = []
    for seg in segments:
        rows.append(
            {
                "audio_id": seg.get("audio_id", ""),
                "speaker": seg.get("speaker", ""),
                "start": seg.get("start", 0.0),
                "end": seg.get("end", 0.0),
                "duration": round(seg.get("end", 0.0) - seg.get("start", 0.0), 3),
                "text": seg.get("text", ""),
                "n_words": len(seg.get("words", [])),
                "n_events": len(seg.get("events", [])),
            }
        )
    return pd.DataFrame(rows)


def words_to_df(segments: list[dict]) -> pd.DataFrame:
    rows = []
    for seg in segments:
        for w in seg.get("words", []):
            rows.append(
                {
                    "audio_id": seg.get("audio_id", ""),
                    "speaker": seg.get("speaker", ""),
                    "word": w["word"],
                    "start": w["start"],
                    "end": w["end"],
                    "duration": round(w["end"] - w["start"], 3),
                }
            )
    return pd.DataFrame(rows)


def events_to_df(events: list[dict]) -> pd.DataFrame:
    rows = []
    for ev in events:
        rows.append(
            {
                "audio_id": ev.get("audio_id", ""),
                "speaker": ev.get("speaker", ""),
                "event_id": ev.get("event_id", ""),
                "type": ev.get("type", ""),
                "start": ev.get("start", 0.0),
                "end": ev.get("end", 0.0),
                "duration": round(ev.get("end", 0.0) - ev.get("start", 0.0), 3),
                "confidence": ev.get("confidence"),
            }
        )
    return pd.DataFrame(rows)


def main():
    st.set_page_config(page_title="Paralinguistic Pipeline Dashboard", layout="wide")
    st.title("Paralinguistic Pipeline Dashboard")

    base_dir = Path(__file__).resolve().parent.parent

    with st.sidebar:
        st.header("Data source")
        custom_dir = st.text_input("Project root (optional)", str(base_dir))
        if custom_dir:
            base_dir = Path(custom_dir)

        aligned_path = discover_outputs(base_dir)["aligned_segments"]
        events_path = discover_outputs(base_dir)["events"]
        final_path = discover_outputs(base_dir)["final_annotations"]

        st.caption(
            f"Loading from:\n- `{final_path.name}`\n- `{aligned_path.name}`\n- `{events_path.name}`"
        )

    annotations = load_annotations(base_dir)
    events = load_events(base_dir)

    if not annotations:
        st.warning(
            "No annotations found. Run the pipeline first:\n\n"
            "python scripts/01_diarize_and_align.py --audio ...\n"
            "python scripts/02_extract_events.py\n"
            "python scripts/03_merge_annotations.py"
        )
        return

    # Index by audio path
    audio_paths = sorted({rec["audio_path"] for rec in annotations})
    selected_audio = st.sidebar.selectbox("Select audio", audio_paths)

    segments = [rec for rec in annotations if rec["audio_path"] == selected_audio]
    audio_events = [ev for ev in events if ev.get("audio_path") == selected_audio]

    # Load audio
    audio_path = Path(selected_audio)
    if not audio_path.exists():
        # Try relative to project root
        audio_path = base_dir / audio_path
    if not audio_path.exists():
        st.error(f"Audio file not found: {selected_audio}")
        return

    y, sr = librosa.load(str(audio_path), sr=16_000, mono=True)
    duration = len(y) / sr

    st.sidebar.metric("Duration", f"{duration:.2f}s")
    st.sidebar.metric("Segments", len(segments))
    st.sidebar.metric("Events", len(audio_events))

    tab_overview, tab_segments, tab_words, tab_events = st.tabs(
        ["Overview", "Segments", "Words", "Events"]
    )

    with tab_overview:
        st.subheader("Waveform + annotations")
        show_words = st.checkbox("Overlay word labels", value=True)
        fig = plot_overview(y, sr, segments, audio_events, show_words=show_words)
        st.pyplot(fig)

        st.audio(str(audio_path), format="audio/wav")

    with tab_segments:
        st.subheader("Segments")
        df = segments_to_df(segments)
        st.dataframe(df, width="stretch")

        st.subheader("Play segments")
        cols = st.columns(2)
        for i, seg in enumerate(segments):
            col = cols[i % 2]
            with col:
                st.caption(
                    f"{seg['speaker']} | {seg['start']:.2f}s - {seg['end']:.2f}s | "
                    f"{len(seg.get('words', []))} words"
                )
                st.text(seg.get("text", "")[:200])
                st.audio(
                    str(audio_path),
                    format="audio/wav",
                    start_time=int(seg["start"]),
                    end_time=int(seg["end"]),
                )

    with tab_words:
        st.subheader("Words")
        df = words_to_df(segments)
        st.dataframe(df, width="stretch")

    with tab_events:
        st.subheader("Events")
        event_types = sorted({e["type"] for e in audio_events})
        selected_types = st.multiselect("Filter by type", event_types, default=event_types)
        filtered_events = [e for e in audio_events if e["type"] in selected_types]
        df = events_to_df(filtered_events)
        st.dataframe(df, width="stretch")

        st.subheader("Play events")
        cols = st.columns(3)
        for i, ev in enumerate(filtered_events):
            with cols[i % 3]:
                st.caption(
                    f"{ev['type']} | {ev['start']:.2f}s - {ev['end']:.2f}s "
                    f"({ev['end'] - ev['start']:.2f}s)"
                )
                st.audio(
                    str(audio_path),
                    format="audio/wav",
                    start_time=int(ev["start"]),
                    end_time=int(ev["end"]),
                )


if __name__ == "__main__":
    main()
