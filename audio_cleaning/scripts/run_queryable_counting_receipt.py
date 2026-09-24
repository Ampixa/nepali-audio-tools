#!/usr/bin/env python3
"""Run listening verification and assemble a strict queryable counting receipt."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent))

import audit_queryable_counting_receipt as receipt_auditor  # noqa: E402
import audit_queryable_listening_reviews as listening_auditor  # noqa: E402
from host_safety import require_heavy_worker  # noqa: E402


RUNNER_VERSION = "queryable_counting_receipt_runner_v2"
SOURCE_PINS_VERSION = "queryable_counting_receipt_runner_source_pins_v1"
PACKAGING_RUNNER_VERSION = "queryable_audio_packaging_runner_v1"
RUNNER_SOURCE_PATH = Path(__file__).resolve()
SOURCE_PATHS = {
    "runner": RUNNER_SOURCE_PATH,
    "publisher": SCRIPT_DIR / "publish_queryable_corpus.py",
    "contract_auditor": SCRIPT_DIR / "audit_queryable_corpus_contract.py",
    "object_auditor": SCRIPT_DIR / "audit_queryable_audio_objects.py",
    "listening_auditor": SCRIPT_DIR / "audit_queryable_listening_reviews.py",
    "packaging_auditor": SCRIPT_DIR
    / "audit_queryable_audio_packaging_chain.py",
    "receipt_auditor": SCRIPT_DIR / "audit_queryable_counting_receipt.py",
}
PACKAGING_ARTIFACT_KEYS = {
    "segments",
    "quality_ledger",
    "source_pins",
    "source_map_summary",
    "source_map",
    "stager_summary",
    "object_map",
    "object_ledger_summary",
    "object_ledger",
    "object_audit",
    "packaging_chain_audit",
}
PACKAGING_SOURCE_KEYS = {
    "runner",
    "source_map_builder",
    "stager",
    "object_ledger_builder",
    "object_auditor",
    "packaging_auditor",
}
PACKAGING_INTERNAL_ARTIFACT_KEYS = PACKAGING_ARTIFACT_KEYS - {
    "segments",
    "quality_ledger",
    "source_pins",
}
PACKAGING_SUMMARY_KEYS = {
    "generated_at",
    "status",
    "runner_version",
    "host",
    "worker_memory_bytes",
    "output_root",
    "final_rows",
    "unique_objects",
    "unique_object_bytes",
    "candidate_audio_hours",
    "counted_hours",
    "final_accepted_hours",
    "artifacts",
    "sources",
    "ready_for_listening_and_counting_receipt",
    "production_host_policy",
    "counting_rule",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_sha256(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError(f"{label} is not a lowercase SHA-256")
    return text


def verify_hash(path: Path, expected: str, label: str) -> str:
    expected = require_sha256(expected, f"expected {label} hash")
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{label} is not a regular non-symlink file: {path}")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"sha256 mismatch for {label} {path}: expected {expected}, got {actual}"
        )
    return actual


def read_json(path: Path, expected_sha256: str, label: str) -> tuple[dict[str, Any], str]:
    digest = verify_hash(path, expected_sha256, label)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value, digest


def read_source_pins(path: Path, expected_sha256: str) -> tuple[dict[str, str], str]:
    value, pins_hash = read_json(path, expected_sha256, "source pins")
    if value.get("version") != SOURCE_PINS_VERSION:
        raise ValueError("source pins version mismatch")
    sources = value.get("sources")
    if not isinstance(sources, dict) or set(sources) != set(SOURCE_PATHS):
        raise ValueError("source pins keys mismatch")
    pins = {}
    for label, record in sources.items():
        if not isinstance(record, dict) or set(record) != {"sha256"}:
            raise ValueError(f"source pin {label} must contain only sha256")
        pins[label] = require_sha256(record.get("sha256"), f"source pin {label}")
    return pins, pins_hash


def verify_sources(pins: dict[str, str]) -> dict[str, str]:
    return {
        label: verify_hash(path, pins[label], f"{label} source")
        for label, path in SOURCE_PATHS.items()
    }


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.rename(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def evidence(path: Path, digest: str | None = None) -> dict[str, str]:
    return {
        "path": str(path.resolve()),
        "sha256": digest if digest is not None else sha256_file(path),
    }


def require_nonnegative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a nonnegative JSON integer")
    return value


def require_zero_hours(value: Any, label: str) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or float(value) != 0.0
    ):
        raise ValueError(f"{label} must be exactly zero")


def read_evidence_records(
    value: Any, expected_keys: set[str], label: str
) -> dict[str, tuple[Path, str]]:
    if not isinstance(value, dict) or set(value) != expected_keys:
        raise ValueError(f"{label} evidence keys mismatch")
    records = {}
    for name, record in value.items():
        if not isinstance(record, dict) or set(record) != {"path", "sha256"}:
            raise ValueError(f"{label} evidence {name} must contain path and sha256")
        path = Path(str(record.get("path") or ""))
        if not path.is_absolute() or path.resolve() != path:
            raise ValueError(f"{label} evidence {name} path is not canonical absolute")
        digest = verify_hash(
            path,
            require_sha256(record.get("sha256"), f"{label} evidence {name}"),
            f"{label} evidence {name}",
        )
        records[name] = (path, digest)
    return records


def read_packaging_summary(
    path: Path, expected_sha256: str
) -> tuple[
    dict[str, Any],
    str,
    dict[str, tuple[Path, str]],
    dict[str, tuple[Path, str]],
]:
    summary, summary_hash = read_json(path, expected_sha256, "packaging summary")
    if set(summary) != PACKAGING_SUMMARY_KEYS:
        raise ValueError("packaging summary keys mismatch")
    if summary.get("status") != "complete":
        raise ValueError("packaging summary status mismatch")
    if summary.get("runner_version") != PACKAGING_RUNNER_VERSION:
        raise ValueError("packaging runner version mismatch")
    if summary.get("ready_for_listening_and_counting_receipt") is not True:
        raise ValueError("packaging summary is not ready for listening and receipt")
    for key in ("candidate_audio_hours", "counted_hours", "final_accepted_hours"):
        require_zero_hours(summary.get(key), f"packaging summary {key}")
    require_nonnegative_int(summary.get("final_rows"), "packaging final rows")
    require_nonnegative_int(summary.get("unique_objects"), "packaging unique objects")
    require_nonnegative_int(
        summary.get("unique_object_bytes"), "packaging unique object bytes"
    )

    declared_root = Path(str(summary.get("output_root") or ""))
    if not declared_root.is_absolute():
        raise ValueError("packaging output root is not absolute")
    package_root = declared_root.resolve()
    if path.resolve() != package_root / "summary.json":
        raise ValueError("packaging summary is not rooted at its declared output")

    artifacts = read_evidence_records(
        summary.get("artifacts"), PACKAGING_ARTIFACT_KEYS, "packaging artifact"
    )
    sources = read_evidence_records(
        summary.get("sources"), PACKAGING_SOURCE_KEYS, "packaging source"
    )
    for name in PACKAGING_INTERNAL_ARTIFACT_KEYS:
        try:
            artifacts[name][0].relative_to(package_root)
        except ValueError as exc:
            raise ValueError(
                f"packaging artifact {name} is outside the declared output root"
            ) from exc
    return summary, summary_hash, artifacts, sources


def run(
    publisher_summary_path: Path,
    publisher_summary_sha256: str,
    contract_audit_path: Path,
    contract_audit_sha256: str,
    speakers_path: Path,
    speakers_sha256: str,
    packaging_summary_path: Path,
    packaging_summary_sha256: str,
    review_ledger_path: Path,
    review_ledger_sha256: str,
    review_protocol_paths: list[Path],
    review_protocol_sha256s: list[str],
    source_pins_path: Path,
    source_pins_sha256: str,
    output_root_path: Path,
    minimum_passes: int = 1,
    batch_size: int = 65_536,
) -> dict[str, Any]:
    worker_memory_bytes = require_heavy_worker(
        "production queryable listening audit and counting receipt"
    )
    if minimum_passes <= 0 or batch_size <= 0:
        raise ValueError("minimum passes and batch size must be positive")
    if not review_protocol_paths or len(review_protocol_paths) != len(
        review_protocol_sha256s
    ):
        raise ValueError("review protocol paths and hashes must have equal nonzero length")

    source_pins, source_pins_hash = read_source_pins(
        source_pins_path, source_pins_sha256
    )
    source_hashes = verify_sources(source_pins)
    _, publisher_summary_hash = read_json(
        publisher_summary_path, publisher_summary_sha256, "publisher summary"
    )
    _, contract_audit_hash = read_json(
        contract_audit_path, contract_audit_sha256, "contract audit"
    )
    speakers_hash = verify_hash(speakers_path, speakers_sha256, "speakers")
    review_ledger_hash = verify_hash(
        review_ledger_path, review_ledger_sha256, "review ledger"
    )
    protocol_hashes = [
        verify_hash(path, digest, f"review protocol {index}")
        for index, (path, digest) in enumerate(
            zip(review_protocol_paths, review_protocol_sha256s, strict=True), 1
        )
    ]
    _, packaging_summary_hash, packaging_artifacts, _ = read_packaging_summary(
        packaging_summary_path, packaging_summary_sha256
    )

    output_root = output_root_path.absolute()
    output_parent = output_root.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    if output_root.exists() or output_root.is_symlink():
        raise ValueError(f"output root already exists: {output_root}")
    lock_path = output_parent / f".{output_root.name}.counting-receipt-runner.lock"
    try:
        lock_path.mkdir()
    except FileExistsError as exc:
        raise ValueError(f"counting receipt runner lock already exists: {lock_path}") from exc

    output_created = False
    try:
        output_root.mkdir()
        output_created = True
        segments_path, segments_hash = packaging_artifacts["segments"]
        object_audit_path, object_audit_hash = packaging_artifacts["object_audit"]
        object_ledger_path, object_ledger_hash = packaging_artifacts["object_ledger"]
        packaging_audit_path, packaging_audit_hash = packaging_artifacts[
            "packaging_chain_audit"
        ]

        listening_audit = listening_auditor.audit(
            segments_path,
            review_ledger_path,
            expected_segments_sha256=segments_hash,
            expected_review_ledger_sha256=review_ledger_hash,
            minimum_passes=minimum_passes,
            batch_size=batch_size,
            review_protocol_paths=review_protocol_paths,
        )
        if listening_audit.get("ready_for_counting") is not True:
            raise ValueError("listening audit did not pass")
        listening_audit_path = output_root / "listening_audit.json"
        write_json_atomic(listening_audit_path, listening_audit)
        listening_audit_hash = sha256_file(listening_audit_path)

        receipt = receipt_auditor.audit(
            publisher_summary_path,
            publisher_summary_hash,
            contract_audit_path,
            contract_audit_hash,
            object_audit_path,
            object_audit_hash,
            listening_audit_path,
            listening_audit_hash,
            segments_path,
            segments_hash,
            speakers_path,
            speakers_hash,
            SOURCE_PATHS["publisher"],
            source_hashes["publisher"],
            SOURCE_PATHS["contract_auditor"],
            source_hashes["contract_auditor"],
            SOURCE_PATHS["object_auditor"],
            source_hashes["object_auditor"],
            SOURCE_PATHS["listening_auditor"],
            source_hashes["listening_auditor"],
            object_ledger_path,
            object_ledger_hash,
            review_ledger_path,
            review_ledger_hash,
            review_protocol_paths,
            protocol_hashes,
            packaging_audit_path,
            packaging_audit_hash,
            SOURCE_PATHS["packaging_auditor"],
            source_hashes["packaging_auditor"],
        )
        receipt_path = output_root / "counting_receipt.json"
        write_json_atomic(receipt_path, receipt)

        artifacts = {
            "publisher_summary": evidence(
                publisher_summary_path, publisher_summary_hash
            ),
            "contract_audit": evidence(contract_audit_path, contract_audit_hash),
            "speakers": evidence(speakers_path, speakers_hash),
            "packaging_summary": evidence(
                packaging_summary_path, packaging_summary_hash
            ),
            "review_ledger": evidence(review_ledger_path, review_ledger_hash),
            "source_pins": evidence(source_pins_path, source_pins_hash),
            "listening_audit": evidence(listening_audit_path),
            "counting_receipt": evidence(receipt_path),
        }
        protocols = [
            evidence(path, digest)
            for path, digest in zip(
                review_protocol_paths, protocol_hashes, strict=True
            )
        ]
        sources = {
            label: evidence(SOURCE_PATHS[label], source_hashes[label])
            for label in sorted(SOURCE_PATHS)
        }
        for label, record in {**artifacts, **sources}.items():
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(f"{label} changed before runner completion")
        for index, record in enumerate(protocols, 1):
            if sha256_file(Path(record["path"])) != record["sha256"]:
                raise ValueError(
                    f"review protocol {index} changed before runner completion"
                )

        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "complete",
            "runner_version": RUNNER_VERSION,
            "host": socket.gethostname(),
            "worker_memory_bytes": worker_memory_bytes,
            "output_root": str(output_root),
            "final_accepted_rows": receipt["final_accepted_rows"],
            "final_accepted_hours": receipt["final_accepted_hours"],
            "counted_hours": receipt["counted_hours"],
            "artifacts": artifacts,
            "review_protocols": protocols,
            "sources": sources,
            "ready_for_checkpoint_validation": True,
            "authoritative_checkpoint_updated": False,
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": (
                "The v4 receipt is counting evidence. The authoritative program total "
                "changes only after independent checkpoint validation consumes it."
            ),
        }
        write_json_atomic(output_root / "summary.json", summary)
        return summary
    except BaseException:
        if output_created:
            shutil.rmtree(output_root, ignore_errors=True)
        raise
    finally:
        lock_path.rmdir()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--publisher-summary", type=Path, required=True)
    parser.add_argument("--publisher-summary-sha256", required=True)
    parser.add_argument("--contract-audit", type=Path, required=True)
    parser.add_argument("--contract-audit-sha256", required=True)
    parser.add_argument("--speakers", type=Path, required=True)
    parser.add_argument("--speakers-sha256", required=True)
    parser.add_argument("--packaging-summary", type=Path, required=True)
    parser.add_argument("--packaging-summary-sha256", required=True)
    parser.add_argument("--review-ledger", type=Path, required=True)
    parser.add_argument("--review-ledger-sha256", required=True)
    parser.add_argument("--review-protocol", type=Path, action="append", required=True)
    parser.add_argument("--review-protocol-sha256", action="append", required=True)
    parser.add_argument("--source-pins", type=Path, required=True)
    parser.add_argument("--source-pins-sha256", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--minimum-passes", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=65_536)
    args = parser.parse_args()
    summary = run(
        args.publisher_summary,
        args.publisher_summary_sha256,
        args.contract_audit,
        args.contract_audit_sha256,
        args.speakers,
        args.speakers_sha256,
        args.packaging_summary,
        args.packaging_summary_sha256,
        args.review_ledger,
        args.review_ledger_sha256,
        args.review_protocol,
        args.review_protocol_sha256,
        args.source_pins,
        args.source_pins_sha256,
        args.output_root,
        args.minimum_passes,
        args.batch_size,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
