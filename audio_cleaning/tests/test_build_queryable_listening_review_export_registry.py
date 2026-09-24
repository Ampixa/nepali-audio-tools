from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


registry_builder = load_script("build_queryable_listening_review_export_registry")
assembler = registry_builder.review_assembler
assignment_builder = registry_builder.assignment_builder


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence(path: Path) -> dict[str, str]:
    return {"path": str(path.resolve()), "sha256": sha256_file(path)}


class QueryableListeningReviewExportRegistryBuilderTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
        return path

    def write_jsonl(self, path: Path, rows: list[dict]) -> Path:
        path.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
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

    def write_sheet(self, path: Path, rows: list[dict[str, object]]) -> Path:
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=assignment_builder.SHEET_FIELDS,
                delimiter="\t",
            )
            writer.writeheader()
            writer.writerows(rows)
        return path

    def write_case(self, root: Path) -> dict[str, Path]:
        protocol = SOURCES / "queryable_listening_review_protocol_v1.json"
        protocol_hash = sha256_file(protocol)
        audio = root / "audio.wav"
        audio.write_bytes(b"synthetic-audio")
        sheet_rows = [{
            "review_index": 1,
            "assignment_id": "assignment-1",
            "pass_index": 1,
            "id": "segment-1",
            "audio_file": str(audio.resolve()),
            "text": "synthetic transcript",
            "duration_sec": 1.5,
            "speaker_global_id": "speaker-1",
            "source": "synthetic",
            "review_protocol_version": "nepali_clean_tts_listening_v1",
            "review_protocol_sha256": protocol_hash,
            "label_audio_clean": "",
            "label_text_match": "",
            "label_single_speaker": "",
            "notes": "",
        }]
        sheet_rows.append(
            {
                **sheet_rows[0],
                "review_index": 2,
                "assignment_id": "assignment-2",
                "id": "segment-2",
                "text": "second synthetic transcript",
                "duration_sec": 2.5,
            }
        )
        sheet = self.write_sheet(root / "reviewer-01.tsv", sheet_rows)
        empty_sheet = self.write_sheet(root / "reviewer-02.tsv", [])
        assignment_rows = [{
            "assignment_id": "assignment-1",
            "pass_index": 1,
            "segment_id": "segment-1",
            "reviewer_id": "reviewer-01",
            "audio_resolved_ref": "synthetic-ref",
            "audio_file": str(audio.resolve()),
            "object_sha256": "a" * 64,
            "size_bytes": audio.stat().st_size,
            "text": "synthetic transcript",
            "duration_sec": 1.5,
            "speaker_global_id": "speaker-1",
            "source": "synthetic",
            "review_protocol_version": "nepali_clean_tts_listening_v1",
            "review_protocol_sha256": protocol_hash,
        }]
        assignment_rows.append(
            {
                **assignment_rows[0],
                "assignment_id": "assignment-2",
                "segment_id": "segment-2",
                "text": "second synthetic transcript",
                "duration_sec": 2.5,
            }
        )
        assignments = self.write_jsonl(root / "assignments.jsonl", assignment_rows)
        packaging_summary = self.write_json(root / "packaging.json", {})
        roster = self.write_json(root / "roster.json", {})
        assignment_pins = self.write_json(root / "assignment-pins.json", {})
        summary = self.write_json(
            root / "assignment-summary.json",
            {
                "generated_at": "2026-07-22T00:00:00+00:00",
                "status": "complete",
                "builder_version": assignment_builder.BUILDER_VERSION,
                "host": "test-worker",
                "worker_memory_bytes": 64 * 1024**3,
                "output_root": str((root / "assignment-output").resolve()),
                "assignment_seed": "test-seed",
                "minimum_passes": 1,
                "active_reviewers": ["reviewer-01", "reviewer-02"],
                "active_reviewer_count": 2,
                "final_segments": 2,
                "assignment_rows": 2,
                "minimum_assignments_per_reviewer": 0,
                "maximum_assignments_per_reviewer": 2,
                "assignments": evidence(assignments),
                "reviewer_sheets": {
                    "reviewer-01": evidence(sheet),
                    "reviewer-02": evidence(empty_sheet),
                },
                "inputs": {
                    "packaging_summary": evidence(packaging_summary),
                    "reviewer_roster": evidence(roster),
                    "review_protocol": evidence(protocol),
                    "source_pins": evidence(assignment_pins),
                },
                "sources": {
                    label: evidence(path)
                    for label, path in assignment_builder.SOURCE_PATHS.items()
                },
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "ready_for_human_review": True,
                "production_host_policy": (
                    "remote_worker_only_not_orchestration_mac"
                ),
                "counting_rule": "test zero-hour assignment evidence",
            },
        )
        export_root = root / "exports"
        export_root.mkdir()
        export_1 = self.write_jsonl(
            export_root / "reviewer-01.part-00001.jsonl",
            [
                {
                    "assignment_id": "assignment-1",
                    "id": "segment-1",
                    "review_index": 1,
                    "reviewer_id": "reviewer-01",
                    "reviewed_at": "2026-07-22T08:01:02.123Z",
                    "full_playback_confirmed": True,
                    "label_audio_clean": "pass",
                    "label_text_match": "pass",
                    "label_single_speaker": "pass",
                }
            ],
        )
        export_2 = self.write_jsonl(
            export_root / "reviewer-01.part-00002.jsonl",
            [
                {
                    "assignment_id": "assignment-2",
                    "id": "segment-2",
                    "review_index": 2,
                    "reviewer_id": "reviewer-01",
                    "reviewed_at": "2026-07-22T08:02:03.456Z",
                    "full_playback_confirmed": True,
                    "label_audio_clean": "pass",
                    "label_text_match": "pass",
                    "label_single_speaker": "pass",
                }
            ],
        )
        registry_pins = self.write_source_pins(
            root / "registry-pins.json", registry_builder
        )
        assembler_pins = self.write_source_pins(
            root / "assembler-pins.json", assembler
        )
        review_html_1 = root / "review-00001.html"
        review_html_1.write_text("review shard 1", encoding="utf-8")
        review_html_2 = root / "review-00002.html"
        review_html_2.write_text("review shard 2", encoding="utf-8")
        review_ui_summary = self.write_json(root / "review-ui-summary.json", {})
        assigned_audio_hours = round(4 / 3600, 9)
        review_ui_registry = self.write_json(
            root / "review-ui-registry.json",
            {
                "version": registry_builder.handoff_auditor.REGISTRY_VERSION,
                "assignment_summary_sha256": sha256_file(summary),
                "maximum_assigned_audio_hours": 20.0,
                "assigned_audio_hours": assigned_audio_hours,
                "reviewers": [
                    {
                        "reviewer_id": "reviewer-01",
                        "review_rows": 2,
                        "assigned_audio_hours": assigned_audio_hours,
                        "review_ui_summary": str(review_ui_summary.resolve()),
                        "review_ui_summary_sha256": sha256_file(review_ui_summary),
                        "shards": [
                            {
                                "shard_index": index,
                                "start_review_index": index,
                                "end_review_index": index,
                                "review_rows": 1,
                                "assigned_audio_hours": round(duration / 3600, 9),
                                "review_html": str(html.resolve()),
                                "review_html_sha256": sha256_file(html),
                                "expected_export_filename": (
                                    f"reviewer-01.part-{index:05d}.jsonl"
                                ),
                            }
                            for index, (duration, html) in enumerate(
                                ((1.5, review_html_1), (2.5, review_html_2)),
                                1,
                            )
                        ],
                    }
                ],
            },
        )
        review_ui_registry_summary = self.write_json(
            root / "review-ui-registry-summary.json",
            {"synthetic_fixture": True},
        )
        handoff_pins = (
            SOURCES
            / "queryable_listening_review_handoff_auditor_source_pins_v1.json"
        )
        handoff_audit = self.write_json(
            root / "review-handoff-audit.json",
            {
                "generated_at": "2026-07-22T00:00:00+00:00",
                "status": "passed",
                "auditor_version": registry_builder.handoff_auditor.AUDITOR_VERSION,
                "host": "test-worker",
                "worker_memory_bytes": 64 * 1024**3,
                "expected_maximum_assigned_audio_hours": 20.0,
                "assigned_audio_hours": assigned_audio_hours,
                "reviewer_count": 1,
                "review_rows": 2,
                "shard_count": 2,
                "inputs": {
                    "assignment_summary": evidence(summary),
                    "review_ui_registry_summary": evidence(
                        review_ui_registry_summary
                    ),
                    "review_ui_registry": evidence(review_ui_registry),
                    "source_pins": evidence(handoff_pins),
                },
                "sources": {
                    "auditor": evidence(
                        registry_builder.SOURCE_PATHS["handoff_auditor"]
                    ),
                    "registry_builder": evidence(
                        registry_builder.SOURCE_PATHS[
                            "review_ui_registry_builder"
                        ]
                    ),
                },
                "evidence_file_count": 1,
                "audio_copied_or_decoded": False,
                "remote_action_taken": False,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "ready_for_authorized_review_release": True,
                "production_host_policy": (
                    "remote_worker_only_not_orchestration_mac"
                ),
                "counting_rule": "synthetic zero-hour handoff evidence",
            },
        )
        return {
            "summary": summary,
            "sheet": sheet,
            "handoff_audit": handoff_audit,
            "review_ui_registry": review_ui_registry,
            "export_root": export_root,
            "exports": [export_1, export_2],
            "source_pins": registry_pins,
            "assembler_pins": assembler_pins,
            "output_root": root / "registry-output",
            "assembly_output": root / "assembly-output",
        }

    def call(self, case: dict[str, Path]):
        return registry_builder.build(
            case["summary"],
            sha256_file(case["summary"]),
            case["handoff_audit"],
            sha256_file(case["handoff_audit"]),
            case["export_root"],
            case["source_pins"],
            sha256_file(case["source_pins"]),
            case["output_root"],
        )

    def run_case(self, case: dict[str, Path]):
        with mock.patch.object(
            registry_builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review export registry construction"
        )
        return result

    def rewrite_export(self, case: dict[str, Path], mutate) -> None:
        export = case["exports"][0]
        rows = [json.loads(line) for line in export.read_text().splitlines()]
        mutate(rows)
        self.write_jsonl(export, rows)

    def test_sealed_registry_feeds_assembler_with_per_row_timestamp(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            registry_path = case["output_root"] / registry_builder.REGISTRY_FILENAME
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            with mock.patch.object(
                assembler, "require_heavy_worker", return_value=64 * 1024**3
            ):
                assembled = assembler.assemble(
                    case["summary"],
                    sha256_file(case["summary"]),
                    registry_path,
                    sha256_file(registry_path),
                    case["assembler_pins"],
                    sha256_file(case["assembler_pins"]),
                    case["assembly_output"],
                )
            ledger = [
                json.loads(line)
                for line in (
                    case["assembly_output"] / "listening_reviews.jsonl"
                ).read_text().splitlines()
            ]
            merged_path = Path(registry["exports"][0]["review_export"])
            merged_lines = merged_path.read_text().splitlines()

        self.assertEqual(result["review_rows"], 2)
        self.assertEqual(result["reviewer_count"], 1)
        self.assertEqual(result["source_export_part_count"], 2)
        self.assertTrue(result["ready_for_review_assembly"])
        self.assertEqual(registry["version"], assembler.EXPORT_REGISTRY_VERSION)
        self.assertNotIn("reviewed_at", registry["exports"][0])
        self.assertEqual(assembled["review_rows"], 2)
        self.assertEqual([row["reviewer_id"] for row in ledger], ["reviewer-01"] * 2)
        self.assertEqual(
            [row["reviewed_at"] for row in ledger],
            ["2026-07-22T08:01:02.123Z", "2026-07-22T08:02:03.456Z"],
        )
        self.assertEqual(merged_path.parent.name, registry_builder.MERGED_EXPORT_DIRECTORY)
        self.assertEqual(len(merged_lines), 2)
        self.assertEqual(
            [record["rows"] for record in result["review_exports"]["reviewer-01"]["source_chunks"]],
            [1, 1],
        )

    def test_registry_output_is_deterministic(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            self.run_case(case)
            first = (
                case["output_root"]
                / registry_builder.MERGED_EXPORT_DIRECTORY
                / "reviewer-01.jsonl"
            ).read_bytes()
            case["output_root"] = Path(temp_dir) / "registry-output-2"
            self.run_case(case)
            second = (
                case["output_root"]
                / registry_builder.MERGED_EXPORT_DIRECTORY
                / "reviewer-01.jsonl"
            ).read_bytes()
        self.assertEqual(first, second)

    def test_export_directory_coverage_is_exact(self):
        for mutation, expected in (
            ("missing", "export root coverage mismatch"),
            ("gap", "missing=\\['reviewer-01.part-00002.jsonl'\\]"),
            ("recombined", "missing=\\['reviewer-01.part-00002.jsonl'\\]"),
            ("empty", "review export part is empty: reviewer-01.part-00002.jsonl"),
            ("unexpected", "unexpected=\\['extra.jsonl'\\]"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "missing":
                        for export in case["exports"]:
                            export.unlink()
                    elif mutation == "gap":
                        case["exports"][1].rename(
                            case["export_root"] / "reviewer-01.part-00003.jsonl"
                        )
                    elif mutation == "recombined":
                        first_rows = [
                            json.loads(line)
                            for line in case["exports"][0].read_text().splitlines()
                        ]
                        second_rows = [
                            json.loads(line)
                            for line in case["exports"][1].read_text().splitlines()
                        ]
                        self.write_jsonl(
                            case["exports"][0], first_rows + second_rows
                        )
                        case["exports"][1].unlink()
                    elif mutation == "empty":
                        first_rows = [
                            json.loads(line)
                            for line in case["exports"][0].read_text().splitlines()
                        ]
                        second_rows = [
                            json.loads(line)
                            for line in case["exports"][1].read_text().splitlines()
                        ]
                        self.write_jsonl(
                            case["exports"][0], first_rows + second_rows
                        )
                        self.write_jsonl(case["exports"][1], [])
                    else:
                        (case["export_root"] / "extra.jsonl").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    with mock.patch.object(
                        registry_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["output_root"].exists())

    def test_malformed_exports_fail_closed(self):
        cases = (
            (
                "reviewer",
                lambda rows: rows[0].__setitem__(
                    "reviewer_id", "substituted-reviewer"
                ),
                "review assignment/order mismatch",
            ),
            (
                "timestamp",
                lambda rows: rows[0].__setitem__(
                    "reviewed_at", "2026-07-22T08:01:02"
                ),
                "reviewed_at must include an explicit timezone",
            ),
            (
                "playback",
                lambda rows: rows[0].__setitem__(
                    "full_playback_confirmed", False
                ),
                "full_playback_confirmed must be the JSON boolean true",
            ),
            (
                "label",
                lambda rows: rows[0].__setitem__("label_text_match", "review"),
                "label_text_match must be pass or fail",
            ),
            (
                "notes",
                lambda rows: rows[0].__setitem__("notes", 1),
                "notes must be a JSON string",
            ),
            (
                "extra_key",
                lambda rows: rows[0].__setitem__("unexpected", True),
                "review export keys mismatch",
            ),
        )
        for name, mutate, expected in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.rewrite_export(case, mutate)
                    with mock.patch.object(
                        registry_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["output_root"].exists())

    def test_changed_inputs_pins_and_output_collisions_fail_closed(self):
        for mutation, expected in (
            ("summary", "sha256 mismatch"),
            ("handoff", "sha256 mismatch"),
            ("source_pin", "sha256 mismatch"),
            ("output", "output root already exists"),
            ("lock", "lock already exists"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    summary_hash = sha256_file(case["summary"])
                    handoff_hash = sha256_file(case["handoff_audit"])
                    pins_hash = sha256_file(case["source_pins"])
                    if mutation == "summary":
                        summary_hash = "0" * 64
                    elif mutation == "handoff":
                        handoff_hash = "0" * 64
                    elif mutation == "source_pin":
                        pins = json.loads(case["source_pins"].read_text())
                        pins["sources"]["registry_builder"]["sha256"] = "0" * 64
                        self.write_json(case["source_pins"], pins)
                        pins_hash = sha256_file(case["source_pins"])
                    elif mutation == "output":
                        case["output_root"].mkdir()
                    else:
                        (
                            Path(temp_dir)
                            / ".registry-output.review-export-registry.lock"
                        ).mkdir()
                    with mock.patch.object(
                        registry_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            registry_builder.build(
                                case["summary"],
                                summary_hash,
                                case["handoff_audit"],
                                handoff_hash,
                                case["export_root"],
                                case["source_pins"],
                                pins_hash,
                                case["output_root"],
                            )

    def test_changed_handoff_identity_or_registered_filename_fails_closed(self):
        for mutation, expected in (
            ("status", "review handoff audit identity mismatch"),
            ("filename", "review UI registry shard mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    handoff = json.loads(case["handoff_audit"].read_text())
                    if mutation == "status":
                        handoff["status"] = "pending"
                    else:
                        registry = json.loads(case["review_ui_registry"].read_text())
                        registry["reviewers"][0]["shards"][0][
                            "expected_export_filename"
                        ] = "reviewer-01.all.jsonl"
                        self.write_json(case["review_ui_registry"], registry)
                        handoff["inputs"]["review_ui_registry"]["sha256"] = (
                            sha256_file(case["review_ui_registry"])
                        )
                    self.write_json(case["handoff_audit"], handoff)
                    with mock.patch.object(
                        registry_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["output_root"].exists())

    def test_interrupted_publish_cleans_staging_and_lock(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            with (
                mock.patch.object(
                    registry_builder,
                    "require_heavy_worker",
                    return_value=64 * 1024**3,
                ),
                mock.patch.object(
                    registry_builder.os,
                    "rename",
                    side_effect=RuntimeError("synthetic interruption"),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "synthetic interruption"):
                    self.call(case)
            self.assertFalse(case["output_root"].exists())
            self.assertFalse(
                (root / ".registry-output.review-export-registry.lock").exists()
            )
            self.assertEqual(list(root.glob(".registry-output.staging-*")), [])

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_export_registry_builder_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], registry_builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(registry_builder.SOURCE_PATHS))
        for label, source_path in registry_builder.SOURCE_PATHS.items():
            self.assertEqual(value["sources"][label], {"sha256": sha256_file(source_path)})


if __name__ == "__main__":
    unittest.main()
