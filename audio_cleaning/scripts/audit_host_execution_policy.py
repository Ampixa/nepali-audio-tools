#!/usr/bin/env python3
"""Audit the fail-closed host placement contract for heavy project entry points."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


AUDIT_VERSION = "host_execution_policy_audit_v1"
MIN_HEAVY_WORKER_MEMORY_BYTES = 32 * 1024**3


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def call_name(node: ast.Call) -> str:
    function = node.func
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return ""


def string_constant(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def integer_expression(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if not isinstance(node, ast.BinOp):
        return None
    left = integer_expression(node.left)
    right = integer_expression(node.right)
    if left is None or right is None:
        return None
    if isinstance(node.op, ast.Mult):
        return left * right
    if isinstance(node.op, ast.Pow):
        return left**right
    return None


def validate_heavy_entrypoint(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    device_calls = []
    guard_calls = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if call_name(node) == "require_heavy_worker":
            guard_calls += 1
        if call_name(node) != "add_argument" or not node.args:
            continue
        if any(string_constant(argument) == "--device" for argument in node.args):
            device_calls.append(node)

    issues = []
    if len(device_calls) != 1:
        issues.append("heavy_entrypoint_device_argument_count")
    else:
        keywords = {keyword.arg: keyword.value for keyword in device_calls[0].keywords if keyword.arg}
        required = keywords.get("required")
        if not isinstance(required, ast.Constant) or required.value is not True:
            issues.append("heavy_entrypoint_device_not_required")
        if "default" in keywords:
            issues.append("heavy_entrypoint_device_has_default")
    if guard_calls != 1:
        issues.append("heavy_entrypoint_memory_guard_count")
    return issues


def require_fragments(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    folded = text.casefold()
    return [f"{label}_missing_required_fragment" for fragment in fragments if fragment.casefold() not in folded]


def audit(
    policy_path: Path,
    agents_path: Path,
    goal_path: Path,
    pipeline_path: Path,
    program_plan_path: Path,
    host_safety_module_path: Path,
    heavy_entrypoint_paths: list[Path],
    mps_runner_path: Path,
    output: Path,
) -> dict[str, Any]:
    if not heavy_entrypoint_paths:
        raise ValueError("at least one heavy entry point is required")

    policy = load_json(policy_path)
    issues = []
    if policy.get("version") != "host_execution_policy_v1":
        issues.append("policy_version_mismatch")
    if policy.get("status") != "active_fail_closed":
        issues.append("policy_status_mismatch")
    local = policy.get("local_orchestration_host") or {}
    if local.get("role") != "orchestration_only" or int(local.get("observed_memory_gib") or 0) != 18:
        issues.append("local_host_role_or_memory_mismatch")
    if int(local.get("minimum_heavy_worker_memory_gib") or 0) != 32:
        issues.append("minimum_heavy_worker_memory_gib_mismatch")
    expected_forbidden = {
        "model_training",
        "bulk_inference",
        "bulk_alignment",
        "bulk_audio_decode_or_transform",
        "speaker_diarization",
        "embedding_or_clustering_at_scale",
        "mps_workload",
        "large_parquet_rewrite",
    }
    if set(local.get("forbidden_job_classes") or []) != expected_forbidden:
        issues.append("local_forbidden_job_classes_mismatch")
    contract = policy.get("entrypoint_contract") or {}
    if contract.get("heavy_device_argument_must_be_explicit") is not True:
        issues.append("explicit_device_contract_missing")
    if int(contract.get("minimum_heavy_worker_memory_bytes") or 0) != MIN_HEAVY_WORKER_MEMORY_BYTES:
        issues.append("memory_byte_contract_mismatch")
    if contract.get("memory_guard_has_no_local_override") is not True:
        issues.append("no_override_contract_missing")
    if float(policy.get("counted_hours") or 0.0) != 0.0 or float(
        policy.get("final_accepted_hours") or 0.0
    ) != 0.0:
        issues.append("policy_records_nonzero_hours")

    documents = {
        "agents": (
            agents_path,
            ("18 GB RAM", "orchestration and light checks only", "Do not run heavy compute"),
        ),
        "goal": (
            goal_path,
            ("this 18 GB Mac is orchestration-only", "Never run bulk audio work"),
        ),
        "pipeline": (
            pipeline_path,
            ("this 18 GB Mac is orchestration-only", "Device selection is mandatory"),
        ),
        "program_plan": (
            program_plan_path,
            ("The local 18 GiB Mac is orchestration-only", "Never run bulk audio work"),
        ),
    }
    document_evidence = []
    for label, (path, fragments) in documents.items():
        text = path.read_text(encoding="utf-8")
        issues.extend(require_fragments(text, fragments, label))
        document_evidence.append({"label": label, "path": str(path.resolve()), "sha256": sha256_file(path)})

    combined_primary_docs = "\n".join(
        path.read_text(encoding="utf-8").casefold()
        for path in (goal_path, pipeline_path)
    )
    for unsafe_fragment in (
        "both k2 and this mac are mps",
        "prefer **mps on this mac**",
        "--device mps",
    ):
        if unsafe_fragment in combined_primary_docs:
            issues.append("obsolete_local_mps_instruction_present")

    module_text = host_safety_module_path.read_text(encoding="utf-8")
    module_tree = ast.parse(module_text, filename=str(host_safety_module_path))
    constants = {
        node.targets[0].id: node.value
        for node in module_tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
    }
    memory_constant = constants.get("MIN_HEAVY_WORKER_MEMORY_BYTES")
    memory_value = integer_expression(memory_constant) if memory_constant is not None else None
    if memory_value != MIN_HEAVY_WORKER_MEMORY_BYTES:
        issues.append("host_safety_module_memory_floor_mismatch")
    if "def require_heavy_worker(" not in module_text:
        issues.append("host_safety_module_guard_missing")
    if "allow_heavy" in module_text.casefold() or "override" in module_text.casefold():
        issues.append("host_safety_module_override_present")

    entrypoint_evidence = []
    for path in heavy_entrypoint_paths:
        for issue in validate_heavy_entrypoint(path):
            issues.append(f"{issue}:{path.name}")
        entrypoint_evidence.append({"path": str(path.resolve()), "sha256": sha256_file(path)})

    runner_text = mps_runner_path.read_text(encoding="utf-8")
    required_runner_fragments = (
        "set -euo pipefail",
        "MIN_MEMORY_BYTES=${MIN_HEAVY_WORKER_MEMORY_BYTES:-34359738368}",
        "sysctl -n hw.memsize",
        '"$MEMORY_BYTES" -lt "$MIN_MEMORY_BYTES"',
        "refusing heavy MPS work on a host below 32 GiB RAM",
        "--device mps",
    )
    issues.extend(require_fragments(runner_text, required_runner_fragments, "mps_runner"))

    if issues:
        raise ValueError("host execution policy audit failed: " + ", ".join(sorted(issues)))

    result = {
        "audit_version": AUDIT_VERSION,
        "status": "verified_fail_closed_host_execution_contract",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "policy": str(policy_path.resolve()),
        "policy_sha256": sha256_file(policy_path),
        "local_host_role": "orchestration_only",
        "local_host_observed_memory_gib": 18,
        "minimum_heavy_worker_memory_bytes": MIN_HEAVY_WORKER_MEMORY_BYTES,
        "heavy_device_argument_status": "required_without_default",
        "memory_guard_status": "fail_closed_without_local_override",
        "document_count": len(document_evidence),
        "documents": document_evidence,
        "host_safety_module": str(host_safety_module_path.resolve()),
        "host_safety_module_sha256": sha256_file(host_safety_module_path),
        "heavy_entrypoint_count": len(entrypoint_evidence),
        "heavy_entrypoints": entrypoint_evidence,
        "mps_runner": str(mps_runner_path.resolve()),
        "mps_runner_sha256": sha256_file(mps_runner_path),
        "candidate_audio_hours": 0.0,
        "counted_hours": 0.0,
        "final_accepted_hours": 0.0,
        "counting_rule": (
            "This audit verifies only fail-closed host placement and entry-point guards. "
            "It does not establish source rights, audio quality, overlap closure, human "
            "review, queryability, or accepted corpus hours."
        ),
    }
    write_json_atomic(output, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--agents", type=Path, required=True)
    parser.add_argument("--goal", type=Path, required=True)
    parser.add_argument("--pipeline", type=Path, required=True)
    parser.add_argument("--program-plan", type=Path, required=True)
    parser.add_argument("--host-safety-module", type=Path, required=True)
    parser.add_argument("--heavy-entrypoint", type=Path, action="append", required=True)
    parser.add_argument("--mps-runner", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(
        args.policy,
        args.agents,
        args.goal,
        args.pipeline,
        args.program_plan,
        args.host_safety_module,
        args.heavy_entrypoint,
        args.mps_runner,
        args.output,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
