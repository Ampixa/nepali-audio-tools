from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


stager = load_script("stage_queryable_audio_objects")
builder = load_script("build_queryable_audio_object_ledger")
auditor = load_script("audit_queryable_audio_objects")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def segment(segment_id: str = "segment-1", **overrides):
    row = {
        "id": segment_id,
        "final_accepted": True,
        "audio_resolved_ref": f"accepted:{segment_id}",
        "retrieval_id": f"retrieval:{segment_id}",
        "audio_fingerprint": f"pcm-sha256:{segment_id}",
        "sample_rate": 48000,
        "channels": 1,
    }
    row.update(overrides)
    return row


def source_entry(
    audio_ref: str = "accepted:segment-1",
    source_path: str = "source/segment-1.wav",
    content: bytes = b"audio",
    **overrides,
):
    row = {
        "audio_resolved_ref": audio_ref,
        "source_path": source_path,
        "source_sha256": hashlib.sha256(content).hexdigest(),
        "size_bytes": len(content),
    }
    row.update(overrides)
    return row


class QueryableAudioObjectStagerTests(unittest.TestCase):
    def write_case(self, root: Path, segment_rows, source_rows, source_files):
        segments = root / "segments.parquet"
        source_map = root / "source-map.jsonl"
        source_root = root / "source-root"
        source_root.mkdir()
        pq.write_table(pa.Table.from_pylist(segment_rows), segments)
        for relative, content in source_files.items():
            path = source_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        source_map.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in source_rows),
            encoding="utf-8",
        )
        return segments, source_map, source_root

    def run_stager(
        self,
        root: Path,
        segment_rows=None,
        source_rows=None,
        source_files=None,
    ):
        segment_rows = segment_rows if segment_rows is not None else [segment()]
        source_rows = source_rows if source_rows is not None else [source_entry()]
        source_files = (
            source_files
            if source_files is not None
            else {"source/segment-1.wav": b"audio"}
        )
        segments, source_map, source_root = self.write_case(
            root, segment_rows, source_rows, source_files
        )
        output_package = root / "package"
        summary = stager.stage(
            segments,
            sha256_file(segments),
            source_map,
            sha256_file(source_map),
            source_root,
            output_package,
            batch_size=1,
            commit_interval=1,
        )
        return segments, source_map, output_package, summary

    def test_staged_package_passes_builder_and_independent_auditor(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, _, package, stage_summary = self.run_stager(root)
            object_map = package / "final_audio_object_map.jsonl"
            audio_root = package / "audio"
            ledger_dir = root / "ledger"
            ledger = ledger_dir / "objects.jsonl"
            ledger_summary = ledger_dir / "summary.json"
            build_summary = builder.build(
                segments,
                sha256_file(segments),
                object_map,
                sha256_file(object_map),
                audio_root,
                ledger,
                ledger_summary,
                batch_size=1,
                commit_interval=1,
            )
            report = auditor.audit(
                segments,
                ledger,
                audio_root,
                expected_segments_sha256=sha256_file(segments),
                expected_ledger_sha256=sha256_file(ledger),
                batch_size=1,
            )

            self.assertEqual(stage_summary["final_rows"], 1)
            self.assertEqual(stage_summary["unique_objects"], 1)
            self.assertEqual(build_summary["ledger_rows"], 1)
            self.assertTrue(report["ready_for_counting"])
            self.assertEqual(stage_summary["final_accepted_hours"], 0.0)

    def test_shared_source_is_staged_once(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            rows = [segment("segment-1"), segment("segment-2")]
            source_rows = [
                source_entry("accepted:segment-1", "shared.wav"),
                source_entry("accepted:segment-2", "shared.wav"),
            ]
            _, _, package, summary = self.run_stager(
                root,
                segment_rows=rows,
                source_rows=source_rows,
                source_files={"shared.wav": b"audio"},
            )
            mappings = [
                json.loads(line)
                for line in (package / "final_audio_object_map.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(summary["source_map_rows"], 2)
            self.assertEqual(summary["unique_source_files"], 1)
            self.assertEqual(summary["unique_objects"], 1)
            self.assertEqual(mappings[0]["object_path"], mappings[1]["object_path"])

    def test_empty_final_package_is_valid_zero_hour_evidence(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _, _, package, summary = self.run_stager(
                root,
                segment_rows=[segment(final_accepted=False)],
                source_rows=[],
                source_files={},
            )
            self.assertEqual(summary["final_rows"], 0)
            self.assertEqual(summary["unique_objects"], 0)
            self.assertEqual(
                (package / "final_audio_object_map.jsonl").read_text(encoding="utf-8"),
                "",
            )

    def test_missing_and_orphan_source_map_references_fail(self):
        cases = (
            ([], "absent from source map"),
            (
                [
                    source_entry(),
                    source_entry("accepted:orphan", "source/orphan.wav", b"orphan"),
                ],
                "reference is not final",
            ),
        )
        for source_rows, expected_error in cases:
            with self.subTest(expected_error=expected_error):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    source_files = {"source/segment-1.wav": b"audio"}
                    if source_rows:
                        source_files["source/orphan.wav"] = b"orphan"
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_stager(
                            root,
                            source_rows=source_rows,
                            source_files=source_files,
                        )
                    self.assertFalse((root / "package").exists())

    def test_wrong_source_hash_or_size_fails_without_package(self):
        cases = (
            ({"source_sha256": "0" * 64}, "sha256 mismatch"),
            ({"size_bytes": 6}, "size mismatch"),
        )
        for overrides, expected_error in cases:
            with self.subTest(overrides=overrides):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_stager(root, source_rows=[source_entry(**overrides)])
                    self.assertFalse((root / "package").exists())

    def test_noncanonical_source_map_scalars_fail(self):
        cases = (
            (
                {"source_sha256": hashlib.sha256(b"audio").hexdigest().upper()},
                "lowercase SHA-256",
            ),
            ({"size_bytes": 5.0}, "nonnegative JSON integer"),
            ({"size_bytes": True}, "nonnegative JSON integer"),
        )
        for overrides, expected_error in cases:
            with self.subTest(overrides=overrides):
                with tempfile.TemporaryDirectory() as temp_dir:
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_stager(
                            Path(temp_dir), source_rows=[source_entry(**overrides)]
                        )

    def test_source_map_requires_exact_fields(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            row = source_entry()
            row["unbound_note"] = "not permitted"
            with self.assertRaisesRegex(ValueError, "source-map keys do not match"):
                self.run_stager(Path(temp_dir), source_rows=[row])

    def test_input_hash_pins_are_enforced(self):
        for pin_name in ("segments", "source_map"):
            with self.subTest(pin_name=pin_name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    segments, source_map, source_root = self.write_case(
                        root,
                        [segment()],
                        [source_entry()],
                        {"source/segment-1.wav": b"audio"},
                    )
                    segments_hash = sha256_file(segments)
                    source_map_hash = sha256_file(source_map)
                    if pin_name == "segments":
                        segments_hash = "0" * 64
                    else:
                        source_map_hash = "0" * 64
                    with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                        stager.stage(
                            segments,
                            segments_hash,
                            source_map,
                            source_map_hash,
                            source_root,
                            root / "package",
                        )
                    self.assertFalse((root / "package").exists())

    def test_unsafe_source_path_and_unsupported_suffix_fail(self):
        cases = (
            ("../segment-1.wav", "canonical safe relative path"),
            ("source/segment-1.bin", "unsupported audio suffix"),
        )
        for source_path, expected_error in cases:
            with self.subTest(source_path=source_path):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    source_files = (
                        {"source/segment-1.bin": b"audio"}
                        if source_path.endswith(".bin")
                        else {"source/segment-1.wav": b"audio"}
                    )
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_stager(
                            root,
                            source_rows=[source_entry(source_path=source_path)],
                            source_files=source_files,
                        )

    def test_source_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, source_map, source_root = self.write_case(
                root,
                [segment()],
                [source_entry(source_path="alias.wav")],
                {"real.wav": b"audio"},
            )
            (source_root / "alias.wav").symlink_to("real.wav")
            with self.assertRaisesRegex(ValueError, "traverses a symlink"):
                stager.stage(
                    segments,
                    sha256_file(segments),
                    source_map,
                    sha256_file(source_map),
                    source_root,
                    root / "package",
                    batch_size=1,
                    commit_interval=1,
                )
            self.assertFalse((root / "package").exists())

    def test_duplicate_audio_reference_and_inconsistent_shared_claims_fail(self):
        cases = (
            (
                [source_entry(), source_entry()],
                "duplicate source-map audio reference",
            ),
            (
                [
                    source_entry("accepted:segment-1", "shared.wav"),
                    source_entry(
                        "accepted:segment-2",
                        "shared.wav",
                        source_sha256="0" * 64,
                    ),
                ],
                "inconsistent hash or size claims",
            ),
        )
        for source_rows, expected_error in cases:
            with self.subTest(expected_error=expected_error):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    segment_rows = (
                        [segment()]
                        if "duplicate" in expected_error
                        else [segment("segment-1"), segment("segment-2")]
                    )
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_stager(
                            root,
                            segment_rows=segment_rows,
                            source_rows=source_rows,
                            source_files={
                                "source/segment-1.wav": b"audio",
                                "shared.wav": b"audio",
                            },
                        )

    def test_existing_output_package_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "package"
            output.mkdir()
            marker = output / "keep"
            marker.write_text("preserve", encoding="utf-8")
            segments, source_map, source_root = self.write_case(
                root,
                [segment()],
                [source_entry()],
                {"source/segment-1.wav": b"audio"},
            )
            with self.assertRaisesRegex(ValueError, "already exists"):
                stager.stage(
                    segments,
                    sha256_file(segments),
                    source_map,
                    sha256_file(source_map),
                    source_root,
                    output,
                )
            self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")


if __name__ == "__main__":
    unittest.main()
