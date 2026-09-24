from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SOURCES = ROOT / "sources"
SCRIPT = SCRIPTS / "build_queryable_listening_assignments.py"
REPOSITORY_SOURCE_PINS = (
    SOURCES / "queryable_listening_assignment_builder_source_pins_v1.json"
)


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


builder = load_script("build_queryable_listening_assignments")
packaging_runner = load_script("run_queryable_audio_packaging")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningAssignmentBuilderTests(unittest.TestCase):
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
        segments = root / "segments.parquet"
        segment_rows = []
        source_root = root / "source-audio"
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
        source_pins = self.write_source_pins(root / "builder-pins.json", builder)
        return {
            "packaging_summary": packaging_output / "summary.json",
            "roster": roster,
            "protocol": SOURCES / "queryable_listening_review_protocol_v1.json",
            "source_pins": source_pins,
            "output_root": root / "assignments-output",
        }

    def call(self, case: dict[str, Path], minimum_passes: int = 2):
        return builder.build(
            case["packaging_summary"],
            sha256_file(case["packaging_summary"]),
            case["roster"],
            sha256_file(case["roster"]),
            case["protocol"],
            sha256_file(case["protocol"]),
            case["source_pins"],
            sha256_file(case["source_pins"]),
            case["output_root"],
            minimum_passes=minimum_passes,
            assignment_seed="test-seed",
            batch_size=1,
            commit_interval=1,
        )

    def run_case(self, case: dict[str, Path], minimum_passes: int = 2):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case, minimum_passes)
        guard.assert_called_once_with(
            "production queryable listening assignment construction"
        )
        return result

    def test_real_package_gets_full_distinct_reviewer_coverage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            assignments = [
                json.loads(line)
                for line in (case["output_root"] / "assignments.jsonl").read_text().splitlines()
            ]
            reviewers_by_segment = defaultdict(set)
            for row in assignments:
                reviewers_by_segment[row["segment_id"]].add(row["reviewer_id"])
                self.assertTrue(Path(row["audio_file"]).is_file())

        self.assertEqual(result["final_segments"], 2)
        self.assertEqual(result["assignment_rows"], 4)
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertTrue(result["ready_for_human_review"])
        self.assertEqual(set(reviewers_by_segment), {"segment-1", "segment-2"})
        self.assertTrue(all(len(value) == 2 for value in reviewers_by_segment.values()))

    def test_assignment_outputs_are_deterministic(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            self.run_case(case)
            first = (case["output_root"] / "assignments.jsonl").read_bytes()
            first_shards = {
                path.name: path.read_bytes()
                for path in (case["output_root"] / "reviewer_sheets").iterdir()
            }
            case["output_root"] = Path(temp_dir) / "assignments-output-2"
            self.run_case(case)
            second = (case["output_root"] / "assignments.jsonl").read_bytes()
            second_shards = {
                path.name: path.read_bytes()
                for path in (case["output_root"] / "reviewer_sheets").iterdir()
            }

        self.assertEqual(first, second)
        self.assertEqual(first_shards, second_shards)

    def test_roster_rejects_duplicates_and_insufficient_active_reviewers(self):
        for mutation, expected in (
            ("duplicate", "duplicate reviewer_id"),
            ("insufficient", "active reviewer count"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    roster = json.loads(case["roster"].read_text())
                    if mutation == "duplicate":
                        roster["reviewers"][1]["reviewer_id"] = "reviewer-1"
                    else:
                        for row in roster["reviewers"][1:]:
                            row["active"] = False
                    self.write_json(case["roster"], roster)
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)
                    self.assertFalse(case["output_root"].exists())

    def test_changed_inputs_and_source_pin_fail_without_output(self):
        mutations = ("packaging_summary", "roster", "protocol", "source_pin")
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    hashes = {
                        name: sha256_file(case[name])
                        for name in ("packaging_summary", "roster", "protocol")
                    }
                    if mutation == "source_pin":
                        pins = json.loads(case["source_pins"].read_text())
                        pins["sources"]["packaging_summary_reader"]["sha256"] = (
                            "0" * 64
                        )
                        self.write_json(case["source_pins"], pins)
                    else:
                        hashes[mutation] = "0" * 64
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                            builder.build(
                                case["packaging_summary"],
                                hashes["packaging_summary"],
                                case["roster"],
                                hashes["roster"],
                                case["protocol"],
                                hashes["protocol"],
                                case["source_pins"],
                                sha256_file(case["source_pins"]),
                                case["output_root"],
                                minimum_passes=2,
                            )
                    self.assertFalse(case["output_root"].exists())

    def test_host_guard_fails_before_inputs_are_read(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with mock.patch.object(
                builder,
                "require_heavy_worker",
                side_effect=RuntimeError("refusing local host"),
            ):
                with self.assertRaisesRegex(RuntimeError, "refusing local host"):
                    builder.build(
                        root / "missing-package",
                        "0" * 64,
                        root / "missing-roster",
                        "0" * 64,
                        root / "missing-protocol",
                        "0" * 64,
                        root / "missing-pins",
                        "0" * 64,
                        root / "output",
                    )
            self.assertFalse((root / "output").exists())

    def test_output_and_lock_collisions_fail_closed(self):
        for collision in ("output", "lock"):
            with self.subTest(collision=collision):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if collision == "output":
                        case["output_root"].mkdir()
                        expected = "output root already exists"
                    else:
                        lock = case["output_root"].parent / (
                            f".{case['output_root'].name}.listening-assignments.lock"
                        )
                        lock.mkdir()
                        expected = "listening assignment lock already exists"
                    with mock.patch.object(
                        builder, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_output_failure_removes_staging_and_lock(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            lock = root / ".assignments-output.listening-assignments.lock"
            with (
                mock.patch.object(
                    builder, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    builder, "write_outputs", side_effect=RuntimeError("write failed")
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "write failed"):
                    self.call(case)
            self.assertFalse(case["output_root"].exists())
            self.assertFalse(lock.exists())
            self.assertEqual(list(root.glob(".assignments-output.tmp-*")), [])

    def test_repository_source_pins_match_builder_sources(self):
        pins = json.loads(REPOSITORY_SOURCE_PINS.read_text(encoding="utf-8"))

        self.assertEqual(pins["version"], builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(pins["sources"]), set(builder.SOURCE_PATHS))
        for label, source_path in builder.SOURCE_PATHS.items():
            self.assertEqual(
                pins["sources"][label],
                {"sha256": sha256_file(source_path)},
            )


if __name__ == "__main__":
    unittest.main()
