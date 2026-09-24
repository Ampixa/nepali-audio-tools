from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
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


ui_builder = load_script("build_queryable_listening_review_ui")
assignment_builder = ui_builder.assignment_builder


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence(path: Path) -> dict[str, str]:
    return {"path": str(path.resolve()), "sha256": sha256_file(path)}


class QueryableListeningReviewUiBuilderTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
        return path

    def write_source_pins(self, path: Path) -> Path:
        return self.write_json(
            path,
            {
                "version": ui_builder.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in ui_builder.SOURCE_PATHS.items()
                },
            },
        )

    def write_sheet(
        self, path: Path, audio_path: Path, durations: tuple[str, ...]
    ) -> Path:
        protocol = SOURCES / "queryable_listening_review_protocol_v1.json"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=assignment_builder.SHEET_FIELDS,
                delimiter="\t",
            )
            writer.writeheader()
            for review_index, duration in enumerate(durations, 1):
                writer.writerow(
                    {
                        "review_index": review_index,
                        "assignment_id": f"assignment-{review_index}",
                        "pass_index": 1,
                        "id": f"segment-{review_index}",
                        "audio_file": str(audio_path.resolve()),
                        "text": (
                            f"row {review_index} "
                            "</script><script>window.bad = true</script>"
                        ),
                        "duration_sec": duration,
                        "speaker_global_id": f"speaker-{review_index}",
                        "source": "synthetic",
                        "review_protocol_version": "nepali_clean_tts_listening_v1",
                        "review_protocol_sha256": sha256_file(protocol),
                        "label_audio_clean": "",
                        "label_text_match": "",
                        "label_single_speaker": "",
                        "notes": "",
                    }
                )
        return path

    def write_case(
        self, root: Path, durations: tuple[str, ...] = ("1.5",)
    ) -> dict[str, Path]:
        audio = root / "audio.wav"
        audio.write_bytes(b"synthetic-audio")
        sheet = self.write_sheet(root / "reviewer-01.tsv", audio, durations)
        assignments = root / "assignments.jsonl"
        assignments.write_text("{}\n", encoding="utf-8")
        packaging_summary = self.write_json(root / "packaging.json", {})
        roster = self.write_json(root / "roster.json", {})
        assignment_pins = self.write_json(root / "assignment-pins.json", {})
        protocol = SOURCES / "queryable_listening_review_protocol_v1.json"
        summary = {
            "generated_at": "2026-07-22T00:00:00+00:00",
            "status": "complete",
            "builder_version": assignment_builder.BUILDER_VERSION,
            "host": "test-worker",
            "worker_memory_bytes": 64 * 1024**3,
            "output_root": str((root / "assignment-output").resolve()),
            "assignment_seed": "test-seed",
            "minimum_passes": 1,
            "active_reviewers": ["reviewer-01"],
            "active_reviewer_count": 1,
            "final_segments": len(durations),
            "assignment_rows": len(durations),
            "minimum_assignments_per_reviewer": len(durations),
            "maximum_assignments_per_reviewer": len(durations),
            "assignments": evidence(assignments),
            "reviewer_sheets": {"reviewer-01": evidence(sheet)},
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
            "production_host_policy": "remote_worker_only_not_orchestration_mac",
            "counting_rule": "test zero-hour assignment evidence",
        }
        summary_path = self.write_json(root / "summary.json", summary)
        source_pins = self.write_source_pins(root / "ui-pins.json")
        return {
            "audio": audio,
            "sheet": sheet,
            "summary": summary_path,
            "source_pins": source_pins,
            "output_root": root / "ui-output",
        }

    def call(self, case: dict[str, Path], reviewer_id: str = "reviewer-01"):
        return ui_builder.build(
            case["summary"],
            sha256_file(case["summary"]),
            reviewer_id,
            case["source_pins"],
            sha256_file(case["source_pins"]),
            case["output_root"],
        )

    def run_case(self, case: dict[str, Path], reviewer_id: str = "reviewer-01"):
        with mock.patch.object(
            ui_builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, reviewer_id)
        guard.assert_called_once_with(
            "production queryable listening review UI construction"
        )
        return result

    def rewrite_sheet_and_summary(
        self, case: dict[str, Path], mutation: callable
    ) -> None:
        with case["sheet"].open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            rows = list(reader)
        mutation(rows[0])
        with case["sheet"].open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=assignment_builder.SHEET_FIELDS,
                delimiter="\t",
            )
            writer.writeheader()
            writer.writerows(rows)
        summary = json.loads(case["summary"].read_text(encoding="utf-8"))
        summary["reviewer_sheets"]["reviewer-01"] = evidence(case["sheet"])
        self.write_json(case["summary"], summary)

    def test_builds_source_bound_ui_with_exact_export_contract(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            html_path = case["output_root"] / ui_builder.HTML_FILENAME
            summary_path = case["output_root"] / ui_builder.SUMMARY_FILENAME
            html = html_path.read_text(encoding="utf-8")
            persisted = json.loads(summary_path.read_text(encoding="utf-8"))

        self.assertEqual(result, persisted)
        self.assertEqual(result["ui_builder_version"], ui_builder.UI_BUILDER_VERSION)
        self.assertEqual(result["review_rows"], 1)
        self.assertEqual(result["assigned_audio_hours"], round(1.5 / 3600, 9))
        self.assertEqual(result["shard_count"], 1)
        self.assertEqual(result["maximum_rows_per_shard"], 500)
        self.assertEqual(result["maximum_audio_hours_per_shard"], 1.0)
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertFalse(result["audio_copied_or_decoded"])
        self.assertEqual(
            result["shards"][0]["html"]["sha256"],
            hashlib.sha256(html.encode()).hexdigest(),
        )
        self.assertEqual(result["shards"][0]["start_review_index"], 1)
        self.assertEqual(result["shards"][0]["end_review_index"], 1)
        self.assertIn("full_playback_confirmed: true", html)
        self.assertIn("reviewer_id: reviewerId", html)
        self.assertIn("reviewed_at: state.reviewed_at", html)
        self.assertIn("new Date().toISOString()", html)
        self.assertIn("audio.playbackRate = 1", html)
        self.assertIn('audio.addEventListener("seeking"', html)
        self.assertIn("Every assignment requires full playback", html)
        self.assertIn("reviewer-01.part-00001.jsonl", html)
        self.assertIn("shard 1 of 1", html)
        self.assertNotIn("</script><script>window.bad", html)
        self.assertIn("\\u003c/script\\u003e", html)

    def test_partitioning_respects_row_and_audio_limits_without_reindexing(self):
        rows = [
            {"review_index": 1, "duration_sec": "1"},
            {"review_index": 2, "duration_sec": "1"},
            {"review_index": 3, "duration_sec": "3"},
            {"review_index": 4, "duration_sec": "1"},
        ]
        shards = ui_builder.partition_review_rows(rows, 2, 2 / 3600)

        self.assertEqual(
            [[row["review_index"] for row in shard_rows] for shard_rows, _ in shards],
            [[1, 2], [3], [4]],
        )
        self.assertEqual([duration for _, duration in shards], [2.0, 3.0, 1.0])

    def test_build_emits_deterministic_bounded_shard_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), ("1", "1", "3", "1"))
            with mock.patch.object(
                ui_builder, "require_heavy_worker", return_value=64 * 1024**3
            ):
                result = ui_builder.build(
                    case["summary"],
                    sha256_file(case["summary"]),
                    "reviewer-01",
                    case["source_pins"],
                    sha256_file(case["source_pins"]),
                    case["output_root"],
                    2,
                    2 / 3600,
                )
            html_names = sorted(
                path.name for path in case["output_root"].glob("review-*.html")
            )

        self.assertEqual(result["shard_count"], 3)
        self.assertEqual(html_names, [
            "review-00001.html",
            "review-00002.html",
            "review-00003.html",
        ])
        self.assertEqual(
            [record["review_rows"] for record in result["shards"]], [2, 1, 1]
        )
        self.assertEqual(
            [record["export_filename"] for record in result["shards"]],
            [
                "reviewer-01.part-00001.jsonl",
                "reviewer-01.part-00002.jsonl",
                "reviewer-01.part-00003.jsonl",
            ],
        )

    def test_rejects_changed_evidence_pins_and_inactive_reviewer(self):
        for mutation, expected in (
            ("nested_input", "sha256 mismatch"),
            ("source_pin", "sha256 mismatch"),
            ("reviewer", "not active"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    reviewer_id = "reviewer-01"
                    if mutation == "nested_input":
                        summary = json.loads(case["summary"].read_text())
                        Path(summary["inputs"]["reviewer_roster"]["path"]).write_text(
                            '{"changed": true}\n', encoding="utf-8"
                        )
                    elif mutation == "source_pin":
                        expected_pins_hash = sha256_file(case["source_pins"])
                        pins = json.loads(case["source_pins"].read_text())
                        pins["sources"]["ui_builder"]["sha256"] = "0" * 64
                        self.write_json(case["source_pins"], pins)
                    else:
                        expected_pins_hash = sha256_file(case["source_pins"])
                        reviewer_id = "reviewer-02"
                    with mock.patch.object(
                        ui_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            ui_builder.build(
                                case["summary"],
                                sha256_file(case["summary"]),
                                reviewer_id,
                                case["source_pins"],
                                expected_pins_hash
                                if mutation != "nested_input"
                                else sha256_file(case["source_pins"]),
                                case["output_root"],
                            )
                    self.assertFalse(case["output_root"].exists())

    def test_rejects_malformed_or_prefilled_sheet_rows(self):
        for mutation, expected in (
            (
                lambda row: row.__setitem__("review_index", "2"),
                "order is not contiguous",
            ),
            (
                lambda row: row.__setitem__("label_audio_clean", "pass"),
                "prefilled human decisions",
            ),
            (
                lambda row: row.__setitem__("review_protocol_sha256", "0" * 64),
                "review protocol mismatch",
            ),
            (
                lambda row: row.__setitem__("audio_file", "/missing/audio.wav"),
                "audio_file is not a canonical regular file",
            ),
        ):
            with self.subTest(expected=expected):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    self.rewrite_sheet_and_summary(case, mutation)
                    with mock.patch.object(
                        ui_builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["output_root"].exists())

    def test_output_lock_collision_and_failure_cleanup_are_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            case["output_root"].mkdir()
            with mock.patch.object(
                ui_builder, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(ValueError, "output root already exists"):
                    self.call(case)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            lock_path = root / ".ui-output.review-ui.lock"
            lock_path.mkdir()
            with mock.patch.object(
                ui_builder, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(ValueError, "lock already exists"):
                    self.call(case)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            with (
                mock.patch.object(
                    ui_builder,
                    "require_heavy_worker",
                    return_value=64 * 1024**3,
                ),
                mock.patch.object(
                    ui_builder, "build_html", side_effect=RuntimeError("synthetic")
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "synthetic"):
                    self.call(case)
            self.assertFalse(case["output_root"].exists())
            self.assertFalse((root / ".ui-output.review-ui.lock").exists())
            self.assertEqual(list(root.glob(".ui-output.staging-*")), [])

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES / "queryable_listening_review_ui_builder_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], ui_builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(ui_builder.SOURCE_PATHS))
        for label, source_path in ui_builder.SOURCE_PATHS.items():
            self.assertEqual(value["sources"][label], {"sha256": sha256_file(source_path)})

    def test_output_symlinks_fail_without_replacement(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks are unavailable")
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            target = root / "target"
            target.mkdir()
            case["output_root"].symlink_to(target, target_is_directory=True)
            with mock.patch.object(
                ui_builder, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(ValueError, "output root already exists"):
                    self.call(case)
            self.assertTrue(case["output_root"].is_symlink())


if __name__ == "__main__":
    unittest.main()
