#!/usr/bin/env python3
"""Write the next stronger automated noise-tool decision packet."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
LLM_ROOT = ROOT.parents[1]
DEFAULT_BACKGROUND_NOISE = CATALOG / "background_noise_automation_coverage_20260614.json"
DEFAULT_SECONDARY_NOISE = CATALOG / "secondary_noise_proxy_audit_20260614.json"
DEFAULT_STOP_GO_QUEUE = CATALOG / "single_human_stop_go_queue_20260614.json"
DEFAULT_SPEAKER_SEPARATION = CATALOG / "risk_excluded_low_risk_package_speaker_separation_audit_20260614.json"
DEFAULT_RUNTIME_AUDIT = CATALOG / "audio_tool_runtime_audit_20260615.json"
DEFAULT_OUT_JSON = CATALOG / "stronger_noise_automation_decision_20260614.json"
DEFAULT_OUT_MD = CATALOG / "stronger_noise_automation_decision_20260614.md"


LOCAL_TOOL_PATHS = {
    "noisereduce_spectral_gate": LLM_ROOT / "nepal-audio-cleaning" / "scripts" / "apply_noisereduce.py",
    "deepfilternet3_batch_worker": LLM_ROOT / "g2p" / "scripts" / "dfn3_denoise_batch.py",
    "demucs_plan": LLM_ROOT / "g2p" / "docs" / "demucs-tts-corpus-expansion-plan.md",
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def recommendation(runtime: dict[str, Any], task: str) -> dict[str, Any]:
    for row in runtime.get("recommendations", []):
        if row.get("task") == task:
            return row
    return {"status": "unknown", "host": "", "executor": ""}


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(str(item) for item in row) + " |")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--background-noise", type=Path, default=DEFAULT_BACKGROUND_NOISE)
    parser.add_argument("--secondary-noise", type=Path, default=DEFAULT_SECONDARY_NOISE)
    parser.add_argument("--stop-go-queue", type=Path, default=DEFAULT_STOP_GO_QUEUE)
    parser.add_argument("--speaker-separation", type=Path, default=DEFAULT_SPEAKER_SEPARATION)
    parser.add_argument("--runtime-audit", type=Path, default=DEFAULT_RUNTIME_AUDIT)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    background = read_json(args.background_noise)
    secondary = read_json(args.secondary_noise)
    stop_go = read_json(args.stop_go_queue)
    speaker = read_json(args.speaker_separation)
    runtime = read_json(args.runtime_audit) if args.runtime_audit.exists() else {}
    deepfilter = recommendation(runtime, "DeepFilterNet denoise/residual probe")
    noisereduce = recommendation(runtime, "noisereduce spectral-gate probe")
    speaker_probe = recommendation(runtime, "pyannote/speechbrain speaker-overlap probe")
    local_tool_status = {
        name: {
            "path": str(path),
            "present": path.exists(),
        }
        for name, path in LOCAL_TOOL_PATHS.items()
    }

    module_availability = {
        "local_default_python_checked": {
            "torch": "present",
            "soundfile": "present",
            "numpy": "present",
            "librosa": "present",
            "noisereduce": "missing",
            "deepfilternet_df": "missing_import_failed_torchaudio_backend",
            "demucs": "missing",
        },
        "k2_default_python_checked": {
            "torch": "present",
            "soundfile": "present",
            "numpy": "present",
            "librosa": "missing",
            "noisereduce": "missing",
            "deepfilternet_df": "missing",
            "demucs": "missing",
        },
        "checked_command_policy": (
            "Availability was checked in the default local Python and k2 default python on 2026-06-14. "
            "It does not rule out separate conda/venv installs; it only says these tools are not runnable "
            "from the default interpreter without setup."
        ),
        "usable_env_audit": {
            "artifact": str(args.runtime_audit),
            "status": runtime.get("status", ""),
            "local_deepfilter_ready": runtime.get("local_deepfilter_ready", False),
            "k2_noisereduce_ready": runtime.get("k2_noisereduce_ready", False),
            "k2_pyannote_ready": runtime.get("k2_pyannote_ready", False),
            "local_silero_onnx_ready": runtime.get("local_silero_onnx_ready", False),
        },
    }

    stronger_queue = {
        "target_scope": "secondary_proxy_flagged_and_audio_exception_rows",
        "secondary_proxy_flagged_rows": secondary["secondary_proxy_flagged_rows"],
        "secondary_proxy_flagged_represented_hours": secondary["secondary_proxy_flagged_represented_hours"],
        "secondary_proxy_machine_pass_flagged_hours": secondary["machine_audio_clean_pass_flagged_represented_hours"],
        "secondary_proxy_exception_flagged_hours": secondary["human_audio_exception_flagged_represented_hours"],
        "audio_clean_exception_rows": background["human_audio_clean_exception_rows"],
        "audio_clean_exception_represented_hours": background["human_audio_clean_exception_represented_hours"],
        "stop_go_secondary_flagged_queue_rows": stop_go["secondary_noise_proxy_counts"].get("secondary_proxy_flagged", 0),
        "stop_go_secondary_flagged_represented_hours": stop_go["secondary_noise_flagged_represented_hours"],
        "stop_go_secondary_exception_flagged_hours": stop_go["secondary_noise_exception_flagged_represented_hours"],
        "stop_go_secondary_machine_pass_flagged_hours": stop_go["secondary_noise_machine_pass_flagged_represented_hours"],
    }

    tool_plan = [
        {
            "tool": "DeepFilterNet3 residual/noise probe",
            "status": f"{deepfilter.get('status', 'unknown')}_via_{deepfilter.get('host', '') or 'unknown'}",
            "executor": deepfilter.get("executor", ""),
            "local_artifact": local_tool_status["deepfilternet3_batch_worker"]["path"],
            "purpose": "Generate enhanced audio for flagged rows and compare raw-vs-enhanced metrics; do not blanket-promote enhanced audio.",
            "automation_effect": "Can identify rows where noise is likely removable and rows where denoising creates artifacts.",
            "acceptance_rule": "Enhanced audio can only beat raw if transcript agreement is not worse, speech energy is preserved, and artifact flags stay clear.",
        },
        {
            "tool": "noisereduce spectral-gate probe",
            "status": f"{noisereduce.get('status', 'unknown')}_via_{noisereduce.get('host', '') or 'unknown'}",
            "executor": noisereduce.get("executor", ""),
            "local_artifact": local_tool_status["noisereduce_spectral_gate"]["path"],
            "purpose": "Cheap non-neural before/after noise-floor sanity pass for steady background noise.",
            "automation_effect": "Useful for routing steady-noise rows; not enough for music beds or overlap.",
            "acceptance_rule": "Use only as a diagnostic feature unless calibrated against human listening labels.",
        },
        {
            "tool": "Demucs-style source separation",
            "status": "plan_present_default_env_missing_runtime",
            "local_artifact": local_tool_status["demucs_plan"]["path"],
            "purpose": "Separate vocal stem for music-bed sources and compare raw-vs-vocal artifacts.",
            "automation_effect": "Targets music-under-speech rows; high artifact risk for TTS if used blindly.",
            "acceptance_rule": "Never overwrite raw audio; promote separated candidate only when ASR, audio metrics, and artifact checks beat raw.",
        },
        {
            "tool": "speaker metadata / diarized segment evidence",
            "status": f"metadata_present_{speaker_probe.get('status', 'unknown')}_overlap_probe_via_{speaker_probe.get('host', '') or 'unknown'}",
            "executor": speaker_probe.get("executor", ""),
            "local_artifact": str(args.speaker_separation),
            "purpose": "Verify that rows have speaker IDs or diarized spans before TTS speaker suitability review.",
            "automation_effect": "Speaker IDs cover the package; diarized spans cover YouTube lanes, but human single-speaker/TTS-suitability labels remain open.",
            "acceptance_rule": "Metadata can pre-route rows but cannot alone prove no overlap or stable speaker timbre.",
        },
        {
            "tool": "perceptual MOS/noise model",
            "status": "not_found_in_local_default_paths",
            "local_artifact": "",
            "purpose": "Add independent perceptual quality/noise score such as MOS/background-noise estimate.",
            "automation_effect": "Would rank rows for review and calibrate thresholds after a labeled sample exists.",
            "acceptance_rule": "Use as a ranking and calibration feature, not as sole final acceptance.",
        },
    ]

    summary = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "ready_stronger_noise_automation_plan_not_scored",
        "represented_candidate_hours": background["represented_candidate_hours"],
        "current_machine_audio_clean_pass_hours": background["machine_audio_clean_pass_represented_hours"],
        "current_human_audio_clean_exception_hours": background["human_audio_clean_exception_represented_hours"],
        "current_secondary_proxy_flagged_hours": secondary["secondary_proxy_flagged_represented_hours"],
        "stronger_queue": stronger_queue,
        "speaker_metadata": {
            "rows": speaker["rows"],
            "duration_hours": speaker["duration_hours"],
            "speaker_id_coverage_pct": speaker["speaker_id_coverage_pct"],
            "diarized_span_coverage_pct": speaker["diarized_span_coverage_pct"],
            "status": speaker["status"],
        },
        "local_tool_status": local_tool_status,
        "module_availability": module_availability,
        "tool_plan": tool_plan,
        "recommended_next_run": {
            "scope": "Start with stop-go queue rows where secondary_noise_bucket=secondary_proxy_flagged, especially audio-clean exceptions.",
            "rows": stop_go["secondary_noise_proxy_counts"].get("secondary_proxy_flagged", 0),
            "represented_hours": stop_go["secondary_noise_flagged_represented_hours"],
            "why": "This is the highest-risk acoustic subset in the single-human path and the one most likely to benefit from a stronger automated noise/enhancement comparison.",
        },
        "counted_clean_hours": 0.0,
        "holes": [
            "The stronger tools are runtime-ready but not scored over the full stop/go flagged queue yet.",
            "Denoising or source separation can make TTS worse even when background noise is lower; raw and enhanced candidates must be compared.",
            "A generated caption or ASR match can stabilize text, but it does not prove acoustic cleanliness or speaker suitability.",
            "Perceptual MOS/noise models need calibration against a small labeled sample before thresholds can be trusted.",
        ],
        "source_artifacts": {
            "background_noise": str(args.background_noise),
            "secondary_noise": str(args.secondary_noise),
            "stop_go_queue": str(args.stop_go_queue),
            "speaker_separation": str(args.speaker_separation),
            "runtime_audit": str(args.runtime_audit),
        },
    }
    args.out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Stronger noise automation decision",
        "",
        f"Generated: `{summary['generated_at']}`",
        "",
        f"Status: **{summary['status']}**. Current represented route: **{summary['represented_candidate_hours']}h**. Current machine audio-clean pass: **{summary['current_machine_audio_clean_pass_hours']}h**. Current human audio-clean exception exposure: **{summary['current_human_audio_clean_exception_hours']}h**.",
        f"Secondary proxy flagged exposure is **{summary['current_secondary_proxy_flagged_hours']}h**; the stop/go queue has **{summary['stronger_queue']['stop_go_secondary_flagged_queue_rows']}** flagged rows / **{summary['stronger_queue']['stop_go_secondary_flagged_represented_hours']}h**.",
        "",
        "## Tool Plan",
        "",
        *table(
            ["Tool", "Status", "Purpose", "Acceptance rule"],
            [
                [row["tool"], row["status"], row["purpose"], row["acceptance_rule"]]
                for row in tool_plan
            ],
        ),
        "",
        "## Runtime Availability",
        "",
        *table(
            ["Runtime", "noisereduce", "DeepFilterNet df", "demucs", "torch", "soundfile", "numpy"],
            [
                [
                    "local default Python",
                    module_availability["local_default_python_checked"]["noisereduce"],
                    module_availability["local_default_python_checked"]["deepfilternet_df"],
                    module_availability["local_default_python_checked"]["demucs"],
                    module_availability["local_default_python_checked"]["torch"],
                    module_availability["local_default_python_checked"]["soundfile"],
                    module_availability["local_default_python_checked"]["numpy"],
                ],
                [
                    "k2 default Python",
                    module_availability["k2_default_python_checked"]["noisereduce"],
                    module_availability["k2_default_python_checked"]["deepfilternet_df"],
                    module_availability["k2_default_python_checked"]["demucs"],
                    module_availability["k2_default_python_checked"]["torch"],
                    module_availability["k2_default_python_checked"]["soundfile"],
                    module_availability["k2_default_python_checked"]["numpy"],
                ],
            ],
        ),
        "",
        "## Next Run",
        "",
        f"Run scope: {summary['recommended_next_run']['scope']}",
        f"Rows/hours: **{summary['recommended_next_run']['rows']}** / **{summary['recommended_next_run']['represented_hours']}h**.",
        f"Runtime audit: **{module_availability['usable_env_audit']['status']}**; local DeepFilter ready **{module_availability['usable_env_audit']['local_deepfilter_ready']}**, k2 noisereduce ready **{module_availability['usable_env_audit']['k2_noisereduce_ready']}**, k2 pyannote ready **{module_availability['usable_env_audit']['k2_pyannote_ready']}**.",
        "",
        "## Holes",
        "",
        *[f"- {hole}" for hole in summary["holes"]],
        "",
        f"Policy: counted clean hours remain **{summary['counted_clean_hours']}h** until labels/policy/package acceptance close.",
        "",
    ]
    args.out_md.write_text("\n".join(md), encoding="utf-8")
    print(args.out_json)
    print(args.out_md)


if __name__ == "__main__":
    main()
