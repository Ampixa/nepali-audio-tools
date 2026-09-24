from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SOURCES = ROOT / "sources"
REPOSITORY_SOURCE_PINS = (
    SOURCES / "queryable_listening_review_assembler_source_pins_v1.json"
)


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


assembler = load_script("assemble_queryable_listening_reviews")
builder = assembler.assignment_builder
packaging_runner = load_script("run_queryable_audio_packaging")
listening_auditor = load_script("audit_queryable_listening_reviews")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class QueryableListeningReviewAssemblerTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_source_pins(self, path: Path, module) -> Path:
        return self.write_json(
            path,
            {
                "version": module.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in module.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(self, root: Path) -> dict[str, Path]:
        root = root.resolve()
        segments = root / "segments.parquet"
        source_root = root / "source-audio"
        segment_rows = []
        quality_rows = []
        for index in (1, 2):
            segment_id = f"segment-{index}"
            audio_ref = f"accepted:{segment_id}"
            audio_path = source_root / "speaker" / f"{segment_id}.wav"
            audio_path.parent.mkdir(parents=True, exist_ok=True)
            audio_path.write_bytes(f"audio-{index}".encode())
            segment_rows.append(
                {
                    "id": segment_id,
                    "final_accepted": True,
                    "acceptance_status": "final_accepted",
                    "review_status": "human_pass",
                    "audio_resolved_ref": audio_ref,
                    "retrieval_id": f"retrieval:{segment_id}",
                    "audio_fingerprint": f"pcm-sha256:{segment_id}",
                    "sample_rate": 16000,
                    "channels": 1,
                    "quality_cleanliness": "clean",
                    "text": f"review text {index}",
                    "duration_sec": float(index),
                    "speaker_global_id": f"speaker-{index}",
                    "source": "test",
                }
            )
            quality_rows.append(
                {
                    "id": segment_id,
                    "resolved_audio_path": str(audio_path.resolve()),
                    "audio_sha256": sha256_file(audio_path),
                    "audio_bytes": audio_path.stat().st_size,
                    "quality_policy_version": "tts_final_quality_v1",
                    "quality_cleanliness": "clean",
                    "quality_pass": True,
                    "sample_rate": 16000,
                    "channels": 1,
                }
            )
        pq.write_table(pa.Table.from_pylist(segment_rows), segments)
        quality = root / "quality.jsonl"
        quality.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in quality_rows),
            encoding="utf-8",
        )

        packaging_pins = self.write_source_pins(
            root / "packaging-pins.json", packaging_runner
        )
        packaging_output = root / "packaging-output"
        with mock.patch.object(
            packaging_runner, "require_heavy_worker", return_value=64 * 1024**3
        ):
            packaging_runner.run(
                segments,
                sha256_file(segments),
                quality,
                sha256_file(quality),
                source_root,
                packaging_pins,
                sha256_file(packaging_pins),
                packaging_output,
                batch_size=1,
                commit_interval=1,
            )

        roster = self.write_json(
            root / "roster.json",
            {
                "version": builder.ROSTER_VERSION,
                "reviewers": [
                    {"reviewer_id": f"reviewer-{index}", "active": True}
                    for index in (1, 2, 3)
                ],
            },
        )
        builder_pins = self.write_source_pins(root / "builder-pins.json", builder)
        assignments_output = root / "assignments-output"
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ):
            assignment_summary = builder.build(
                packaging_output / "summary.json",
                sha256_file(packaging_output / "summary.json"),
                roster,
                sha256_file(roster),
                SOURCES / "queryable_listening_review_protocol_v1.json",
                sha256_file(
                    SOURCES / "queryable_listening_review_protocol_v1.json"
                ),
                builder_pins,
                sha256_file(builder_pins),
                assignments_output,
                minimum_passes=2,
                assignment_seed="test-seed",
                batch_size=1,
                commit_interval=1,
            )

        exports_root = root / "review-exports"
        exports_root.mkdir()
        registry_rows = []
        for reviewer_id, sheet_record in sorted(
            assignment_summary["reviewer_sheets"].items()
        ):
            with Path(sheet_record["path"]).open(
                encoding="utf-8", newline=""
            ) as handle:
                sheet_rows = list(csv.DictReader(handle, delimiter="\t"))
            if not sheet_rows:
                continue
            export_path = exports_root / f"{reviewer_id}.jsonl"
            export_rows = [
                {
                    "assignment_id": row["assignment_id"],
                    "id": row["id"],
                    "review_index": int(row["review_index"]),
                    "reviewer_id": reviewer_id,
                    "reviewed_at": "2026-07-22T08:00:00+05:45",
                    "full_playback_confirmed": True,
                    "label_audio_clean": "pass",
                    "label_text_match": "pass",
                    "label_single_speaker": "pass",
                }
                for row in sheet_rows
            ]
            export_path.write_text(
                "".join(
                    json.dumps(row, sort_keys=True) + "\n" for row in export_rows
                ),
                encoding="utf-8",
            )
            registry_rows.append(
                {
                    "reviewer_id": reviewer_id,
                    "review_export": str(export_path.resolve()),
                    "review_export_sha256": sha256_file(export_path),
                }
            )
        assignment_summary_path = assignments_output / "summary.json"
        registry = self.write_json(
            root / "export-registry.json",
            {
                "version": assembler.EXPORT_REGISTRY_VERSION,
                "assignment_summary_sha256": sha256_file(assignment_summary_path),
                "exports": registry_rows,
            },
        )
        assembler_pins = self.write_source_pins(root / "assembler-pins.json", assembler)
        return {
            "segments": segments,
            "assignment_summary": assignment_summary_path,
            "registry": registry,
            "source_pins": assembler_pins,
            "output_root": root / "assembled-output",
        }

    def call(self, case: dict[str, Path]):
        return assembler.assemble(
            case["assignment_summary"],
            sha256_file(case["assignment_summary"]),
            case["registry"],
            sha256_file(case["registry"]),
            case["source_pins"],
            sha256_file(case["source_pins"]),
            case["output_root"],
        )

    def run_case(self, case: dict[str, Path]):
        with mock.patch.object(
            assembler, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review assembly"
        )
        return result

    def rewrite_registry_export(self, case: dict[str, Path], mutate) -> None:
        registry = json.loads(case["registry"].read_text(encoding="utf-8"))
        record = max(
            registry["exports"],
            key=lambda item: len(
                Path(item["review_export"]).read_text(encoding="utf-8").splitlines()
            ),
        )
        export_path = Path(record["review_export"])
        rows = [json.loads(line) for line in export_path.read_text().splitlines()]
        mutate(rows)
        export_path.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )
        record["review_export_sha256"] = sha256_file(export_path)
        self.write_json(case["registry"], registry)

    def test_two_pass_exports_assemble_and_pass_independent_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            ledger = case["output_root"] / "listening_reviews.jsonl"
            audit = listening_auditor.audit(
                case["segments"],
                ledger,
                expected_segments_sha256=sha256_file(case["segments"]),
                expected_review_ledger_sha256=sha256_file(ledger),
                minimum_passes=2,
                batch_size=1,
                review_protocol_paths=[
                    SOURCES / "queryable_listening_review_protocol_v1.json"
                ],
            )

        self.assertEqual(result["assignment_rows"], 4)
        self.assertEqual(result["review_rows"], 4)
        self.assertEqual(result["status_counts"], {"human_pass": 4})
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertTrue(result["ready_for_listening_audit"])
        self.assertTrue(audit["ready_for_counting"])
        self.assertEqual(audit["final_rows_with_required_passes"], 2)

    def test_ledger_output_is_deterministic(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            self.run_case(case)
            first = (
                case["output_root"] / "listening_reviews.jsonl"
            ).read_bytes()
            case["output_root"] = Path(temp_dir) / "assembled-output-2"
            self.run_case(case)
            second = (
                case["output_root"] / "listening_reviews.jsonl"
            ).read_bytes()

        self.assertEqual(first, second)

    def test_reject_decision_is_preserved_and_blocks_independent_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            self.rewrite_registry_export(
                case,
                lambda rows: rows[0].__setitem__("label_text_match", "fail"),
            )
            result = self.run_case(case)
            ledger = case["output_root"] / "listening_reviews.jsonl"
            audit = listening_auditor.audit(
                case["segments"],
                ledger,
                minimum_passes=2,
                batch_size=1,
                review_protocol_paths=[
                    SOURCES / "queryable_listening_review_protocol_v1.json"
                ],
            )

        self.assertEqual(result["status_counts"], {"human_pass": 3, "human_reject": 1})
        self.assertFalse(audit["ready_for_counting"])
        self.assertIn("final_segment_has_reject", audit["issue_counts"])

    def test_assignment_and_export_coverage_mutations_fail_closed(self):
        mutations = {
            "missing": lambda rows: rows.pop(),
            "reordered": lambda rows: rows.reverse(),
            "playback": lambda rows: rows[0].__setitem__(
                "full_playback_confirmed", False
            ),
            "reviewer": lambda rows: rows[0].__setitem__(
                "reviewer_id", "substituted-reviewer"
            ),
            "timestamp": lambda rows: rows[0].__setitem__(
                "reviewed_at", "2026-07-22T08:00:00"
            ),
        }
        expected = {
            "missing": "review export is missing rows",
            "reordered": "review assignment/order mismatch",
            "playback": "full_playback_confirmed must be the JSON boolean true",
            "reviewer": "review assignment/order mismatch",
            "timestamp": "reviewed_at must include an explicit timezone",
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.rewrite_registry_export(case, mutate)
                    with mock.patch.object(
                        assembler,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected[name]):
                            self.call(case)
                    self.assertFalse(case["output_root"].exists())

        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            summary = json.loads(case["assignment_summary"].read_text())
            assignments_path = Path(summary["assignments"]["path"])
            rows = [
                json.loads(line) for line in assignments_path.read_text().splitlines()
            ]
            rows[0]["review_protocol_version"] = "substituted-protocol"
            assignments_path.write_text(
                "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
                encoding="utf-8",
            )
            summary["assignments"]["sha256"] = sha256_file(assignments_path)
            self.write_json(case["assignment_summary"], summary)
            registry = json.loads(case["registry"].read_text())
            registry["assignment_summary_sha256"] = sha256_file(
                case["assignment_summary"]
            )
            self.write_json(case["registry"], registry)
            with mock.patch.object(
                assembler,
                "require_heavy_worker",
                return_value=64 * 1024**3,
            ):
                with self.assertRaisesRegex(ValueError, "assignment protocol mismatch"):
                    self.call(case)
            self.assertFalse(case["output_root"].exists())

        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            summary = json.loads(case["assignment_summary"].read_text())
            reviewer_id, sheet_record = max(
                summary["reviewer_sheets"].items(),
                key=lambda item: len(Path(item[1]["path"]).read_text().splitlines()),
            )
            sheet_path = Path(sheet_record["path"])
            with sheet_path.open(encoding="utf-8", newline="") as handle:
                sheet_rows = list(csv.DictReader(handle, delimiter="\t"))
            sheet_rows[0]["audio_file"] = "/substituted/review-audio.wav"
            with sheet_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle, fieldnames=builder.SHEET_FIELDS, delimiter="\t"
                )
                writer.writeheader()
                writer.writerows(sheet_rows)
            summary["reviewer_sheets"][reviewer_id]["sha256"] = sha256_file(
                sheet_path
            )
            self.write_json(case["assignment_summary"], summary)
            registry = json.loads(case["registry"].read_text())
            registry["assignment_summary_sha256"] = sha256_file(
                case["assignment_summary"]
            )
            self.write_json(case["registry"], registry)
            with mock.patch.object(
                assembler,
                "require_heavy_worker",
                return_value=64 * 1024**3,
            ):
                with self.assertRaisesRegex(ValueError, "assignment evidence mismatch"):
                    self.call(case)
            self.assertFalse(case["output_root"].exists())

    def test_registry_rejects_duplicate_and_unknown_reviewers(self):
        for mutation, expected in (
            ("duplicate", "duplicate or empty export reviewer"),
            ("unknown", "exports contain unknown reviewers"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    registry = json.loads(case["registry"].read_text())
                    record = dict(registry["exports"][0])
                    if mutation == "unknown":
                        record["reviewer_id"] = "unknown-reviewer"
                    registry["exports"].append(record)
                    self.write_json(case["registry"], registry)
                    with mock.patch.object(
                        assembler,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["output_root"].exists())

    def test_changed_inputs_and_source_pin_fail_without_output(self):
        for mutation in ("assignment_summary", "registry", "source_pin"):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    assignment_hash = sha256_file(case["assignment_summary"])
                    registry_hash = sha256_file(case["registry"])
                    if mutation == "assignment_summary":
                        assignment_hash = "0" * 64
                    elif mutation == "registry":
                        registry_hash = "0" * 64
                    else:
                        pins = json.loads(case["source_pins"].read_text())
                        pins["sources"]["assignment_builder"]["sha256"] = "0" * 64
                        self.write_json(case["source_pins"], pins)
                    with mock.patch.object(
                        assembler,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                            assembler.assemble(
                                case["assignment_summary"],
                                assignment_hash,
                                case["registry"],
                                registry_hash,
                                case["source_pins"],
                                sha256_file(case["source_pins"]),
                                case["output_root"],
                            )
                    self.assertFalse(case["output_root"].exists())

    def test_host_guard_collisions_and_failure_cleanup(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with mock.patch.object(
                assembler,
                "require_heavy_worker",
                side_effect=RuntimeError("refusing local host"),
            ):
                with self.assertRaisesRegex(RuntimeError, "refusing local host"):
                    assembler.assemble(
                        root / "missing-summary",
                        "0" * 64,
                        root / "missing-registry",
                        "0" * 64,
                        root / "missing-pins",
                        "0" * 64,
                        root / "output",
                    )
            self.assertFalse((root / "output").exists())

        for collision in ("output", "lock"):
            with self.subTest(collision=collision):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if collision == "output":
                        case["output_root"].mkdir()
                        expected = "output root already exists"
                    else:
                        lock = case["output_root"].parent / (
                            f".{case['output_root'].name}.listening-review-assembler.lock"
                        )
                        lock.mkdir()
                        expected = "listening review assembler lock already exists"
                    with mock.patch.object(
                        assembler,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            lock = root / ".assembled-output.listening-review-assembler.lock"
            with (
                mock.patch.object(
                    assembler,
                    "require_heavy_worker",
                    return_value=64 * 1024**3,
                ),
                mock.patch.object(
                    assembler,
                    "assemble_reviewer",
                    side_effect=RuntimeError("assembly failed"),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "assembly failed"):
                    self.call(case)
            self.assertFalse(case["output_root"].exists())
            self.assertFalse(lock.exists())
            self.assertEqual(list(root.glob(".assembled-output.tmp-*")), [])

    def test_repository_source_pins_match_assembler_sources(self):
        pins = json.loads(REPOSITORY_SOURCE_PINS.read_text(encoding="utf-8"))

        self.assertEqual(pins["version"], assembler.SOURCE_PINS_VERSION)
        self.assertEqual(set(pins["sources"]), set(assembler.SOURCE_PATHS))
        for label, source_path in assembler.SOURCE_PATHS.items():
            self.assertEqual(
                pins["sources"][label],
                {"sha256": sha256_file(source_path)},
            )


if __name__ == "__main__":
    unittest.main()
