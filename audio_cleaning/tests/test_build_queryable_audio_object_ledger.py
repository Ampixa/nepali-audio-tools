from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPTS = Path(__file__).parents[1] / "scripts"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


builder = load_script("build_queryable_audio_object_ledger")
auditor = load_script("audit_queryable_audio_objects")


def segment(segment_id: str = "segment-1", final: bool = True, **overrides):
    row = {
        "id": segment_id,
        "final_accepted": final,
        "audio_resolved_ref": f"accepted:{segment_id}",
        "retrieval_id": f"retrieval:{segment_id}",
        "audio_fingerprint": f"pcm-sha256:{segment_id}",
        "sample_rate": 16000,
        "channels": 1,
    }
    row.update(overrides)
    return row


class QueryableAudioObjectLedgerBuilderTests(unittest.TestCase):
    def write_case(self, root: Path, segments, mappings, files):
        segments_path = root / "segments.parquet"
        map_path = root / "object-map.jsonl"
        audio_root = root / "audio"
        output_dir = root / "output"
        audio_root.mkdir()
        output_dir.mkdir()
        pq.write_table(pa.Table.from_pylist(segments), segments_path)
        normalized_mappings = []
        for row in mappings:
            row = dict(row)
            content = files.get(str(row.get("object_path") or ""))
            if content is not None:
                row.setdefault("object_sha256", hashlib.sha256(content).hexdigest())
                row.setdefault("size_bytes", len(content))
            normalized_mappings.append(row)
        map_path.write_text(
            "".join(
                json.dumps(row, sort_keys=True) + "\n" for row in normalized_mappings
            ),
            encoding="utf-8",
        )
        for relative, content in files.items():
            path = audio_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return {
            "segments": segments_path,
            "map": map_path,
            "audio_root": audio_root,
            "ledger": output_dir / "objects.jsonl",
            "summary": output_dir / "summary.json",
        }

    def run_builder(self, case):
        return builder.build(
            case["segments"],
            builder.sha256_file(case["segments"]),
            case["map"],
            builder.sha256_file(case["map"]),
            case["audio_root"],
            case["ledger"],
            case["summary"],
            batch_size=1,
            commit_interval=1,
        )

    def test_generated_ledger_passes_independent_object_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(
                root,
                [segment(), segment("not-final", final=False)],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "speaker/segment-1.wav",
                    }
                ],
                {"speaker/segment-1.wav": b"audio"},
            )
            summary = self.run_builder(case)
            report = auditor.audit(
                case["segments"],
                case["ledger"],
                case["audio_root"],
                expected_segments_sha256=builder.sha256_file(case["segments"]),
                expected_ledger_sha256=summary["ledger_sha256"],
                batch_size=1,
            )

        self.assertEqual(summary["final_rows"], 1)
        self.assertEqual(summary["unique_objects"], 1)
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertEqual(summary["builder_source"], str(builder.BUILDER_SOURCE_PATH))
        self.assertEqual(
            summary["builder_source_sha256"],
            builder.sha256_file(builder.BUILDER_SOURCE_PATH),
        )
        self.assertTrue(report["ready_for_counting"])

    def test_shared_object_is_hashed_once_and_referenced_twice(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(
                Path(temp_dir),
                [segment(), segment("segment-2")],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "shared.wav",
                    },
                    {
                        "audio_resolved_ref": "accepted:segment-2",
                        "object_path": "shared.wav",
                    },
                ],
                {"shared.wav": b"shared"},
            )
            summary = self.run_builder(case)
            ledger_rows = [
                json.loads(line)
                for line in case["ledger"].read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(summary["ledger_rows"], 2)
        self.assertEqual(summary["unique_objects"], 1)
        self.assertEqual(
            ledger_rows[0]["object_sha256"], ledger_rows[1]["object_sha256"]
        )

    def test_missing_and_orphan_map_references_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            missing = self.write_case(root, [segment()], [], {})
            with self.assertRaisesRegex(ValueError, "absent from object map"):
                self.run_builder(missing)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            orphan = self.write_case(
                root,
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                    },
                    {
                        "audio_resolved_ref": "accepted:orphan",
                        "object_path": "orphan.wav",
                    },
                ],
                {"segment-1.wav": b"audio", "orphan.wav": b"orphan"},
            )
            with self.assertRaisesRegex(ValueError, "is not final"):
                self.run_builder(orphan)

    def test_duplicate_map_and_missing_disk_object_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            duplicate = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                    },
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "other.wav",
                    },
                ],
                {"segment-1.wav": b"audio", "other.wav": b"other"},
            )
            with self.assertRaisesRegex(ValueError, "duplicate object-map"):
                self.run_builder(duplicate)

        with tempfile.TemporaryDirectory() as temp_dir:
            missing = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "missing.wav",
                        "object_sha256": hashlib.sha256(b"missing").hexdigest(),
                        "size_bytes": len(b"missing"),
                    }
                ],
                {},
            )
            with self.assertRaisesRegex(ValueError, "missing from disk"):
                self.run_builder(missing)

    def test_unsafe_mapping_and_unledgered_disk_file_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            unsafe = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "../segment-1.wav",
                    }
                ],
                {},
            )
            with self.assertRaisesRegex(ValueError, "canonical safe relative"):
                self.run_builder(unsafe)

        with tempfile.TemporaryDirectory() as temp_dir:
            orphan = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                        "object_sha256": hashlib.sha256(b"audio").hexdigest(),
                        "size_bytes": len(b"audio"),
                    }
                ],
                {"segment-1.wav": b"audio", "extra.wav": b"extra"},
            )
            with self.assertRaisesRegex(ValueError, "absent from object map"):
                self.run_builder(orphan)

    def test_symlink_and_duplicate_final_reference_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            symlink = self.write_case(
                root,
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                        "object_sha256": hashlib.sha256(b"audio").hexdigest(),
                        "size_bytes": len(b"audio"),
                    }
                ],
                {},
            )
            target = root / "target.wav"
            target.write_bytes(b"audio")
            os.symlink(target, symlink["audio_root"] / "segment-1.wav")
            with self.assertRaisesRegex(ValueError, "contains a symlink"):
                self.run_builder(symlink)

        with tempfile.TemporaryDirectory() as temp_dir:
            duplicate = self.write_case(
                Path(temp_dir),
                [
                    segment(),
                    segment("segment-2", audio_resolved_ref="accepted:segment-1"),
                ],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                    }
                ],
                {"segment-1.wav": b"audio"},
            )
            with self.assertRaisesRegex(ValueError, "duplicate final"):
                self.run_builder(duplicate)

    def test_wrong_object_claims_and_inconsistent_shared_claims_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            wrong_hash = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                        "object_sha256": "0" * 64,
                        "size_bytes": len(b"audio"),
                    }
                ],
                {"segment-1.wav": b"audio"},
            )
            with self.assertRaisesRegex(ValueError, "hash does not match"):
                self.run_builder(wrong_hash)

        with tempfile.TemporaryDirectory() as temp_dir:
            wrong_size = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                        "size_bytes": 999,
                    }
                ],
                {"segment-1.wav": b"audio"},
            )
            with self.assertRaisesRegex(ValueError, "size does not match"):
                self.run_builder(wrong_size)

        with tempfile.TemporaryDirectory() as temp_dir:
            noninteger_size = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                        "size_bytes": 5.5,
                    }
                ],
                {"segment-1.wav": b"audio"},
            )
            with self.assertRaisesRegex(ValueError, "nonnegative JSON integer"):
                self.run_builder(noninteger_size)

        with tempfile.TemporaryDirectory() as temp_dir:
            uppercase_hash = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "segment-1.wav",
                        "object_sha256": hashlib.sha256(b"audio").hexdigest().upper(),
                    }
                ],
                {"segment-1.wav": b"audio"},
            )
            with self.assertRaisesRegex(ValueError, "lowercase SHA-256"):
                self.run_builder(uppercase_hash)

        with tempfile.TemporaryDirectory() as temp_dir:
            inconsistent = self.write_case(
                Path(temp_dir),
                [segment(), segment("segment-2")],
                [
                    {
                        "audio_resolved_ref": "accepted:segment-1",
                        "object_path": "shared.wav",
                    },
                    {
                        "audio_resolved_ref": "accepted:segment-2",
                        "object_path": "shared.wav",
                        "object_sha256": "0" * 64,
                    },
                ],
                {"shared.wav": b"shared"},
            )
            with self.assertRaisesRegex(ValueError, "inconsistent hash or size"):
                self.run_builder(inconsistent)

    def test_input_hash_and_output_collision_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), [], [], {})
            with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                builder.build(
                    case["segments"],
                    "0" * 64,
                    case["map"],
                    builder.sha256_file(case["map"]),
                    case["audio_root"],
                    case["ledger"],
                    case["summary"],
                )

            case["ledger"].write_text("existing", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must not already exist"):
                self.run_builder(case)

        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), [], [], {})
            with self.assertRaisesRegex(ValueError, "must be different"):
                builder.build(
                    case["segments"],
                    builder.sha256_file(case["segments"]),
                    case["map"],
                    builder.sha256_file(case["map"]),
                    case["audio_root"],
                    case["ledger"],
                    case["ledger"],
                )

    def test_empty_final_package_builds_auditable_empty_ledger(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(
                root,
                [segment("not-final", final=False)],
                [],
                {},
            )
            summary = self.run_builder(case)
            report = auditor.audit(
                case["segments"],
                case["ledger"],
                case["audio_root"],
                expected_segments_sha256=builder.sha256_file(case["segments"]),
                expected_ledger_sha256=summary["ledger_sha256"],
            )

        self.assertEqual(summary["ledger_rows"], 0)
        self.assertEqual(summary["unique_objects"], 0)
        self.assertTrue(report["ready_for_counting"])


if __name__ == "__main__":
    unittest.main()
