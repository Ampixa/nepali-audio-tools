from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "run_queryable_audio_packaging.py"
)
REPOSITORY_SOURCE_PINS = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "queryable_audio_packaging_runner_source_pins_v1.json"
)
SPEC = importlib.util.spec_from_file_location("run_queryable_audio_packaging", SCRIPT)
runner = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(runner)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableAudioPackagingRunnerTests(unittest.TestCase):
    def test_repository_source_pins_match_runner_sources(self):
        pins = json.loads(REPOSITORY_SOURCE_PINS.read_text(encoding="utf-8"))

        self.assertEqual(pins["version"], runner.SOURCE_PINS_VERSION)
        self.assertEqual(set(pins["sources"]), set(runner.SOURCE_PATHS))
        for label, source_path in runner.SOURCE_PATHS.items():
            self.assertEqual(
                pins["sources"][label],
                {"sha256": sha256_file(source_path)},
            )

    def write_case(self, root: Path, final: bool = True):
        content = b"audio"
        source_root = root / "source"
        source_audio = source_root / "speaker" / "segment-1.wav"
        source_audio.parent.mkdir(parents=True)
        source_audio.write_bytes(content)
        segments = root / "segments.parquet"
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "id": "segment-1",
                        "final_accepted": final,
                        "audio_resolved_ref": "accepted:segment-1",
                        "retrieval_id": "retrieval:segment-1",
                        "audio_fingerprint": "pcm-sha256:segment-1",
                        "sample_rate": 16000,
                        "channels": 1,
                        "quality_cleanliness": "clean",
                    }
                ]
            ),
            segments,
        )
        quality_ledger = root / "quality.jsonl"
        quality_ledger.write_text(
            json.dumps(
                {
                    "id": "segment-1",
                    "resolved_audio_path": str(source_audio.resolve()),
                    "audio_sha256": hashlib.sha256(content).hexdigest(),
                    "audio_bytes": len(content),
                    "quality_policy_version": "tts_final_quality_v1",
                    "quality_cleanliness": "clean",
                    "quality_pass": True,
                    "sample_rate": 16000,
                    "channels": 1,
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        source_pins = root / "source-pins.json"
        source_pins.write_text(
            json.dumps(
                {
                    "version": runner.SOURCE_PINS_VERSION,
                    "sources": {
                        label: {"sha256": sha256_file(path)}
                        for label, path in runner.SOURCE_PATHS.items()
                    },
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        return {
            "segments": segments,
            "quality_ledger": quality_ledger,
            "source_root": source_root,
            "source_pins": source_pins,
            "output_root": root / "output",
        }

    def run_case(self, case):
        with mock.patch.object(
            runner, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = runner.run(
                case["segments"],
                sha256_file(case["segments"]),
                case["quality_ledger"],
                sha256_file(case["quality_ledger"]),
                case["source_root"],
                case["source_pins"],
                sha256_file(case["source_pins"]),
                case["output_root"],
                batch_size=1,
                commit_interval=1,
            )
        guard.assert_called_once_with("production queryable accepted-audio packaging")
        return result

    def test_real_chain_completes_with_zero_hour_evidence(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            chain = json.loads(
                (case["output_root"] / "packaging_chain_audit.json").read_text()
            )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["final_rows"], 1)
        self.assertEqual(result["unique_objects"], 1)
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertTrue(result["ready_for_listening_and_counting_receipt"])
        self.assertTrue(chain["ready_for_counting_receipt"])

    def test_empty_final_package_completes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), final=False)
            result = self.run_case(case)

        self.assertEqual(result["final_rows"], 0)
        self.assertEqual(result["unique_objects"], 0)
        self.assertEqual(result["unique_object_bytes"], 0)

    def test_host_guard_fails_before_inputs_are_read(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output_root = root / "output"
            with mock.patch.object(
                runner,
                "require_heavy_worker",
                side_effect=RuntimeError("refusing local host"),
            ):
                with self.assertRaisesRegex(RuntimeError, "refusing local host"):
                    runner.run(
                        root / "missing-segments",
                        "0" * 64,
                        root / "missing-quality",
                        "0" * 64,
                        root / "missing-source",
                        root / "missing-pins",
                        "0" * 64,
                        output_root,
                    )
            self.assertFalse(output_root.exists())

    def test_changed_inputs_and_source_pins_fail_without_output(self):
        cases = ("segments", "quality_ledger", "source_pin")
        for mutation in cases:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    segment_hash = sha256_file(case["segments"])
                    quality_hash = sha256_file(case["quality_ledger"])
                    if mutation == "segments":
                        segment_hash = "0" * 64
                    elif mutation == "quality_ledger":
                        quality_hash = "0" * 64
                    else:
                        pins = json.loads(case["source_pins"].read_text())
                        pins["sources"]["stager"]["sha256"] = "0" * 64
                        case["source_pins"].write_text(json.dumps(pins) + "\n")
                    with mock.patch.object(
                        runner, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                            runner.run(
                                case["segments"],
                                segment_hash,
                                case["quality_ledger"],
                                quality_hash,
                                case["source_root"],
                                case["source_pins"],
                                sha256_file(case["source_pins"]),
                                case["output_root"],
                            )
                    self.assertFalse(case["output_root"].exists())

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
                            f".{case['output_root'].name}.packaging-runner.lock"
                        )
                        lock.mkdir()
                        expected = "runner lock already exists"
                    with mock.patch.object(
                        runner, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            runner.run(
                                case["segments"],
                                sha256_file(case["segments"]),
                                case["quality_ledger"],
                                sha256_file(case["quality_ledger"]),
                                case["source_root"],
                                case["source_pins"],
                                sha256_file(case["source_pins"]),
                                case["output_root"],
                            )

    def test_component_failure_removes_partial_output_and_lock(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            lock = case["output_root"].parent / (
                f".{case['output_root'].name}.packaging-runner.lock"
            )
            with (
                mock.patch.object(
                    runner, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    runner.stager, "stage", side_effect=RuntimeError("stage failed")
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "stage failed"):
                    runner.run(
                        case["segments"],
                        sha256_file(case["segments"]),
                        case["quality_ledger"],
                        sha256_file(case["quality_ledger"]),
                        case["source_root"],
                        case["source_pins"],
                        sha256_file(case["source_pins"]),
                        case["output_root"],
                        batch_size=1,
                        commit_interval=1,
                    )
            self.assertFalse(case["output_root"].exists())
            self.assertFalse(lock.exists())


if __name__ == "__main__":
    unittest.main()
