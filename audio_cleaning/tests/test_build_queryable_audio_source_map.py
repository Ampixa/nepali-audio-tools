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


source_builder = load_script("build_queryable_audio_source_map")
stager = load_script("stage_queryable_audio_objects")
ledger_builder = load_script("build_queryable_audio_object_ledger")
object_auditor = load_script("audit_queryable_audio_objects")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def segment(segment_id: str = "segment-1", **overrides):
    row = {
        "id": segment_id,
        "final_accepted": True,
        "audio_resolved_ref": f"accepted:{segment_id}",
        "retrieval_id": f"retrieval:{segment_id}",
        "audio_fingerprint": f"pcm-sha256:{segment_id}",
        "sample_rate": 16000,
        "channels": 1,
        "quality_cleanliness": "clean",
    }
    row.update(overrides)
    return row


def quality_row(
    source_root: Path,
    segment_id: str = "segment-1",
    relative_path: str | None = None,
    content: bytes = b"audio",
    **overrides,
):
    relative_path = relative_path or f"audio/{segment_id}.wav"
    row = {
        "id": segment_id,
        "resolved_audio_path": str((source_root / relative_path).resolve()),
        "audio_sha256": hashlib.sha256(content).hexdigest(),
        "audio_bytes": len(content),
        "quality_policy_version": "tts_final_quality_v1",
        "quality_cleanliness": "clean",
        "quality_pass": True,
        "sample_rate": 16000,
        "channels": 1,
    }
    row.update(overrides)
    return row


class QueryableAudioSourceMapBuilderTests(unittest.TestCase):
    def write_case(self, root: Path, segment_rows, quality_rows, source_files):
        segments = root / "segments.parquet"
        quality_ledger = root / "quality.jsonl"
        source_root = root / "source-root"
        source_root.mkdir()
        pq.write_table(pa.Table.from_pylist(segment_rows), segments)
        for relative, content in source_files.items():
            path = source_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        rows = [row(source_root) if callable(row) else row for row in quality_rows]
        quality_ledger.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )
        return segments, quality_ledger, source_root

    def run_builder(
        self,
        root: Path,
        segment_rows=None,
        quality_rows=None,
        source_files=None,
    ):
        segment_rows = segment_rows if segment_rows is not None else [segment()]
        quality_rows = (
            quality_rows
            if quality_rows is not None
            else [lambda source_root: quality_row(source_root)]
        )
        source_files = (
            source_files
            if source_files is not None
            else {"audio/segment-1.wav": b"audio"}
        )
        segments, quality_ledger, source_root = self.write_case(
            root, segment_rows, quality_rows, source_files
        )
        output_dir = root / "source-map-output"
        source_map = output_dir / "source-map.jsonl"
        summary = output_dir / "summary.json"
        result = source_builder.build(
            segments,
            sha256_file(segments),
            quality_ledger,
            sha256_file(quality_ledger),
            source_root,
            source_map,
            summary,
            batch_size=1,
            commit_interval=1,
        )
        return segments, quality_ledger, source_root, source_map, summary, result

    def test_output_passes_stager_ledger_builder_and_object_auditor(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, _, source_root, source_map, _, source_summary = self.run_builder(
                root
            )
            package = root / "package"
            stage_summary = stager.stage(
                segments,
                sha256_file(segments),
                source_map,
                sha256_file(source_map),
                source_root,
                package,
                batch_size=1,
                commit_interval=1,
            )
            ledger_dir = root / "ledger"
            ledger = ledger_dir / "objects.jsonl"
            ledger_summary_path = ledger_dir / "summary.json"
            ledger_summary = ledger_builder.build(
                segments,
                sha256_file(segments),
                package / "final_audio_object_map.jsonl",
                sha256_file(package / "final_audio_object_map.jsonl"),
                package / "audio",
                ledger,
                ledger_summary_path,
                batch_size=1,
                commit_interval=1,
            )
            audit = object_auditor.audit(
                segments, ledger, package / "audio", batch_size=1
            )

            self.assertEqual(source_summary["source_map_rows"], 1)
            self.assertEqual(stage_summary["unique_objects"], 1)
            self.assertEqual(ledger_summary["ledger_rows"], 1)
            self.assertTrue(audit["ready_for_counting"])
            self.assertEqual(source_summary["final_accepted_hours"], 0.0)

    def test_nonfinal_quality_rows_are_allowed_but_not_mapped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _, _, _, source_map, _, summary = self.run_builder(
                root,
                quality_rows=[
                    lambda source_root: quality_row(
                        source_root, "not-final", "audio/not-final.wav"
                    ),
                    lambda source_root: quality_row(source_root),
                ],
                source_files={
                    "audio/not-final.wav": b"audio",
                    "audio/segment-1.wav": b"audio",
                },
            )
            self.assertEqual(summary["quality_ledger_rows"], 2)
            self.assertEqual(summary["matched_quality_rows"], 1)
            self.assertEqual(
                len(source_map.read_text(encoding="utf-8").splitlines()), 1
            )

    def test_missing_or_duplicate_final_quality_evidence_fails(self):
        cases = (
            ([], "absent from quality ledger"),
            (
                [
                    lambda source_root: quality_row(source_root),
                    lambda source_root: quality_row(source_root),
                ],
                "duplicate quality-ledger row",
            ),
        )
        for quality_rows, expected_error in cases:
            with self.subTest(expected_error=expected_error):
                with tempfile.TemporaryDirectory() as temp_dir:
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_builder(Path(temp_dir), quality_rows=quality_rows)

    def test_failed_or_wrong_policy_quality_evidence_fails(self):
        cases = (
            ({"quality_pass": False}, "lacks quality_pass"),
            ({"quality_cleanliness": "needs_review"}, "not clean"),
            ({"quality_policy_version": "other"}, "policy version mismatch"),
        )
        for overrides, expected_error in cases:
            with self.subTest(overrides=overrides):
                with tempfile.TemporaryDirectory() as temp_dir:
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_builder(
                            Path(temp_dir),
                            quality_rows=[
                                lambda source_root, values=overrides: quality_row(
                                    source_root, **values
                                )
                            ],
                        )

    def test_noncanonical_hash_and_size_evidence_fails(self):
        cases = (
            (
                {"audio_sha256": hashlib.sha256(b"audio").hexdigest().upper()},
                "lowercase SHA-256",
            ),
            ({"audio_bytes": 5.0}, "positive JSON integer"),
            ({"audio_bytes": True}, "positive JSON integer"),
        )
        for overrides, expected_error in cases:
            with self.subTest(overrides=overrides):
                with tempfile.TemporaryDirectory() as temp_dir:
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_builder(
                            Path(temp_dir),
                            quality_rows=[
                                lambda source_root, values=overrides: quality_row(
                                    source_root, **values
                                )
                            ],
                        )

    def test_segment_and_quality_format_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "format metadata mismatch"):
                self.run_builder(
                    Path(temp_dir),
                    quality_rows=[
                        lambda source_root: quality_row(source_root, sample_rate=48000)
                    ],
                )

    def test_resolved_source_path_must_be_canonical_and_inside_root(self):
        cases = (
            ("relative.wav", "canonical absolute path"),
            ("/outside/source.wav", "outside source root"),
        )
        for resolved_path, expected_error in cases:
            with self.subTest(resolved_path=resolved_path):
                with tempfile.TemporaryDirectory() as temp_dir:
                    with self.assertRaisesRegex(ValueError, expected_error):
                        self.run_builder(
                            Path(temp_dir),
                            quality_rows=[
                                lambda source_root, path=resolved_path: quality_row(
                                    source_root, resolved_audio_path=path
                                )
                            ],
                        )

    def test_inconsistent_shared_source_evidence_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            rows = [segment("segment-1"), segment("segment-2")]
            quality_rows = [
                lambda source_root: quality_row(
                    source_root, "segment-1", "audio/shared.wav"
                ),
                lambda source_root: quality_row(
                    source_root,
                    "segment-2",
                    "audio/shared.wav",
                    audio_sha256="0" * 64,
                ),
            ]
            with self.assertRaisesRegex(
                ValueError, "inconsistent hash or size evidence"
            ):
                self.run_builder(
                    Path(temp_dir),
                    segment_rows=rows,
                    quality_rows=quality_rows,
                    source_files={"audio/shared.wav": b"audio"},
                )

    def test_empty_final_set_writes_empty_source_map(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            _, _, _, source_map, _, summary = self.run_builder(
                Path(temp_dir),
                segment_rows=[segment(final_accepted=False)],
                quality_rows=[],
                source_files={},
            )
            self.assertEqual(summary["final_rows"], 0)
            self.assertEqual(summary["source_map_rows"], 0)
            self.assertEqual(source_map.read_text(encoding="utf-8"), "")

    def test_input_pins_and_existing_outputs_are_enforced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, quality_ledger, source_root = self.write_case(
                root,
                [segment()],
                [lambda source_root: quality_row(source_root)],
                {"audio/segment-1.wav": b"audio"},
            )
            output_dir = root / "output"
            output_dir.mkdir()
            source_map = output_dir / "source-map.jsonl"
            summary = output_dir / "summary.json"
            with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                source_builder.build(
                    segments,
                    "0" * 64,
                    quality_ledger,
                    sha256_file(quality_ledger),
                    source_root,
                    source_map,
                    summary,
                )
            source_map.write_text("preserve\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must not already exist"):
                source_builder.build(
                    segments,
                    sha256_file(segments),
                    quality_ledger,
                    sha256_file(quality_ledger),
                    source_root,
                    source_map,
                    summary,
                )
            self.assertEqual(source_map.read_text(encoding="utf-8"), "preserve\n")


if __name__ == "__main__":
    unittest.main()
